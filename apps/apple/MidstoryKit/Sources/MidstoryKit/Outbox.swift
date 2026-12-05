import Foundation

// The outbox and retry model: pure logic. A clock and storage are behind protocols; nothing here touches the network.
// Limits are from design section 3 and the table in section 5.

public enum OutboxState: Equatable, Codable, Sendable {
    /// Waiting to be sent (never tried, or due again).
    case queued
    /// An upload is in flight.
    case sending
    /// The last try failed in a way that may pass (Mac asleep, Tailscale off, 5xx, 429, 507); the next try is scheduled.
    case waitingForMac
    /// The Mac answered 401 or 403: this device must be paired again. No automatic retry.
    case needsPairing
    /// The Mac refused the note for good (400, 409, 413) or answered with a different digest. Kept, with the reason.
    case rejected(String)
    /// The Mac answered 200 or 201 with the matching SHA-256.
    case delivered
}

public struct OutboxItem: Equatable, Codable, Sendable {
    public var id: String
    public var sha256: String
    public var bytes: Int
    public var created: Date
    public var state: OutboxState
    public var attempts: Int
    public var nextAttempt: Date?
    public var lastError: String?
    /// The Mac this note was made for (its base address, as `PhonePairing.account(for:)` writes it). Absent in files written before
    /// the phone recorded it; the app fills those in at launch from the Mac that was paired then. A note whose Mac isn't the paired
    /// one is held, never sent on its own.
    public var mac: String?
    /// True once the note is more than 7 days old and undelivered: shown as "not delivered", never dropped.
    public var stale: Bool
    /// When the Mac confirmed it. Absent for a note that is not delivered, and in files written before it was kept (then `created`
    /// stands in). A delivered note is dropped from the list 7 days after this (`Outbox.pruneDelivered`).
    public var delivered: Date? = nil
}

public struct OutboxLimits: Equatable, Sendable {
    public var maxNotesBeforeWarning = 50
    public var staleAfter: TimeInterval = 7 * 24 * 3600
    public var maxUploadBytes = VoiceNoteBody.maxBytes
    public var maxSeconds = VoiceNoteBody.maxSeconds
    public var maxTextCharacters = 2000
    public init() {}
}

public struct RetryPolicy: Equatable, Sendable {
    public var base: TimeInterval = 15
    public var cap: TimeInterval = 15 * 60
    public init(base: TimeInterval = 15, cap: TimeInterval = 15 * 60) {
        self.base = base
        self.cap = cap
    }

    /// Delay after the `attempts`-th failed try (1-based): base, 2x base, 4x base ... up to the cap.
    public func delay(afterAttempts attempts: Int) -> TimeInterval {
        let n = max(1, attempts)
        if n > 20 { return cap }
        return min(cap, base * pow(2, Double(n - 1)))
    }
}

public protocol OutboxStorage: Sendable {
    func load() throws -> [OutboxItem]
    func save(_ items: [OutboxItem]) throws
    /// Removes the audio or text behind a note. Called only after the Mac confirmed it, or when the person deletes it.
    func deletePayload(id: String) throws
}

public final class InMemoryOutboxStorage: OutboxStorage, @unchecked Sendable {
    private let lock = NSLock()
    private var items: [OutboxItem] = []
    public private(set) var deletedPayloads: [String] = []
    public init() {}
    public func load() throws -> [OutboxItem] { lock.lock(); defer { lock.unlock() }; return items }
    public func save(_ items: [OutboxItem]) throws { lock.lock(); defer { lock.unlock() }; self.items = items }
    public func deletePayload(id: String) throws { lock.lock(); defer { lock.unlock() }; deletedPayloads.append(id) }
}

public enum OutboxError: Error, Equatable, LocalizedError {
    case badID
    case tooLarge
    case tooLong
    case conflict
    case unknownNote
    /// The stored list can't be read, so nothing new is accepted (`Outbox.open`).
    case storageUnreadable

    public var errorDescription: String? {
        switch self {
        case .badID: return "That isn't a valid note id."
        case .tooLarge: return "That recording is too large to send (4 MB at most)."
        case .tooLong: return "That note is too long to send."
        case .conflict: return "A different note already uses that id."
        case .unknownNote: return "That note isn't in the outbox."
        case .storageUnreadable: return OutboxProblem.sentence
        }
    }
}

/// The Mac answers an upload with this status when voice notes are off in its settings (the default). It is not 401 or 403, which
/// mean "pair again": the phone keeps the note, shows `sentence` and tries again later.
public enum VoiceOff {
    public static let status = 423
    public static let sentence = "Voice notes are off on your Mac. Turn them on in your Midstory settings; the note is kept on your phone."
}

/// The result of one upload, as the transport saw it.
public enum UploadOutcome: Equatable, Sendable {
    /// The Mac answered `status`; `sha256` is the digest it reports for the stored bytes, if any.
    case response(status: Int, sha256: String?)
    /// No answer at all (offline, timeout, Tailscale off).
    case unreachable(String)
}

