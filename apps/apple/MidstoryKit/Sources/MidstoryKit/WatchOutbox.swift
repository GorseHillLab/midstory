import Foundation

// The watch's own outbox: notes waiting to go to the phone. Pure logic; the watch app supplies storage and the transfer call.
// Rules (design, section 3): a copy is deleted only after `session(_:didFinish:error:)` reports success; past 50 notes or 7 days
// old, notes stay and show as "not delivered" until the person deletes them. Nothing is dropped silently.

public enum WatchTransfer: String, Codable, Sendable {
    /// Not handed to WatchConnectivity yet (or the last transfer failed).
    case pending
    /// `transferFile` was called; the system is delivering it.
    case transferring
    /// The system reported success: the phone has the file, and the watch's copy is gone.
    case sent
}

public struct WatchOutboxEntry: Codable, Equatable, Sendable {
    public var id: String
    public var created: Date
    /// The note's metadata in its wire JSON, kept beside the audio.
    public var metadata: Data
    public var transfer: WatchTransfer
    public var status: WatchNoteStatus
    public var attempts: Int
    public var lastError: String?
    /// Over 7 days old and not delivered.
    public var stale: Bool

    /// What to show under the note.
    public var shownStatus: WatchNoteStatus { stale && transfer != .sent && status.rank == 0 ? .notDelivered : status }
}

public protocol WatchOutboxStorage: Sendable {
    func load() throws -> [WatchOutboxEntry]
    func save(_ entries: [WatchOutboxEntry]) throws
    /// Deletes the watch's copy of the audio.
    func deleteAudio(id: String) throws
}

public final class InMemoryWatchOutboxStorage: WatchOutboxStorage, @unchecked Sendable {
    private let lock = NSLock()
    private var entries: [WatchOutboxEntry] = []
    private var deleted: [String] = []
    public init() {}
    public var deletedAudio: [String] { lock.lock(); defer { lock.unlock() }; return deleted }
    public func load() throws -> [WatchOutboxEntry] { lock.lock(); defer { lock.unlock() }; return entries }
    public func save(_ entries: [WatchOutboxEntry]) throws { lock.lock(); defer { lock.unlock() }; self.entries = entries }
    public func deleteAudio(id: String) throws { lock.lock(); defer { lock.unlock() }; deleted.append(id) }
}

/// Hands one file and its metadata to the system's transfer queue. The watch app's version calls `WCSession.transferFile`.
public protocol FileTransferring {
    func transfer(file: URL, metadata: [String: Any], id: String)
}

/// Not thread-safe: call from one actor (the watch app's main actor).
public final class WatchOutbox {
    public static let maxNotesBeforeWarning = 50
    public static let staleAfter: TimeInterval = 7 * 24 * 3600

    public private(set) var entries: [WatchOutboxEntry]
    private let storage: WatchOutboxStorage
    private let clock: Clock

    public init(storage: WatchOutboxStorage, clock: Clock = SystemClock()) throws {
        self.storage = storage
        self.clock = clock
        entries = try storage.load()
        try refreshStale()
    }

    /// Keeps a finished recording's note. The audio file is already in the watch's own folder.
    @discardableResult
    public func add(_ metadata: VoiceNoteMetadata) throws -> WatchOutboxEntry {
        if let existing = entries.first(where: { $0.id == metadata.id }) { return existing }
        let entry = WatchOutboxEntry(id: metadata.id, created: clock.now(), metadata: try metadata.encoded(), transfer: .pending,
                                     status: .onWatch, attempts: 0, lastError: nil, stale: false)
        entries.append(entry)
        try persist()
        return entry
    }

    /// Notes to hand to the system now, oldest first.
    public func pending() -> [WatchOutboxEntry] { entries.filter { $0.transfer == .pending }.sorted { $0.created < $1.created } }

    /// Hands every pending note to the transfer queue. Returns how many.
    @discardableResult
    public func sendPending(via transfer: FileTransferring, audio: (String) -> URL) throws -> Int {
        var n = 0
        for e in pending() {
            guard let meta = try? VoiceNoteMetadata.decode(e.metadata) else { continue }
            try update(e.id) { $0.transfer = .transferring }
            transfer.transfer(file: audio(e.id), metadata: meta.watchDictionary(), id: e.id)
            n += 1
        }
        return n
    }

    /// `session(_:didFinish:error:)`. Success: the phone has the file, so the watch's copy goes. Failure: the note stays and goes again.
    public func transferFinished(id: String, error: String?) throws {
        guard entries.contains(where: { $0.id == id }) else { return }
        if let error = error {
            try update(id) { $0.transfer = .pending; $0.attempts += 1; $0.lastError = error }
            return
        }
        try update(id) {
            $0.transfer = .sent
            $0.lastError = nil
            if $0.status.rank < WatchNoteStatus.onPhone.rank { $0.status = .onPhone }
        }
        try storage.deleteAudio(id: id)
    }

    /// After a relaunch: a note marked as transferring that the system no longer lists goes back to pending (a repeat is harmless,
    /// the phone and the Mac take a second delivery of the same id as a no-op).
    public func reconcile(outstandingIDs: Set<String>) throws {
        for i in entries.indices where entries[i].transfer == .transferring && !outstandingIDs.contains(entries[i].id) {
            entries[i].transfer = .pending
        }
        try persist()
    }

    /// A status from the phone. Progress only moves forward. It changes what is shown and nothing else: the watch's copy goes only
    /// when `transferFinished` reports success (design, section 3, step 5). If that callback is lost, `reconcile` sends the note
    /// again after a relaunch, and every hop takes a second delivery of the same id as a no-op.
    public func apply(_ update: WatchStatusUpdate) throws {
        guard let e = entries.first(where: { $0.id == update.id }), update.status.rank >= e.status.rank else { return }
        try self.update(update.id) { $0.status = update.status }
    }

    /// Marks undelivered notes older than 7 days. They stay.
    public func refreshStale() throws {
        let now = clock.now()
        for i in entries.indices { entries[i].stale = entries[i].transfer != .sent && now.timeIntervalSince(entries[i].created) > Self.staleAfter }
        try persist()
    }

    public var undeliveredCount: Int { entries.filter { $0.transfer != .sent }.count }
    public var isOverLimit: Bool { undeliveredCount > Self.maxNotesBeforeWarning }

    /// Only the person removes a note.
    public func remove(id: String) throws {
        guard let i = entries.firstIndex(where: { $0.id == id }) else { throw OutboxError.unknownNote }
        let was = entries[i]
        entries.remove(at: i)
        try persist()
        if was.transfer != .sent { try storage.deleteAudio(id: id) }
    }

    private func update(_ id: String, _ change: (inout WatchOutboxEntry) -> Void) throws {
        guard let i = entries.firstIndex(where: { $0.id == id }) else { throw OutboxError.unknownNote }
        change(&entries[i])
        try persist()
    }

    private func persist() throws { try storage.save(entries) }
}
