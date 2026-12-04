import Foundation

/// How a Markdown line reads in the "What is it about?" list: no list marker, no `[ ]` box, `[[Name]]` and `[[Name|Shown]]` as the
/// name shown. A ticked line starts "Done: ". Only the label changes; the item id a note is sent with never goes through here.
public enum NoteLineLabel {
    public static func clean(_ line: String) -> String {
        var s = dropMarker(line.trimmingCharacters(in: .whitespaces))
        var done = false
        for (box, isDone) in [("[ ]", false), ("[x]", true), ("[X]", true)] where s.hasPrefix(box) && (s.count == 3 || s.dropFirst(3).first == " ") {
            s = String(s.dropFirst(3)).trimmingCharacters(in: .whitespaces)
            done = isDone
            break
        }
        s = links(s)
        if s.isEmpty { return line.trimmingCharacters(in: .whitespacesAndNewlines) }
        return done ? "Done: " + s : s
    }

    /// `- `, `* `, `+ ` or `1. ` / `1) ` at the start (a marker needs a space after it, so `**bold**` and `-5` are left alone).
    private static func dropMarker(_ s: String) -> String {
        if let first = s.first, "-*+".contains(first), s.dropFirst().first == " " {
            return String(s.dropFirst(2)).trimmingCharacters(in: .whitespaces)
        }
        let digits = s.prefix { $0.isASCII && $0.isNumber }
        if !digits.isEmpty, digits.count <= 9 {
            let rest = s.dropFirst(digits.count)
            if let p = rest.first, ".)".contains(p), rest.dropFirst().first == " " {
                return String(rest.dropFirst(2)).trimmingCharacters(in: .whitespaces)
            }
        }
        return s
    }

    /// `[[Name]]` becomes Name and `[[Name|Shown]]` becomes Shown; an unclosed `[[`, an empty one and other brackets stay as they are.
    private static func links(_ s: String) -> String {
        var out = ""
        var rest = Substring(s)
        while let open = rest.range(of: "[[") {
            out += rest[..<open.lowerBound]
            let after = rest[open.upperBound...]
            guard let close = after.range(of: "]]"), !after[..<close.lowerBound].isEmpty, !after[..<close.lowerBound].contains("\n") else {
                out += rest[open.lowerBound...]
                return out
            }
            let inside = after[..<close.lowerBound]
            let shown = inside.firstIndex(of: "|").map { inside[inside.index(after: $0)...] } ?? inside
            out += shown.isEmpty ? inside : shown
            rest = after[close.upperBound...]
        }
        return out + rest
    }
}
