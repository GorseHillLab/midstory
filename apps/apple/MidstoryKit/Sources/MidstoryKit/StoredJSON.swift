import Foundation

/// Reading a list the app keeps on disk (the outbox, the note records), telling "the file isn't there yet" from "the file is there and
/// can't be read or decoded". Only the first is an empty list. The second must never be treated as empty: the next save would write
/// over a file that may still be fine (a locked phone, a newer app's format, a bad block) and the notes in it would be gone.
public enum StoredJSON {
    public enum ReadError: Error, Equatable, LocalizedError {
        case unreadable
        public var errorDescription: String? { OutboxProblem.sentence }
    }

    /// - Returns: `whenMissing` if there is no file; the decoded value otherwise.
    /// - Throws: `ReadError.unreadable` if a file is there and can't be read or decoded. The file is left alone.
    public static func read<T: Decodable>(_ type: T.Type, at url: URL, whenMissing: T, decoder: JSONDecoder) throws -> T {
        guard FileManager.default.fileExists(atPath: url.path) else { return whenMissing }
        do {
            return try decoder.decode(T.self, from: try Data(contentsOf: url))
        } catch {
            throw ReadError.unreadable
        }
    }
}

public enum OutboxProblem {
    /// The one sentence shown when a list of waiting notes can't be opened.
    public static let sentence = "Midstory can't read the list of notes waiting to go, so it won't record new ones until that is fixed. Nothing has been deleted."
}

/// A storage that holds nothing and writes nothing: stands in for a file that can't be read, so that nothing is saved over it.
final class FrozenOutboxStorage: OutboxStorage {
    func load() throws -> [OutboxItem] { [] }
    func save(_ items: [OutboxItem]) throws {}
    func deletePayload(id: String) throws {}
}

final class FrozenWatchOutboxStorage: WatchOutboxStorage {
    func load() throws -> [WatchOutboxEntry] { [] }
    func save(_ entries: [WatchOutboxEntry]) throws {}
    func deleteAudio(id: String) throws {}
}

extension Outbox {
    /// Opens the outbox. If the stored list can't be read, the outbox is empty and frozen (it never writes), `problem` says so in one
    /// sentence, and the caller refuses to record new notes until a later call succeeds.
    public static func open(storage: OutboxStorage, clock: Clock = SystemClock()) -> (outbox: Outbox, problem: String?) {
        do {
            return (try Outbox(storage: storage, clock: clock), nil)
        } catch {
            // The frozen storage can't fail, so this can't either.
            return (try! Outbox(storage: FrozenOutboxStorage(), clock: clock), OutboxProblem.sentence)
        }
    }
}

extension WatchOutbox {
    public static func open(storage: WatchOutboxStorage, clock: Clock = SystemClock()) -> (outbox: WatchOutbox, problem: String?) {
        do {
            return (try WatchOutbox(storage: storage, clock: clock), nil)
        } catch {
            return (try! WatchOutbox(storage: FrozenWatchOutboxStorage(), clock: clock), OutboxProblem.sentence)
        }
    }
}
