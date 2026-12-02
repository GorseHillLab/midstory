import Foundation
import CryptoKit
import MidstoryKit

/// Launch arguments. `--demo` runs the watch app with invented items and a fake recording: no microphone, no phone, no files kept.
/// `--screen <name>` opens one screen at once (`items`, `item`, `recording`, `notes`), so the simulator can be photographed.
enum LaunchOptions {
    static let args = CommandLine.arguments
    static var demo: Bool { args.contains("--demo") }
    static var screen: String? {
        guard let i = args.firstIndex(of: "--screen"), args.indices.contains(i + 1) else { return nil }
        return args[i + 1]
    }
}

/// Where the watch keeps its recordings and its outbox: Application Support, out of backups. The watch holds no token and no
/// address: only the item labels the phone last sent, its own undelivered recordings and their statuses.
struct WatchFiles: Sendable {
    let root: URL

    static func standard(demo: Bool) -> WatchFiles {
        let fm = FileManager.default
        var base = demo ? fm.temporaryDirectory.appendingPathComponent("midstory-watch-demo", isDirectory: true)
                        : ((try? fm.url(for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true))?
                            .appendingPathComponent("Midstory", isDirectory: true) ?? fm.temporaryDirectory.appendingPathComponent("midstory", isDirectory: true))
        if demo { try? fm.removeItem(at: base) }
        try? fm.createDirectory(at: base.appendingPathComponent("audio", isDirectory: true), withIntermediateDirectories: true)
        var values = URLResourceValues()
        values.isExcludedFromBackup = true
        try? base.setResourceValues(values)
        return WatchFiles(root: base)
    }

    var outbox: URL { root.appendingPathComponent("outbox.json") }
    var context: URL { root.appendingPathComponent("context.json") }
    var audio: URL { root.appendingPathComponent("audio", isDirectory: true) }
    func audioFile(_ id: String) -> URL { audio.appendingPathComponent(id + ".m4a") }
}

struct FileWatchOutboxStorage: WatchOutboxStorage {
    let files: WatchFiles

    /// A missing file is an empty outbox. A file that is there and can't be read or decoded is an error, and is left alone.
    func load() throws -> [WatchOutboxEntry] {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        return try StoredJSON.read([WatchOutboxEntry].self, at: files.outbox, whenMissing: [], decoder: decoder)
    }

    func save(_ entries: [WatchOutboxEntry]) throws {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        try encoder.encode(entries).write(to: files.outbox, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
    }

    func deleteAudio(id: String) throws { try? FileManager.default.removeItem(at: files.audioFile(id)) }
}

/// The last item list, kept so the list is there when the phone is out of reach. Labels only.
enum ContextStore {
    static func save(_ context: WatchContext, to url: URL) {
        let rows = context.items.map { ["kind": $0.kind.rawValue, "ref": $0.reference, "label": $0.label, "reword": $0.canReword ? "1" : "0"] }
        if let data = try? JSONEncoder().encode(rows) { try? data.write(to: url, options: .atomic) }
    }

    static func load(from url: URL) -> WatchContext? {
        guard let data = try? Data(contentsOf: url), let rows = try? JSONDecoder().decode([[String: String]].self, from: data) else { return nil }
        let items: [[String: Any]] = rows.map { ["kind": $0["kind"] ?? "", "ref": $0["ref"] ?? "", "label": $0["label"] ?? "", "reword": $0["reword"] == "1"] }
        return WatchContext(dictionary: ["schema": WatchContext.schema, "items": items])
    }
}

enum FileDigest {
    static func sha256(of url: URL) throws -> (hex: String, bytes: Int) {
        let data = try Data(contentsOf: url, options: .mappedIfSafe)
        return (SHA256.hash(data: data).map { String(format: "%02x", $0) }.joined(), data.count)
    }
}

/// The invented items the demo shows. No real names or places.
enum DemoItems {
    static let items: [WatchItem] = [
        WatchItem(kind: .question, reference: "demo-question-1", label: "Send the Example Corp report to Pat Example?"),
        WatchItem(kind: .card, reference: "demo-card-1", label: "Weekly digest"),
        WatchItem(kind: .line, reference: "Commitments/Open.md@1c908498", label: "Call Pat Example about the budget", canReword: true),
        WatchItem(kind: .line, reference: "Commitments/Open.md@5d2e7a10", label: "Book the room for Friday's review", canReword: true),
        WatchItem(kind: .line, reference: "Notes/Daily.md@9b3f0c21", label: "Draft the agenda"),
    ]
}
