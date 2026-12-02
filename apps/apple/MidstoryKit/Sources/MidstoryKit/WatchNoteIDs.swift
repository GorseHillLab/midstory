import Foundation

/// Which notes came from the watch (a small list of ids, no text), so the phone knows whose status to send back.
public struct WatchNoteIDs {
    public let url: URL

    public init(url: URL) { self.url = url }

    /// A missing file is an empty list; a file that is there and can't be read throws and is left alone.
    public func loadChecked() throws -> Set<String> {
        Set(try StoredJSON.read([String].self, at: url, whenMissing: [], decoder: JSONDecoder()))
    }

    public func load() -> Set<String> { (try? loadChecked()) ?? [] }

    /// Never saves over a file that is there and can't be read.
    public func save(_ ids: Set<String>) {
        guard (try? loadChecked()) != nil else { return }
        if let data = try? JSONEncoder().encode(ids.sorted()) {
            try? data.write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        }
    }
}
