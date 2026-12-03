import Foundation

/// Demo mode: a stand-in Lookout that lives inside the app, with invented people and notes and no Mac, so every screen can be
/// shown (to App Review, or to someone trying the app first). The app talks to it through the same `APIClient` as a real Mac, over
/// this `HTTPTransport`, so the demo exercises the real decoding. It holds no token, makes no network call and writes nothing.
/// Everything here is made up ("Pat Example", "Example Corp").
public final class DemoLookout: HTTPTransport, @unchecked Sendable {
    public static let baseURL = URL(string: "https://demo-mac.example.ts.net")!
    public static let token = "demo-token-not-a-secret"

    /// Fixed ids so a screenshot or a link (`midstory://asks/<id>`) can name a demo question. 26 base32 characters, like a real id.
    public static func askId(_ letter: Character) -> String { "demoask\(letter)" + String(repeating: "a", count: 18) }
    public static let questionId = askId("a")
    public static let applyId = askId("b")
    public static let unshownId = askId("c")
    public static let cardId = askId("d")

    private struct DemoAsk {
        var id: String
        var kind: String
        var title: String
        var body: String
        var options: [[String: Any]]
        var blocks: Bool
        var plan: [String: Any]?
    }

    private let lock = NSLock()
    private var asks: [DemoAsk]
    private var changes: [[String: Any]]
    private var notes: [String: [String: Any]] = [:]
    private var counter = 0

    public init() {
        let yes: [String: Any] = ["id": "yes", "label": "Do it", "recommended": true]
        let no: [String: Any] = ["id": "no", "label": "Not now", "recommended": false]
        asks = [
            DemoAsk(id: Self.questionId, kind: "question", title: "Move the Example Corp notes into Archive/?",
                    body: "Three notes about Example Corp haven't been touched since June. Nothing moves until you say so.",
                    options: [yes, no], blocks: true, plan: nil),
            DemoAsk(id: Self.applyId, kind: "question", title: "Add Pat Example's reply to today's note?",
                    body: "A summary of the call with Pat Example, as one new line in today's daily note.",
                    options: [yes, no], blocks: false,
                    plan: ["ok": true, "diffs": [[
                        "path": "Daily/2026-12-02.md",
                        "diff": "--- a/Daily/2026-12-02.md\n+++ b/Daily/2026-12-02.md\n@@ -1,2 +1,3 @@\n # Wednesday\n - Send the agenda to Sam Sample\n+- Call with Pat Example: the Q3 numbers come Monday\n",
                    ]]]),
            DemoAsk(id: Self.unshownId, kind: "question", title: "Tidy Projects/Example.md?",
                    body: "The change this would make can't be shown right now.",
                    options: [yes, no], blocks: false, plan: ["ok": false, "diffs": [[String: Any]]()]),
            DemoAsk(id: Self.cardId, kind: "card", title: "FYI: the backup ran",
                    body: "Last night's backup finished. Nothing needs doing.", options: [], blocks: false, plan: nil),
        ]
        changes = [
            Self.change(run: "20261202T130000Z-0a1b2c3d", kind: "apply", summary: "Added the Q3 numbers to Commitments/Open.md",
                        module: "commitments", files: 1, person: false, canUndo: true, via: nil),
            Self.change(run: "20261201T170000Z-4e5f6a7b", kind: "apply", summary: "Added a detail under \"Review the badge design\"",
                        module: "you", files: 1, person: true, canUndo: true, via: "app-iphone"),
        ]
    }

    // MARK: pages (the web screens, in demo mode)

    public var summaryStatus: String { "Midstory is working. Questions are waiting for you.\n\nJob              State   Last run  Result\ncommitments.sweep shadow  2h ago    ok\nnotes.daily       shadow  yesterday ok\n" }

    // MARK: transport

    public func send(_ request: HTTPRequest) async throws -> HTTPResponse { handle(request) }

