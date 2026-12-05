import Foundation
import CryptoKit
import MidstoryKit

/// Launch arguments. `--demo` runs the whole app against the stand-in Lookout inside it (invented data, no Mac, no keychain, no
/// camera or microphone prompt). `--screen <name>` opens one screen at once, so the simulator can be photographed without a tap.
enum LaunchOptions {
    static let args = CommandLine.arguments
    static var demo: Bool { args.contains("--demo") }
    static var screen: String? {
        guard let i = args.firstIndex(of: "--screen"), args.indices.contains(i + 1) else { return nil }
        return args[i + 1]
    }
}

/// Small settings kept outside the keychain: nothing secret (the token is only ever in the keychain).
enum Prefs {
    private static let d = UserDefaults.standard
    static var baseURL: URL? {
        get { d.string(forKey: "base").flatMap(URL.init(string:)) }
        set { d.set(newValue?.absoluteString, forKey: "base") }
    }
    /// The host of the last Mac this phone paired with. Kept after "Forget this Mac", so a code for another tailnet is still asked
    /// about twice. Nothing secret.
    static var lastPairedHost: String? {
        get { d.string(forKey: "lastPairedHost") }
        set { d.set(newValue, forKey: "lastPairedHost") }
    }
    /// When the phone was last paired (saved in `confirm()`): a watch note made earlier was not made for this Mac.
    static var pairedAt: Date? {
        get { d.object(forKey: "pairedAt") as? Date }
        set { d.set(newValue, forKey: "pairedAt") }
    }
    /// True after the first launch of this install. Preferences go when the app is deleted (the keychain does not), so a false value
    /// together with no paired Mac means a fresh install.
    static var hasLaunched: Bool {
        get { d.bool(forKey: "hasLaunched") }
        set { d.set(newValue, forKey: "hasLaunched") }
    }
    /// True once the one-time stamping of notes kept from before the phone recorded a Mac has run.
    static var legacyStamped: Bool {
        get { d.bool(forKey: "legacyStamped") }
        set { d.set(newValue, forKey: "legacyStamped") }
    }
    static var lastBlocking: Int {
        get { d.integer(forKey: "lastBlocking") }
        set { d.set(newValue, forKey: "lastBlocking") }
    }
}

/// A token store that forgets: demo mode never touches the real keychain.
final class MemoryTokenStore: TokenStore, @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String: String] = [:]
    func token(forAccount a: String) throws -> String? { lock.lock(); defer { lock.unlock() }; return items[a] }
    func saveToken(_ t: String, forAccount a: String) throws { lock.lock(); items[a] = t; lock.unlock() }
    func deleteToken(forAccount a: String) throws { lock.lock(); items[a] = nil; lock.unlock() }
}

/// Where the outbox lives: Application Support, kept out of backups (the audio is the person's own and waits for the Mac, not for
/// iCloud). Demo mode uses a temporary folder so it leaves nothing behind.
struct PhoneFiles: Sendable {
    let root: URL

    static func standard(demo: Bool) -> PhoneFiles {
        let fm = FileManager.default
        var base = demo ? fm.temporaryDirectory.appendingPathComponent("midstory-demo", isDirectory: true)
                        : (try? fm.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))?
                            .appendingPathComponent("Midstory", isDirectory: true) ?? fm.temporaryDirectory.appendingPathComponent("midstory", isDirectory: true)
        try? fm.createDirectory(at: base, withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? base.setResourceValues(values)
        return PhoneFiles(root: base)
    }

    var outbox: URL { root.appendingPathComponent("outbox.json") }
    var records: URL { root.appendingPathComponent("notes.json") }
    var audio: URL { root.appendingPathComponent("audio", isDirectory: true) }
    func audioFile(_ id: String) -> URL { audio.appendingPathComponent(id + ".m4a") }
}

/// The outbox on disk: a JSON list, and the audio files beside it.
struct FileOutboxStorage: OutboxStorage {
    let files: PhoneFiles

    /// A missing file is an empty outbox. A file that is there and can't be read or decoded is an error, and is left alone.
    func load() throws -> [OutboxItem] {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try StoredJSON.read([OutboxItem].self, at: files.outbox, whenMissing: [], decoder: decoder)
    }

    func save(_ items: [OutboxItem]) throws {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        try encoder.encode(items).write(to: files.outbox, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    func deletePayload(id: String) throws {
        try? FileManager.default.removeItem(at: files.audioFile(id))
    }
}

/// Which note was for which item (the outbox doesn't keep the target, and a draft reply is shown on its question).
struct NoteRecordStore {
    let files: PhoneFiles

    /// Throws when the file is there and can't be read: the caller must not save over it.
    func loadChecked() throws -> [String: NoteRecord] {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try StoredJSON.read([String: NoteRecord].self, at: files.records, whenMissing: [:], decoder: decoder)
    }

    func load() -> [String: NoteRecord] { (try? loadChecked()) ?? [:] }

    func save(_ records: [String: NoteRecord]) {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        if let data = try? encoder.encode(records) {
            try? data.write(to: files.records, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        }
    }
}

enum FileDigest {
    static func sha256(of url: URL) throws -> (hex: String, bytes: Int) {
        let data = try Data(contentsOf: url, options: .mappedIfSafe)
        return (SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined(), data.count)
    }
}

/// The words the phone shows for a note's state (design, section 5).
enum NoteWords {
    static func outbox(_ item: OutboxItem) -> String {
        switch item.state {
        case .queued, .sending: return "Sending…"
        case .waitingForMac:
            if item.lastError == VoiceOff.sentence { return VoiceOff.sentence } // not "pair again": the note is kept
            return "Waiting for your Mac (is Tailscale on? is your Mac awake?)"
        case .needsPairing: return "This phone needs to be paired again."
        case .rejected(let why): return why
        case .delivered: return "Delivered."
        }
    }

    static func held(_ item: OutboxItem) -> String {
        "Made for a different Mac than the one this phone is paired with now. It has not been sent."
    }

    static func status(_ s: VoiceNoteStatus) -> String {
        switch s.state {
        case "received", "transcribing": return "Your Mac is writing it down…"
        case "added": return "Added. You can undo it under Changes."
        case "kept": return "Kept for the next Commitments run."
        case "draft_reply": return "A draft reply is waiting on the question."
        case "held": return "Held: \(s.reason ?? "the line changed")."
        case "failed": return "Failed: \(s.reason ?? "it could not be turned into text")."
        case "answered": return "Answered."
        case "discarded": return "Dropped."
        case "declined": return "Declined."
        default: return s.state
        }
    }
}
