import XCTest
@testable import MidstoryKit

final class DemoLookoutTests: XCTestCase {
    func client() throws -> (APIClient, DemoLookout) {
        let demo = DemoLookout()
        return (try APIClient(base: DemoLookout.baseURL, token: DemoLookout.token, transport: demo, requireProof: false), demo)
    }

    func testEveryRouteTheAppUsesDecodes() async throws {
        let (c, _) = try client()
        let hello = try await c.hello()
        XCTAssertEqual(hello.isLocal, false)
        let s = try await c.summary()
        XCTAssertEqual(s.waiting, 4)
        XCTAssertEqual(s.blocking, 1)
        let asks = try await c.asks().asks
        XCTAssertEqual(asks.map(\.kind), ["question", "question", "question", "card"])
        XCTAssertEqual(asks.compactMap { $0.plan }.count, 2)
        _ = try await c.changes()
        let t = try await c.targets()
        XCTAssertEqual(t.lines.count, 3)
        XCTAssertEqual(t.lines.filter(\.canReword).count, 2)
        for id in asks.map(\.id) { XCTAssertTrue(VoiceNoteID.isValid(id), "a demo ask id looks like a real one") }
    }

    func testAnAnswerNeedsTheNonceAndRemovesTheAsk() async throws {
        let (c, _) = try client()
        let ask = try await c.asks().asks[0]
        do {
            _ = try await c.answer(askId: ask.id, option: "yes", text: nil, nonce: "stale")
            XCTFail("a wrong nonce must be refused")
        } catch let APIError.server(status, _) { XCTAssertEqual(status, 409) }
        _ = try await c.answer(askId: ask.id, option: "no", text: nil, nonce: ask.nonce)
        let left = try await c.asks().asks
        XCTAssertFalse(left.contains { $0.id == ask.id })
        do {
            _ = try await c.answer(askId: ask.id, option: "no", text: nil, nonce: ask.nonce)
            XCTFail("an answer can't be replayed")
        } catch APIError.server { }
    }

    func testAnAnswerRequestCarriesTheNonceTheOptionAndNoCookie() async throws {
        let t = StubTransport { _ in reply("{\"schema\":\"midstory.api.answered/1\",\"id\":\"x\"}") }
        let c = try APIClient(base: DemoLookout.baseURL, token: "tok-example-0001", transport: t, requireProof: false)
        _ = try await c.answer(askId: DemoLookout.questionId, option: "yes", text: "Go ahead.", nonce: "n-123")
        let r = try XCTUnwrap(t.requests.last)
        XCTAssertEqual(r.method, "POST")
        XCTAssertEqual(r.url.path, "/api/v1/asks/\(DemoLookout.questionId)/answer")
        XCTAssertEqual(r.header("Content-Type"), "application/json")
        let body = try JSONSerialization.jsonObject(with: XCTUnwrap(r.body)) as? [String: String]
        XCTAssertEqual(body, ["nonce": "n-123", "option": "yes", "text": "Go ahead."])
        XCTAssertNil(r.header("Cookie"))
        XCTAssertNil(r.header("Origin"))
    }

    func testAnApplyAskChangesTheNotesAndCanBeUndone() async throws {
        let (c, _) = try client()
        let before = try await c.changes().changes.count
        let ask = try await c.asks().asks.first { $0.id == DemoLookout.applyId }!
        XCTAssertEqual(ask.plan?.ok, true)
        XCTAssertFalse(ask.plan!.diffs.isEmpty)
        _ = try await c.answer(askId: ask.id, option: "yes", text: nil, nonce: ask.nonce)
        let after = try await c.changes().changes
        XCTAssertEqual(after.count, before + 1)
        let new = after[0]
        XCTAssertTrue(new.canUndo)
        _ = try await c.undo(runId: new.runId)
        let rFalse = try await c.changes().changes[0].canUndo
        XCTAssertFalse(rFalse)
    }

    func testAnAskWhoseChangeCantBeShownRefusesYes() async throws {
        let (c, _) = try client()
        let ask = try await c.asks().asks.first { $0.id == DemoLookout.unshownId }!
        XCTAssertEqual(ask.plan?.ok, false)
        do {
            _ = try await c.answer(askId: ask.id, option: "yes", text: nil, nonce: ask.nonce)
            XCTFail("yes must be refused when the plan can't be shown")
        } catch APIError.server(let status, _) { XCTAssertEqual(status, 409) }
        _ = try await c.answer(askId: ask.id, option: "no", text: nil, nonce: ask.nonce)
    }

    func testACardIsDismissedNotAnswered() async throws {
        let (c, _) = try client()
        _ = try await c.dismiss(askId: DemoLookout.cardId)
        let rFalse = try await c.asks().asks.contains { $0.id == DemoLookout.cardId }
        XCTAssertFalse(rFalse)
        do { _ = try await c.dismiss(askId: DemoLookout.questionId); XCTFail() } catch APIError.server { }
    }

    func testTypedNotes() async throws {
        let (c, _) = try client()
        let detail = try await c.note(item: "Commitments/Open.md@603515eb", intent: "detail", text: "Pat says Monday.")
        XCTAssertNotNil(detail.runId)
        XCTAssertFalse(detail.kept)
        let reword = try await c.note(item: "Commitments/Open.md@603515eb", intent: "reword", text: "Make it due Friday.")
        XCTAssertTrue(reword.kept)
        do { _ = try await c.note(item: "x", intent: "detail", text: ""); XCTFail() } catch APIError.server { }
    }