    private func handle(_ request: HTTPRequest) -> HTTPResponse {
        lock.lock()
        defer { lock.unlock() }
        let prefix = "/api/v1/"
        guard request.url.path.hasPrefix(prefix) else { return Self.error(404, "There is nothing at that address.") }
        let parts = request.url.path.dropFirst(prefix.count).split(separator: "/").map(String.init)
        let json = (request.body.flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]) ?? [:]
        switch (request.method, parts) {
        case ("GET", ["hello"]):
            return Self.ok(["schema": "midstory.api.hello/1", "kernel": "demo", "api": 1, "device_id": "demo0001", "name": "Demo phone", "local": false])
        case ("GET", ["summary"]): return Self.ok(summary())
        case ("GET", ["asks"]): return Self.ok(["schema": "midstory.api.asks/1", "asks": asks.map(Self.render)])
        case ("POST", let p) where p.count == 3 && p[0] == "asks" && p[2] == "answer": return answer(p[1], json)
        case ("POST", let p) where p.count == 3 && p[0] == "asks" && p[2] == "dismiss": return dismiss(p[1])
        case ("GET", ["changes"]): return Self.ok(["schema": "midstory.api.changes/1", "changes": changes])
        case ("POST", let p) where p.count == 3 && p[0] == "changes" && p[2] == "undo": return undo(p[1])
        case ("GET", ["targets"]): return Self.ok(targets())
        case ("POST", ["note"]): return note(json)
        case ("PUT", let p) where p.count == 2 && p[0] == "voice-notes": return putNote(p[1], request)
        case ("GET", let p) where p.count == 2 && p[0] == "voice-notes": return noteStatus(p[1])
        case ("POST", let p) where p.count == 3 && p[0] == "voice-notes": return noteAction(p[1], p[2], json)
        default: return Self.error(404, "There is nothing at that address.")
        }
    }

    // MARK: routes

    private func summary() -> [String: Any] {
        let blocking = asks.filter { $0.blocks }.count
        return ["schema": "midstory.api.summary/1", "waiting": asks.count, "blocking": blocking, "status": summaryStatus,
                "all_well": asks.isEmpty, "newest_change": (changes.first?["at"] as Any?) ?? NSNull()]
    }

    private func answer(_ id: String, _ json: [String: Any]) -> HTTPResponse {
        guard let i = asks.firstIndex(where: { $0.id == id }) else { return Self.error(409, "That question was already answered.") }
        guard json["nonce"] as? String == Self.nonce(id) else { return Self.error(409, "That question has changed; look again before answering.") }
        let option = json["option"] as? String
        if option == "yes", let plan = asks[i].plan, plan["ok"] as? Bool == false {
            return Self.error(409, "The change can't be shown, so it can't be approved from here.")
        }
        if option == "yes", asks[i].plan != nil {
            counter += 1
            changes.insert(Self.change(run: "20261202T14000\(counter)Z-demo\(counter)", kind: "apply", summary: "Applied: \(asks[i].title)",
                                       module: "notes", files: 1, person: false, canUndo: true, via: nil), at: 0)
        }
        asks.remove(at: i)
        return Self.ok(["schema": "midstory.api.answered/1", "id": id])
    }

    private func dismiss(_ id: String) -> HTTPResponse {
        guard let i = asks.firstIndex(where: { $0.id == id && $0.kind == "card" }) else { return Self.error(409, "Only a card can be dismissed.") }
        asks.remove(at: i)
        return Self.ok(["schema": "midstory.api.dismissed/1", "id": id])
    }

    private func undo(_ run: String) -> HTTPResponse {
        guard let i = changes.firstIndex(where: { $0["run_id"] as? String == run && $0["can_undo"] as? Bool == true }) else {
            return Self.error(409, "That change can't be undone.")
        }
        changes[i]["can_undo"] = false
        return Self.ok(["schema": "midstory.api.undone/1", "run_id": run])
    }

    private func targets() -> [String: Any] {
        ["schema": "midstory.api.targets/1",
         "asks": asks.map { ["id": $0.id, "kind": $0.kind, "title": $0.title] },
         "lines": [
            ["item": "Commitments/Open.md@603515eb", "path": "Commitments/Open.md", "can_reword": true,
             "text": "- [ ] [[Pat Example]]: send the Q3 numbers (due 2026-12-04)"],
            ["item": "Commitments/Open.md@3e647b3e", "path": "Commitments/Open.md", "can_reword": true,
             "text": "- [ ] [[Sam Sample]]: review the badge design (due 2026-12-05)"],
            ["item": "Daily/2026-12-02.md@1c908498", "path": "Daily/2026-12-02.md", "can_reword": false,
             "text": "- Send the agenda to Sam Sample"],
         ]]
    }

    private func note(_ json: [String: Any]) -> HTTPResponse {
        guard let item = json["item"] as? String, let intent = json["intent"] as? String, let text = json["text"] as? String,
              !text.isEmpty, intent == "detail" || intent == "reword" else { return Self.error(400, "Give an item, an intent and some text.") }
        if text.count > 2000 { return Self.error(400, "That note is too long to add as one line.") }
        if intent == "reword" {
            return Self.ok(["schema": "midstory.api.note/1", "intent": "reword", "kept": true, "run_id": NSNull()])
        }
        counter += 1
        let run = "20261202T15000\(counter)Z-note\(counter)"
        changes.insert(Self.change(run: run, kind: "apply", summary: "Added a detail under \(item.split(separator: "@").first ?? "a line")",
                                   module: "you", files: 1, person: true, canUndo: true, via: "app-iphone"), at: 0)
        return Self.ok(["schema": "midstory.api.note/1", "intent": "detail", "kept": false, "run_id": run])
    }

    private func putNote(_ id: String, _ request: HTTPRequest) -> HTTPResponse {
        guard VoiceNoteID.isValid(id), let header = request.header(voiceNoteMetadataHeader),
              let meta = try? VoiceNoteMetadata.decode(headerValue: header), meta.id == id else {
            return Self.error(400, "The note needs its details in the X-Midstory-Note header.")
        }
        let existed = notes[id] != nil
        if !existed {
            var record: [String: Any] = ["schema": "midstory.voice-note/1", "id": id, "state": "received", "intent": meta.intent.rawValue]
            record["target"] = [meta.target.kind == .line ? "item" : "id": meta.target.reference, "kind": meta.target.kind.rawValue]
            record["_kind"] = meta.target.kind.rawValue
            record["_sha"] = meta.body.sha256
            notes[id] = record
        }
        return Self.ok(Self.publicNote(notes[id]!), status: existed ? 200 : 201)
    }

    private func noteStatus(_ id: String) -> HTTPResponse {
        guard var n = notes[id] else { return Self.error(404, "There is no voice note with that id.") }
        // The demo "transcribes" the first time it is asked.
        if n["state"] as? String == "received" {
            n["transcript"] = "Pat says the numbers come Monday because finance is behind."
            switch (n["_kind"] as? String, n["intent"] as? String) {
            case ("question", _): n["state"] = "draft_reply"
            case (_, "reword"): n["state"] = "kept"
            default: n["state"] = "added"; n["change"] = "20261202T160000Z-voice"
            }
            notes[id] = n
        }
        return Self.ok(Self.publicNote(n))
    }

    private func noteAction(_ id: String, _ action: String, _ json: [String: Any]) -> HTTPResponse {
        guard var n = notes[id] else { return Self.error(404, "There is no voice note with that id.") }
        switch action {
        case "discard":
            n["state"] = "discarded"; notes[id] = n
            return Self.ok(["schema": "midstory.api.result/1", "ok": true, "message": "Dropped.", "state": "discarded", "change": NSNull()])
        case "to-today":
            n["state"] = "added"; notes[id] = n
            return Self.ok(["schema": "midstory.api.result/1", "ok": true, "message": "Added to today's note.", "state": "added", "change": "20261202T160500Z-today"])
        case "send":
            guard n["state"] as? String == "draft_reply", let target = (n["target"] as? [String: Any])?["id"] as? String,
                  let i = asks.firstIndex(where: { $0.id == target }) else { return Self.error(409, "There is no draft to send.") }
            guard json["nonce"] as? String == Self.nonce(target) else { return Self.error(409, "That question has changed; look again before answering.") }
            asks.remove(at: i)
            n["state"] = "answered"; notes[id] = n
            return Self.ok(["schema": "midstory.api.result/1", "ok": true, "message": "Answered.", "state": "answered", "change": NSNull()])
        default:
            return Self.error(404, "There is nothing at that address.")
        }
    }

    // MARK: JSON

    static func nonce(_ id: String) -> String { "demo-nonce-" + id.prefix(8) }

    private static func render(_ a: DemoAsk) -> [String: Any] {
        ["id": a.id, "nonce": nonce(a.id), "kind": a.kind, "title": a.title, "body": a.body, "options": a.options, "blocks": a.blocks,
         "applies": a.plan == nil ? [String]() : ["yes"],
         "created": "2026-12-02T12:00:00+00:00", "expires": "2026-12-09T12:00:00+00:00", "plan": (a.plan as Any?) ?? NSNull()]
    }

    private static func change(run: String, kind: String, summary: String, module: String, files: Int, person: Bool,
                               canUndo: Bool, via: String?) -> [String: Any] {
        ["run_id": run, "kind": kind, "summary": summary, "module": module, "at": "2026-12-02T13:00:00+00:00", "files": files,
         "person": person, "can_undo": canUndo, "via": (via as Any?) ?? NSNull()]
    }

    /// What the real Lookout shows: no digest, but a `receipt` the phone can check against its own token and digest.
    private static func publicNote(_ n: [String: Any]) -> [String: Any] {
        var out = n.filter { !$0.key.hasPrefix("_") }
        if let id = n["id"] as? String, let sha = n["_sha"] as? String { out["receipt"] = Receipt.expected(token: token, id: id, sha256: sha) }
        return out
    }

    private static func ok(_ object: [String: Any], status: Int = 200) -> HTTPResponse {
        let data = (try? JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])) ?? Data("{}".utf8)
        return HTTPResponse(status: status, headers: ["Content-Type": "application/json"], body: data)
    }

    private static func error(_ status: Int, _ sentence: String) -> HTTPResponse { ok(["error": sentence], status: status) }
}

