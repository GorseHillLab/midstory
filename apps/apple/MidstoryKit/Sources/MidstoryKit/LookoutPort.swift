import Foundation

/// The port the Lookout service listens on, read from a home's `config.toml` (`[lookout]` table, `port = N`; default 8765).
/// A small reader for this one key, so the app doesn't need a TOML library. Anything it doesn't understand gives the default.
public enum LookoutPort {
    public static let defaultPort = 8765

    public static func read(fromConfig text: String) -> Int {
        var inLookout = false
        for raw in text.split(whereSeparator: \.isNewline) {
            let line = raw.trimmingCharacters(in: .whitespaces)
            if line.isEmpty || line.hasPrefix("#") { continue }
            if line.hasPrefix("[") {
                inLookout = line.hasPrefix("[lookout]") && line.dropFirst("[lookout]".count).trimmingCharacters(in: .whitespaces).isEmpty
                    || line.hasPrefix("[lookout]") && line.dropFirst("[lookout]".count).trimmingCharacters(in: .whitespaces).hasPrefix("#")
                continue
            }
            guard inLookout, let eq = line.firstIndex(of: "=") else { continue }
            guard line[..<eq].trimmingCharacters(in: .whitespaces) == "port" else { continue }
            var value = line[line.index(after: eq)...]
            if let hash = value.firstIndex(of: "#") { value = value[..<hash] }
            if let n = Int(value.trimmingCharacters(in: .whitespaces)), (1...65535).contains(n) { return n }
            return defaultPort
        }
        return defaultPort
    }
}
