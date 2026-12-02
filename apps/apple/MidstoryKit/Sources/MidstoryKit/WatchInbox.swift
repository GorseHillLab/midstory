import Foundation
import CryptoKit

// The phone's side of a file from the watch (design, section 3, steps 3 and 4).
//
// `session(_:didReceive:)` must move the file before it returns, because the system deletes it afterwards. So that step does only
// that: `stage` moves the file into the app's own inbox folder and writes the metadata beside it. Both are durable, so a crash
// between the two steps loses nothing. `drain` then checks each staged note and hands it to the app's outbox (`WatchNoteSink`),
// whose upload path (proof, idempotent resend by note id) sends it to the Mac.
//
// Nothing here looks at the phone's list of targets: a note made against a list that has gone stale is sent all the same, and the
// Mac decides (it holds the note, with its transcript, if the item changed).

/// File operations behind a protocol, so a test can watch the order they happen in.
public protocol InboxFileOps: Sendable {
    func createFolder(_ url: URL) throws
    func move(_ from: URL, to: URL) throws
    func write(_ data: Data, to: URL) throws
    func read(_ url: URL) throws -> Data
    func remove(_ url: URL)
    func exists(_ url: URL) -> Bool
    func list(_ folder: URL) -> [URL]
}

public struct LocalInboxFileOps: InboxFileOps {
    public init() {}
    public func createFolder(_ url: URL) throws { try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true) }
    public func move(_ from: URL, to: URL) throws { try FileManager.default.moveItem(at: from, to: to) }
    public func write(_ data: Data, to url: URL) throws { try data.write(to: url, options: .atomic) }
    public func read(_ url: URL) throws -> Data { try Data(contentsOf: url) }
    public func remove(_ url: URL) { try? FileManager.default.removeItem(at: url) }
    public func exists(_ url: URL) -> Bool { FileManager.default.fileExists(atPath: url.path) }
    public func list(_ folder: URL) -> [URL] { (try? FileManager.default.contentsOfDirectory(at: folder, includingPropertiesForKeys: nil)) ?? [] }
}

/// The app's outbox, as the inbox sees it. The phone's version moves the staged file to the app's audio folder, adds the note to the
/// existing `Outbox` and keeps the target record.
public protocol WatchNoteSink {
    /// Takes the staged file (the sink moves or deletes it). Throws to leave the note staged for the next drain; throws
    /// `OutboxError.conflict` or `.badID` for a note that can never be accepted.
    func accept(_ metadata: VoiceNoteMetadata, stagedFile: URL) throws
}

public enum WatchStageResult: Equatable, Sendable {
    /// The file is in the app's folder.
    case staged(id: String)
    /// The metadata isn't a valid watch note. The file is not kept (the system deletes it); the watch is told.
    case refused(String)
    /// The folder couldn't be written to; the system will still delete the file. Rare: out of space.
    case failed(String)
}

public struct WatchDrainReport: Equatable, Sendable {
    public var queued: [String] = []
    /// Kept in `refused/`, never sent: bad digest, wrong size, a different note under the same id.
    public var refused: [String] = []
    /// Left staged for the next drain.
    public var waiting: [String] = []
}

/// Thread-safe: `stage` runs on WatchConnectivity's queue, `drain` on the main actor.
public final class WatchInbox: @unchecked Sendable {
    public let folder: URL
    private let files: InboxFileOps
    private let lock = NSLock()

    public init(folder: URL, files: InboxFileOps = LocalInboxFileOps()) {
        self.folder = folder
        self.files = files
    }

    var refusedFolder: URL { folder.appendingPathComponent("refused", isDirectory: true) }
    func audio(_ id: String) -> URL { folder.appendingPathComponent(id + ".m4a") }
    func sidecar(_ id: String) -> URL { folder.appendingPathComponent(id + ".json") }

    /// Step 3. Call it from `session(_:didReceive:)` and return only when it has: it moves the file into the app's own folder.
    /// The sidecar is written after the move. (A crash between the two, a few microseconds apart, would leave audio with no details;
    /// the watch's own copy is still there then, because it is deleted only once the transfer succeeded.)
    @discardableResult
    public func stage(file: URL, metadata: [String: Any]) -> WatchStageResult {
        lock.lock(); defer { lock.unlock() }
        let parsed: VoiceNoteMetadata
        do { parsed = try VoiceNoteMetadata(watchDictionary: metadata) } catch { return .refused(error.localizedDescription) }
        do {
            try files.createFolder(folder)
            if files.exists(audio(parsed.id)) {
                files.remove(file) // a second delivery of the same id: the first copy is already here
            } else {
                try files.move(file, to: audio(parsed.id))
            }
            try files.write(try parsed.encoded(), to: sidecar(parsed.id))
            return .staged(id: parsed.id)
        } catch {
            return .failed(error.localizedDescription)
        }
    }

    /// Ids waiting to be queued.
    public func stagedIDs() -> [String] {
        files.list(folder).filter { $0.pathExtension == "json" }.map { $0.deletingPathExtension().lastPathComponent }.sorted()
    }

    /// Step 3, second half: checks each staged note and queues it in the app's outbox.
    @discardableResult
    public func drain(into sink: WatchNoteSink) -> WatchDrainReport {
        lock.lock(); defer { lock.unlock() }
        var report = WatchDrainReport()
        for id in stagedIDs() {
            guard let data = try? files.read(sidecar(id)), let meta = try? VoiceNoteMetadata.decode(data), meta.id == id,
                  let bytes = try? files.read(audio(id)), bytes.count == meta.body.bytes, Self.sha256(bytes) == meta.body.sha256 else {
                refuse(id)
                report.refused.append(id)
                continue
            }
            do {
                try sink.accept(meta, stagedFile: audio(id))
                files.remove(sidecar(id))
                files.remove(audio(id)) // the sink moved it; this is a no-op unless it only copied
                report.queued.append(id)
            } catch OutboxError.conflict {
                refuse(id)
                report.refused.append(id)
            } catch {
                report.waiting.append(id)
            }
        }
        return report
    }

    /// A note that can't be sent is kept where the person's own tools can find it, not deleted.
    private func refuse(_ id: String) {
        try? files.createFolder(refusedFolder)
        for url in [audio(id), sidecar(id)] where files.exists(url) {
            try? files.move(url, to: refusedFolder.appendingPathComponent(url.lastPathComponent))
        }
    }

    static func sha256(_ data: Data) -> String { SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined() }
}