/// Not thread-safe: call from one actor (the app's outbox owner).
public final class Outbox {
    public private(set) var items: [OutboxItem]
    private let storage: OutboxStorage
    private let clock: Clock
    public let limits: OutboxLimits
    public let retry: RetryPolicy
    /// The Mac the phone is paired with now. When set, only notes made for it are due; the others are held (`held()`).
    /// Nil means no filtering (the demo, and the tests that don't care).
    public var activeMac: String?

    public init(storage: OutboxStorage, clock: Clock = SystemClock(), limits: OutboxLimits = OutboxLimits(),
                retry: RetryPolicy = RetryPolicy()) throws {
        self.storage = storage
        self.clock = clock
        self.limits = limits
        self.retry = retry
        self.items = try storage.load()
        recoverInterrupted()
        try refreshStale()
        try pruneDelivered()
    }

    // MARK: adding

    /// Adds a note. Idempotent by id: the same id and digest returns the existing item; the same id with a different digest is
    /// refused. Nothing is ever dropped to make room: past 50 notes the outbox only warns (`isOverLimit`).
    @discardableResult
    public func enqueue(id: String, sha256: String, bytes: Int, seconds: Double? = nil, textCharacters: Int? = nil,
                        mac: String? = nil, forActiveMac: Bool = true) throws -> OutboxItem {
        guard VoiceNoteID.isValid(id) else { throw OutboxError.badID }
        if let existing = items.first(where: { $0.id == id }) {
            guard existing.sha256 == sha256 else { throw OutboxError.conflict }
            return existing
        }
        guard bytes > 0, bytes <= limits.maxUploadBytes else { throw OutboxError.tooLarge }
        if let s = seconds, s > limits.maxSeconds { throw OutboxError.tooLong }
        if let t = textCharacters, t > limits.maxTextCharacters { throw OutboxError.tooLong }
        let item = OutboxItem(id: id, sha256: sha256, bytes: bytes, created: clock.now(), state: .queued, attempts: 0,
                              nextAttempt: nil, lastError: nil, mac: forActiveMac ? (mac ?? activeMac) : mac, stale: false)
        items.append(item)
        try persist()
        return item
    }

    // MARK: sending

    /// True for a note the Mac refused with 423 (voice notes are off there): it is kept but no longer sent on its own. Only the person's
    /// "Try again now" (`retryNow(includingVoiceOff: true)`) sends it again; the Mac's API doesn't say when voice notes are turned on.
    public func isPausedForVoiceOff(_ item: OutboxItem) -> Bool { item.state == .waitingForMac && item.lastError == VoiceOff.sentence }

    /// True when the note was made for the Mac that is paired now (or no Mac is set).
    public func isForActiveMac(_ item: OutboxItem) -> Bool { activeMac == nil || item.mac == activeMac }

    /// Notes made for another Mac (or for one that can't be known) and not yet delivered. They are shown and never sent on their own:
    /// the person sends them to this Mac (`adoptHeld`) or deletes them (`remove`).
    public func held() -> [OutboxItem] { items.filter { $0.state != .delivered && !isForActiveMac($0) } }

    /// "Send to this Mac": the note now belongs to the paired Mac and is queued.
    public func adoptHeld(id: String) throws {
        guard let mac = activeMac else { return }
        try update(id) { item in
            guard item.state != .delivered else { return }
            item.mac = mac
            item.state = .queued
            item.nextAttempt = nil
            item.lastError = nil
        }
    }

    /// Notes written before the phone recorded a Mac belong to the Mac that was paired when they were made. Call it once at launch,
    /// before a new pairing changes what "paired" means. Without an answer, call it with nil: they stay unmarked, and are held.
    public func stampLegacy(mac: String?) throws {
        guard let mac = mac else { return }
        for i in items.indices where items[i].mac == nil { items[i].mac = mac }
        try persist()
    }

    /// Notes to send now: queued, or waiting with the retry time reached, and made for the paired Mac. Oldest first.
    public func due() -> [OutboxItem] {
        let now = clock.now()
        return items.filter { item in
            guard isForActiveMac(item) else { return false }
            switch item.state {
            case .queued: return true
            case .waitingForMac: return !isPausedForVoiceOff(item) && (item.nextAttempt ?? .distantPast) <= now
            default: return false
            }
        }.sorted { $0.created < $1.created }
    }

    /// The soonest time anything becomes due (for scheduling a background refresh), or nil.
    public func nextWake() -> Date? {
        items.filter { $0.state == .waitingForMac && isForActiveMac($0) && !isPausedForVoiceOff($0) }.compactMap(\.nextAttempt).min()
    }

    public func markSending(id: String) throws {
        try update(id) { item in
            guard item.state == .queued || item.state == .waitingForMac else { return }
            item.state = .sending
        }
    }