/// The three web screens in demo mode: local pages in the organizer look, made from invented data, so Today, Changes and Status can be shown
/// without a Mac. Every piece of text is escaped. They hold no script and no link.
public enum DemoPages {
    public enum Screen: String, CaseIterable, Sendable { case today, changes, status }

    public static func escape(_ text: String) -> String {
        text.replacingOccurrences(of: "&", with: "&amp;").replacingOccurrences(of: "<", with: "&lt;")
            .replacingOccurrences(of: ">", with: "&gt;").replacingOccurrences(of: "\"", with: "&quot;")
            .replacingOccurrences(of: "'", with: "&#39;")
    }

    private static func css(_ hex: OrganizerHex) -> String { String(format: "#%06X", hex.value) }

    private static func css(_ colour: OrganizerColour) -> String {
        let r = Int((colour.hex.red * 255).rounded()), g = Int((colour.hex.green * 255).rounded()), b = Int((colour.hex.blue * 255).rounded())
        return "rgba(\(r),\(g),\(b),\(colour.alpha))"
    }

    /// The organizer's colour roles as CSS variables (`docs/design/look.md`), from the same numbers the apps' own screens use.
    static func variables(dark: Bool) -> String {
        let c = OrganizerTheme.system.colors(dark: dark)
        return "--ink:\(css(c.ink));--ink-2:\(css(c.ink2));--screen:\(css(c.screen));--grid:\(css(c.grid));--tint:\(css(c.tint))"
    }