    func upload(_ c: APIClient, target: VoiceNoteTarget, intent: VoiceNoteIntent = .detail) async throws -> String {
        let id = VoiceNoteID.make()
        let meta = try VoiceNoteMetadata(id: id, made: Date(), target: target, intent: intent,
                                         body: VoiceNoteBody(type: "audio/mp4", bytes: 100, sha256: String(repeating: "d", count: 64), seconds: 3))
        let first = try await c.putVoiceNote(meta, body: Data(count: 100), contentType: "audio/mp4")
        XCTAssertEqual(first, 201)
        let second = try await c.putVoiceNote(meta, body: Data(count: 100), contentType: "audio/mp4")
        XCTAssertEqual(second, 200, "the same id again is a resend")
        return id
    }

    func testAVoiceNoteOnALineIsAddedAndOnAQuestionBecomesADraftThatSendsAnswers() async throws {
        let (c, _) = try client()
        let line = try await upload(c, target: .line(item: "Commitments/Open.md@603515eb"))
        let added = try await c.voiceNoteStatus(id: line)
        XCTAssertEqual(added.state, "added")
        XCTAssertNotNil(added.transcript)

        let reword = try await upload(c, target: .line(item: "Commitments/Open.md@603515eb"), intent: .reword)
        let kept = try await c.voiceNoteStatus(id: reword)
        XCTAssertEqual(kept.state, "kept")

        let ask = try await c.asks().asks[0]
        let q = try await upload(c, target: .question(id: ask.id))
        let draft = try await c.voiceNoteStatus(id: q)
        XCTAssertEqual(draft.state, "draft_reply")
        XCTAssertEqual(draft.target?.reference, ask.id)
        let sent = try await c.sendReply(id: q, nonce: ask.nonce, option: "yes")
        XCTAssertEqual(sent.state, "answered")
        let rFalse = try await c.asks().asks.contains { $0.id == ask.id }
        XCTAssertFalse(rFalse)
    }

    func testADraftIsDiscardedOrSentToToday() async throws {
        let (c, _) = try client()
        let ask = try await c.asks().asks[0]
        let a = try await upload(c, target: .question(id: ask.id))
        _ = try await c.voiceNoteStatus(id: a)
        let discarded = try await c.discardNote(id: a).state
        XCTAssertEqual(discarded, "discarded")
        let b = try await upload(c, target: .card(id: DemoLookout.cardId))
        let added = try await c.voiceNoteStatus(id: b).state
        XCTAssertEqual(added, "added")
    }

    func testNoTokenGoesAnywhereAndThePagesAreEscaped() async throws {
        let (c, _) = try client()
        let evil = Change.sample(summary: "<script>alert(1)</script> & \"quote\"")
        let page = DemoPages.html(.changes, changes: [evil], status: "x")
        XCTAssertFalse(page.contains("<script>"))
        XCTAssertTrue(page.contains("&lt;script&gt;"))
        XCTAssertTrue(page.contains("default-src 'none'"), "the demo pages allow no script, image or link")
        for screen in DemoPages.Screen.allCases {
            let html = DemoPages.html(screen, changes: try await c.changes().changes, status: DemoLookout().summaryStatus)
            XCTAssertTrue(html.contains("Demo: invented notes"))
            XCTAssertFalse(html.contains("href="))
            XCTAssertFalse(html.contains("<script"), "no script")
            XCTAssertFalse(html.contains("src="), "nothing is loaded")
            XCTAssertTrue(html.contains("Demo: invented notes, no Mac."))
        }
    }

    func testThePagesWearTheOrganizerLookAndFollowLightAndDark() {
        let page = DemoPages.html(.today, changes: [], status: "x")
        let light = OrganizerTheme.system.colors(dark: false), dark = OrganizerTheme.system.colors(dark: true)
        XCTAssertTrue(page.contains("--screen:#C7CDBE") && page.contains("--ink:#22281E"), "Classic in light mode")
        XCTAssertTrue(page.contains("prefers-color-scheme: dark"))
        XCTAssertTrue(page.contains("--screen:#151A14") && page.contains("--ink:#C9D8BE"), "Night in dark mode")
        XCTAssertEqual(light, OrganizerPalette.classic)
        XCTAssertEqual(dark, OrganizerPalette.night)
        XCTAssertTrue(page.contains("<h1>Today</h1>"), "the title tab")
        XCTAssertTrue(page.contains("class=\"card\""), "outlined cards")
        XCTAssertTrue(page.contains("linear-gradient(var(--grid)"), "the faint grid")
        XCTAssertTrue(page.contains("Atkinson Hyperlegible"))
        XCTAssertFalse(page.contains("url("), "no outside font or image")
    }

    func testACardsTextIsEscapedInsideItsMarkup() {
        let page = DemoPages.html(.changes, changes: [Change.sample(summary: "<b>x</b>")], status: "")
        XCTAssertTrue(page.contains("<li class=\"card\">&lt;b&gt;x&lt;/b&gt;"))
    }
}

extension Change {
    static func sample(summary: String) -> Change {
        let object: [String: Any] = ["run_id": "r", "kind": "apply", "summary": summary, "module": "you",
                                     "at": "2026-12-02T13:00:00+00:00", "files": 1, "person": true, "can_undo": true, "via": NSNull()]
        return try! JSONDecoder().decode(Change.self, from: JSONSerialization.data(withJSONObject: object))
    }
}