    /// Records what an upload did. 200 or 201 with the matching digest is the only success; the payload is deleted only then.
    public func record(id: String, outcome: UploadOutcome) throws {
        var confirmed = false
        let now = clock.now()
        try update(id) { item in
            if item.state == .delivered { return }
            switch outcome {
            case .unreachable(let why):
                backoff(&item, now: now, reason: why)
            case .response(let status, let digest):
                switch status {
                case 200, 201:
                    if digest == nil {
                        // The Mac said yes without proving it holds these bytes (no receipt): the note stays, and goes again.
                        backoff(&item, now: now, reason: "Your Mac's reply didn't confirm the recording.")
                    } else if digest == item.sha256 {
                        item.state = .delivered
                        item.delivered = now
                        item.nextAttempt = nil
                        item.lastError = nil
                        confirmed = true
                    } else {
                        item.state = .rejected("The Mac stored different bytes than were sent.")
                        item.nextAttempt = nil
                    }
                case VoiceOff.status:
                    // Kept, not rejected and not "pair again", and not resent by itself (each try would upload the whole recording
                    // again): the person's "Try again now" sends it once voice notes are on.
                    backoff(&item, now: now, reason: VoiceOff.sentence)
                    item.nextAttempt = nil
                case 401, 403:
                    item.state = .needsPairing
                    item.nextAttempt = nil
                    item.lastError = "This device needs to be paired again."
                case 400, 409, 413:
                    item.attempts += 1
                    item.state = .rejected("The Mac refused this note (\(status)).")
                    item.nextAttempt = nil
                default:
                    backoff(&item, now: now, reason: "The Mac answered with status \(status).")
                }
            }
        }
        if confirmed { try storage.deletePayload(id: id) }
    }

    private func backoff(_ item: inout OutboxItem, now: Date, reason: String) {
        item.attempts += 1
        item.state = .waitingForMac
        item.nextAttempt = now.addingTimeInterval(retry.delay(afterAttempts: item.attempts))
        item.lastError = reason
    }

    /// Foreground, a network change or a background refresh: everything waiting is due now, except notes the Mac refused because voice
    /// notes are off there, unless `includingVoiceOff` (the person tapped "Try again now"). Does not reset the attempt count, so
    /// backoff continues if it fails again.
    public func retryNow(includingVoiceOff: Bool = false) throws {
        for i in items.indices where items[i].state == .waitingForMac && (includingVoiceOff || !isPausedForVoiceOff(items[i])) {
            if isPausedForVoiceOff(items[i]) { items[i].lastError = nil } // the pause ends; a new 423 sets it again
            items[i].nextAttempt = clock.now()
        }
        try persist()
    }

    /// After a new pairing: notes that needed it go back in the queue.
    public func resumeAfterPairing() throws {
        for i in items.indices where items[i].state == .needsPairing && isForActiveMac(items[i]) {
            items[i].state = .queued
            items[i].lastError = nil
        }
        try persist()
    }

    /// An upload that was in flight when the app died is queued again; the server's idempotence makes a repeat harmless.
    private func recoverInterrupted() {
        for i in items.indices where items[i].state == .sending { items[i].state = .queued }
    }

    // MARK: limits

    /// Marks undelivered notes older than 7 days. They stay, and show as "not delivered".
    public func refreshStale() throws {
        let now = clock.now()
        for i in items.indices where items[i].state != .delivered {
            items[i].stale = now.timeIntervalSince(items[i].created) > limits.staleAfter
        }
        try persist()
    }

    /// Drops delivered notes more than 7 days after the Mac confirmed them (their audio went when it did). Undelivered notes are
    /// never dropped. Returns the ids removed, so the caller can drop what it kept beside them.
    @discardableResult
    public func pruneDelivered() throws -> [String] {
        let now = clock.now()
        let gone = items.filter { $0.state == .delivered && now.timeIntervalSince($0.delivered ?? $0.created) > limits.staleAfter }.map(\.id)
        guard !gone.isEmpty else { return [] }
        items.removeAll { gone.contains($0.id) }
        try persist()
        return gone
    }

    /// "Forget this Mac": its delivered notes are only a record of what was sent there, so they go with it. Undelivered ones stay.
    @discardableResult
    public func removeDelivered(forMac mac: String) throws -> [String] {
        let gone = items.filter { $0.state == .delivered && $0.mac == mac }.map(\.id)
        guard !gone.isEmpty else { return [] }
        items.removeAll { gone.contains($0.id) }
        try persist()
        return gone
    }

    public var undeliveredCount: Int { items.filter { $0.state != .delivered }.count }
    /// More than 50 undelivered notes: the app says so; nothing is dropped.
    public var isOverLimit: Bool { undeliveredCount > limits.maxNotesBeforeWarning }

    // MARK: removing

    /// Only the person removes an undelivered note. A delivered one can be tidied away.
    public func remove(id: String) throws {
        guard let i = items.firstIndex(where: { $0.id == id }) else { throw OutboxError.unknownNote }
        let wasDelivered = items[i].state == .delivered
        items.remove(at: i)
        try persist()
        if !wasDelivered { try storage.deletePayload(id: id) }
    }

    // MARK: plumbing

    private func update(_ id: String, _ change: (inout OutboxItem) -> Void) throws {
        guard let i = items.firstIndex(where: { $0.id == id }) else { throw OutboxError.unknownNote }
        change(&items[i])
        try persist()
    }

    private func persist() throws { try storage.save(items) }
}
