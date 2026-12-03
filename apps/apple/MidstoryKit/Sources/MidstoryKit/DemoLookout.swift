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
    /// The lines on Today that are ticked (positions in `checklist`); one starts done so a done line can be seen.
    private var ticks: Set<Int> = [2]
    /// The question an answer closed, by the run that recorded it, so Undo on Changes can bring it back where it was.
    private var closed: [String: (ask: DemoAsk, index: Int)] = [:]

    /// The short invented checklist on Today.
    public static let checklist = [
        "Send the agenda to Sam Sample",
        "Review the badge design",
        "Call Pat Example about the Q3 numbers",
        "Book the Example Corp room for Friday",
    ]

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

    // MARK: the web pages' state and actions

    /// What the demo's pages show, read in one go.
    public func snapshot() -> DemoSnapshot {
        lock.lock()
        defer { lock.unlock() }
        let list = (try? JSONSerialization.data(withJSONObject: ["schema": "midstory.api.asks/1", "asks": asks.map(Self.render)])) ?? Data()
        let shown = (try? JSONDecoder().decode(AsksResponse.self, from: list))?.asks ?? []
        let made = (try? JSONSerialization.data(withJSONObject: ["schema": "midstory.api.changes/1", "changes": changes])) ?? Data()
        let all = (try? JSONDecoder().decode(ChangesResponse.self, from: made))?.changes ?? []
        return DemoSnapshot(asks: shown, changes: all, ticks: ticks, status: summaryStatus)
    }

    /// Applies one tap on a demo page to this Lookout, the same way the native screens do, and says which page to show next.
    /// Nothing leaves the phone: this only changes what is held in memory.
    public func perform(_ action: DemoAction) -> DemoResult {
        lock.lock()
        defer { lock.unlock() }
        switch action {
        case .show(let screen, let n):
            return DemoResult(screen: screen, n: n, flash: nil)
        case .app:
            return DemoResult(screen: .more, n: 1, flash: nil) // the app opens its own screen; nothing changes here
        case .answer(let id, let option):
            let at = asks.firstIndex { $0.id == id } ?? 0
            let before = changes.count
            let reply = answer(id, ["option": option, "nonce": Self.nonce(id)])
            let ok = changes.count > before ? "Done. Your answer was recorded. You can undo the change on Changes." : "Done. Your answer was recorded."
            return DemoResult(screen: .waiting, n: at + 1, flash: Self.flash(reply, ok: ok))
        case .dismiss(let id):
            let at = asks.firstIndex { $0.id == id } ?? 0
            return DemoResult(screen: .waiting, n: at + 1, flash: Self.flash(dismiss(id), ok: "Dismissed."))
        case .undo(let run):
            let back = closed[run] != nil
            let reply = undo(run)
            return DemoResult(screen: .changes, n: 1, flash: Self.flash(reply, ok: back ? "Undone. The question is back on Waiting." : "Undone."))
        case .tick(let item):
            if ticks.contains(item) { ticks.remove(item) } else if Self.checklist.indices.contains(item) { ticks.insert(item) }
            return DemoResult(screen: .today, n: 1, flash: nil)
        }
    }

    private static func flash(_ reply: HTTPResponse, ok: String) -> DemoFlash {
        if (200..<300).contains(reply.status) { return DemoFlash(ok: true, text: ok) }
        let text = (try? JSONSerialization.jsonObject(with: reply.body) as? [String: Any])?["error"] as? String
        return DemoFlash(ok: false, text: text ?? "That didn't work.")
    }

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
        let ask = asks[i]
        guard let option = json["option"] as? String, ask.options.contains(where: { $0["id"] as? String == option }) else {
            return Self.error(400, "That is not one of this question's answers.")
        }
        if option == "yes", let plan = ask.plan, plan["ok"] as? Bool == false {
            return Self.error(409, "The change can't be shown, so it can't be approved from here.")
        }
        // As in the real Lookout, only a yes that applies a change makes an entry on Changes; any other answer is just recorded.
        if option == "yes", ask.plan != nil {
            counter += 1
            let run = Self.runId(counter)
            changes.insert(Self.change(run: run, kind: "apply", summary: "Applied: \(ask.title)", module: "notes", files: 1, person: false,
                                       canUndo: true, via: nil), at: 0)
            closed[run] = (ask, i)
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
        if let was = closed.removeValue(forKey: run), !asks.contains(where: { $0.id == was.ask.id }) {
            asks.insert(was.ask, at: min(was.index, asks.count))
        }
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
        let run = "20261202T15\(String(format: "%02d", counter % 60))00Z-note\(counter)"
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

    static func runId(_ n: Int) -> String { String(format: "20261202T14%02d00Z-demo%02d", n % 60, n) }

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