    /// The organizer look in the page's own inline style (the demo's pages are local, with their own policy): the screen colour with
    /// its faint grid, a title tab, outlined cards and ink text, "Match the system" (Classic, Night in dark mode). Atkinson
    /// Hyperlegible is used by name if the app registered it (it lists the font in `UIAppFonts`), else the system font.
    private static let style = """
        :root{\(variables(dark: false))}
        @media (prefers-color-scheme: dark){:root{\(variables(dark: true))}}
        html{background:var(--screen)}
        body{margin:0;min-height:100vh;box-sizing:border-box;padding:16px;background-color:var(--screen);
        background-image:linear-gradient(var(--grid) 1px,transparent 1px),linear-gradient(90deg,var(--grid) 1px,transparent 1px);
        background-size:3px 3px;color:var(--ink);font:17px/1.4 "Atkinson Hyperlegible",-apple-system,system-ui,sans-serif}
        main{max-width:560px;margin:0 auto}
        h1{display:inline-block;margin:0 0 12px;padding:4px 14px 2px;background:var(--ink);color:var(--screen);
        font:400 20px/1.3 "Atkinson Hyperlegible",-apple-system,system-ui,sans-serif;border-radius:0 10px 10px 0}
        .demo{color:var(--ink-2);font-size:14px;margin:0 0 14px;padding-bottom:8px;border-bottom:2px solid var(--ink)}
        .card{background:var(--tint);border:2px solid var(--ink);border-radius:12px;padding:12px 14px;margin:0 0 10px}
        ul{list-style:none;margin:0;padding:0}
        pre{background:var(--tint);border:2px solid var(--ink);border-radius:12px;padding:12px;margin:0;overflow-x:auto;
        font:14px/1.4 ui-monospace,Menlo,monospace}
        p{margin:0 0 10px}
        """

    private static func page(_ title: String, _ body: String) -> String {
        """
        <!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
        <meta name="color-scheme" content="light dark">
        <title>\(escape(title))</title><style>
        \(style)
        </style></head><body><main><h1>\(escape(title))</h1><div class="demo">Demo: invented notes, no Mac.</div>\(body)</main></body></html>
        """
    }

    public static func html(_ screen: Screen, changes: [Change], status: String) -> String {
        switch screen {
        case .today:
            return page("Today", """
            <p>Wednesday, 2 December</p><ul>
            <li class="card">Call with Pat Example about the Q3 numbers</li><li class="card">Send the agenda to Sam Sample</li>
            <li class="card">Review the badge design</li></ul><p>Two questions are waiting for you in Midstory.</p>
            """)
        case .changes:
            let rows = changes.map { "<li class=\"card\">\(escape($0.summary))\($0.canUndo ? "" : " (undone)")</li>" }.joined()
            return page("Changes", rows.isEmpty ? "<p>No changes yet.</p>" : "<ul>\(rows)</ul>")
        case .status:
            return page("Status", "<pre>\(escape(status))</pre>")
        }
    }
}
