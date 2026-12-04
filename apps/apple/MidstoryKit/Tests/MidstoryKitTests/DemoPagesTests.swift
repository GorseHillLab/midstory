import XCTest
@testable import MidstoryKit

/// The demo's pages: what each screen shows, the addresses its buttons use, and what a tap does to the `DemoLookout`.
final class DemoPagesTests: XCTestCase {
    func client() throws -> (APIClient, DemoLookout) {
        let demo = DemoLookout()
        return (try APIClient(base: DemoLookout.baseURL, token: DemoLookout.token, transport: demo, requireProof: false), demo)
    }

    func snapshot(_ asks: [Ask] = [], changes: [Change] = [], ticks: Set<Int> = []) -> DemoSnapshot {
        DemoSnapshot(asks: asks, changes: changes, ticks: ticks, status: "x")
    }

    func testFontsComeInlineAndTheNetworkStaysShut() {
        let none = DemoPages.html(.more, snapshot())
        XCTAssertFalse(none.contains("font-src") || none.contains("@font-face"), "no fonts given, none allowed")
        let fonts = DemoFonts(regular: Data([1, 2, 3]), bold: Data([4, 5, 6]))
        let page = DemoPages.html(.more, snapshot(), fonts: fonts)
        XCTAssertTrue(page.contains("font-src data:") && page.contains("default-src 'none'"))
        XCTAssertTrue(page.contains("src:url(data:font/ttf;base64,AQID)") && page.contains("font-weight:700"))
        XCTAssertFalse(page.contains("http:") || page.contains("https:") || page.contains("file:"), "nothing outside the page")
    }

    func testNoTokenGoesAnywhereAndThePagesAreEscaped() {
        let evil = Change.sample(summary: "<script>alert(1)</script> & \"quote\"")
        let page = DemoPages.html(.changes, snapshot(changes: [evil]))
        XCTAssertFalse(page.contains("<script>"))
        XCTAssertTrue(page.contains("&lt;script&gt;"))
        XCTAssertTrue(page.contains("default-src 'none'"), "the demo pages allow no script, image or link")
        let demo = DemoLookout()
        for screen in DemoPages.Screen.allCases {
            let html = DemoPages.html(screen, demo.snapshot())
            XCTAssertTrue(html.contains("Demo: invented notes, no Mac."))
            XCTAssertFalse(html.contains("<script"), "no script")
            XCTAssertFalse(html.contains("src="), "nothing is loaded")
            XCTAssertFalse(html.contains("onclick"), "no handler")
            for part in html.components(separatedBy: "href=\"").dropFirst() {
                let target = String(part.prefix { $0 != "\"" })
                XCTAssertTrue(target.hasPrefix("midstory-demo://"), "every link is a demo address: \(target)")
                XCTAssertNotNil(DemoAction.parse(URL(string: target.replacingOccurrences(of: "&amp;", with: "&"))), "and one the app accepts: \(target)")
            }
        }
    }

    func testThePagesWearTheOrganizerLookAndFollowLightAndDark() {
        let page = DemoPages.html(.today, snapshot())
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
        let page = DemoPages.html(.changes, snapshot(changes: [Change.sample(summary: "<b>x</b>")]))
        XCTAssertTrue(page.contains("<li class=\"card\">&lt;b&gt;x&lt;/b&gt;"))
    }

    // MARK: the pages, screen by screen

    func testEveryPageHasTheFourButtonsAndTheCurrentOneIsLit() {
        let demo = DemoLookout()
        for (screen, lit) in [(DemoPages.Screen.waiting, "waiting"), (.today, "today"), (.changes, "changes"), (.more, "more"), (.status, "more")] {
            let html = DemoPages.html(screen, demo.snapshot())
            for name in ["waiting", "today", "changes", "more"] { XCTAssertTrue(html.contains("href=\"midstory-demo://page/\(name)\"")) }
            XCTAssertEqual(html.components(separatedBy: "aria-current=\"page\"").count - 1, 1, "one lit button")
            let label = lit == "waiting" ? "Waiting, 4" : lit.capitalized
            XCTAssertTrue(html.contains("href=\"midstory-demo://page/\(lit)\" aria-label=\"\(label)\" aria-current"), lit)
        }
        XCTAssertTrue(DemoPages.html(.today, demo.snapshot()).contains("<span class=\"cnt\">4</span>"), "Waiting's count")
    }

    func testWaitingShowsOneCardWithItsCountAndTheSuggestedOptionFilled() {
        let demo = DemoLookout()
        let html = DemoPages.html(.waiting, demo.snapshot(), n: 1)
        XCTAssertTrue(html.contains("1 of 4"))
        XCTAssertTrue(html.contains("Move the Example Corp notes into Archive/?"))
        XCTAssertFalse(html.contains("Add Pat Example&#39;s reply"), "one card at a time")
        XCTAssertTrue(html.contains("class=\"btn on\" href=\"midstory-demo://answer/\(DemoLookout.questionId)/yes\">Do it"), "suggested is filled")
        XCTAssertTrue(html.contains("class=\"btn\" href=\"midstory-demo://answer/\(DemoLookout.questionId)/no\">Not now"))
        XCTAssertTrue(html.contains("rel=\"prev\" href=\"midstory-demo://page/waiting/4\""), "Prev wraps round")
        XCTAssertTrue(html.contains("rel=\"next\" href=\"midstory-demo://page/waiting/2\""))
        XCTAssertTrue(html.contains("<svg class=\"owl awake\""), "the owl is awake while anything waits")
        let second = DemoPages.html(.waiting, demo.snapshot(), n: 2)
        XCTAssertTrue(second.contains("2 of 4") && second.contains("<span class=\"add\"><b>+</b>- Call with Pat Example"), "an apply question shows its change")
        XCTAssertTrue(DemoPages.html(.waiting, demo.snapshot(), n: 99).contains("4 of 4"), "n is clamped")
    }

    func testAQuestionWhoseChangeCantBeShownHasNoApproveButtonAndACardHasGotIt() {
        let demo = DemoLookout()
        let third = DemoPages.html(.waiting, demo.snapshot(), n: 3)
        XCTAssertTrue(third.contains("aria-disabled=\"true\">Do it"))
        XCTAssertFalse(third.contains("answer/\(DemoLookout.unshownId)/yes"))
        XCTAssertTrue(third.contains("answer/\(DemoLookout.unshownId)/no"))
        let card = DemoPages.html(.waiting, demo.snapshot(), n: 4)
        XCTAssertTrue(card.contains("href=\"midstory-demo://dismiss/\(DemoLookout.cardId)\">Got it"))
    }

    func testWithNothingWaitingTheOwlSleeps() {
        let html = DemoPages.html(.waiting, snapshot())
        XCTAssertTrue(html.contains("All clear. The lookout is napping."))
        XCTAssertTrue(html.contains("<svg class=\"owl asleep xl\""))
        XCTAssertFalse(html.contains("<svg class=\"owl awake"))
        XCTAssertFalse(html.contains("<span class=\"cnt\">"), "no count")
    }

    func testTodayStrikesDoneLinesThrough() {
        let html = DemoPages.html(.today, DemoLookout().snapshot())
        XCTAssertTrue(html.contains("Call with Pat Example about the Q3 numbers"))
        XCTAssertTrue(html.contains("class=\"item on\" href=\"midstory-demo://tick/2\" role=\"checkbox\" aria-checked=\"true\""), "one line starts done")
        XCTAssertTrue(html.contains("class=\"item\" href=\"midstory-demo://tick/0\" role=\"checkbox\" aria-checked=\"false\""))
        XCTAssertTrue(html.contains(".item.on .t{text-decoration:line-through"), "a done line is struck through")
    }

    func testMoreListsRecordSettingsAndStatus() throws {
        let html = DemoPages.html(.more, DemoLookout().snapshot())
        let record = try XCTUnwrap(html.range(of: "midstory-demo://app/record"))
        let status = try XCTUnwrap(html.range(of: "midstory-demo://page/status\""))
        XCTAssertLessThan(record.lowerBound, status.lowerBound)
        XCTAssertTrue(html.contains("midstory-demo://app/settings"))
    }

    // MARK: actions

    func testTheActionAddressesParseOnlyInTheExpectedShapes() {
        let id = DemoLookout.questionId
        func parse(_ s: String) -> DemoAction? { DemoAction.parse(URL(string: s)) }
        XCTAssertEqual(parse("midstory-demo://answer/\(id)/yes"), .answer(id: id, option: "yes"))
        XCTAssertEqual(parse("midstory-demo://dismiss/\(id)"), .dismiss(id: id))
        XCTAssertEqual(parse("midstory-demo://undo/20261202T130000Z-0a1b2c3d"), .undo(run: "20261202T130000Z-0a1b2c3d"))
        XCTAssertEqual(parse("midstory-demo://tick/3"), .tick(3))
        XCTAssertEqual(parse("midstory-demo://page/changes"), .show(.changes, n: 1))
        XCTAssertEqual(parse("midstory-demo://page/waiting/3"), .show(.waiting, n: 3))
        XCTAssertEqual(parse("midstory-demo://app/record"), .app(.record))
        XCTAssertEqual(parse("midstory-demo://app/settings"), .app(.settings))
        let bad = ["https://example.com/", "http://midstory-demo/page/today", "midstory://page/today", "MIDSTORY-DEMO://page/today", "javascript:alert(1)",
                   "file:///etc/passwd", "about:blank", "midstory-demo://", "midstory-demo://page", "midstory-demo://page/", "midstory-demo://page/nowhere",
                   "midstory-demo://page/today/", "midstory-demo://page/today/1", "midstory-demo://page/waiting/0", "midstory-demo://page/waiting/x",
                   "midstory-demo://page/waiting/1000", "midstory-demo://page/today?x=1", "midstory-demo://page/today#top", "midstory-demo://page:80/today",
                   "midstory-demo://me@page/today", "midstory-demo://answer/short/yes", "midstory-demo://answer/\(id)", "midstory-demo://answer/\(id)/yes/extra",
                   "midstory-demo://answer/\(id)/Yes", "midstory-demo://answer/\(id)/", "midstory-demo://answer/\(id)/y%20s", "midstory-demo://dismiss/",
                   "midstory-demo://undo/", "midstory-demo://undo/a/b", "midstory-demo://undo/a%2Fb", "midstory-demo://tick/4", "midstory-demo://tick/-1",
                   "midstory-demo://tick/1.5", "midstory-demo://tick/01x", "midstory-demo://app/photos", "midstory-demo://other/x", "midstory-demo://page//today"]
        for address in bad { XCTAssertNil(parse(address), address) }
        XCTAssertNil(DemoAction.parse(nil))
    }

    func testEveryActionRoundTripsThroughItsAddress() {
        let id = DemoLookout.questionId
        let all: [DemoAction] = [.show(.waiting, n: 1), .show(.waiting, n: 3), .show(.today, n: 1), .show(.status, n: 1), .answer(id: id, option: "no"),
                                 .dismiss(id: id), .undo(run: "abc-1"), .tick(0), .app(.record), .app(.settings)]
        for action in all { XCTAssertEqual(DemoAction.parse(action.url), action, action.url.absoluteString) }
    }

    func testAnsweringMovesAQuestionToChangesAndUndoBringsItBack() throws {
        let demo = DemoLookout()
        let id = DemoLookout.applyId
        let at = try XCTUnwrap(demo.snapshot().asks.firstIndex { $0.id == id })
        let answered = demo.perform(.answer(id: id, option: "yes"))
        XCTAssertEqual(answered.screen, .waiting)
        XCTAssertEqual(answered.flash?.ok, true)
        XCTAssertEqual(answered.flash?.text, "Done. Your answer was recorded. You can undo the change on Changes.")
        var s = demo.snapshot()
        XCTAssertEqual(s.asks.count, 3)
        XCTAssertFalse(s.asks.contains { $0.id == id })
        let change = try XCTUnwrap(s.changes.first)
        XCTAssertTrue(change.summary.contains("Add Pat Example's reply"), "the applied change is on Changes")
        XCTAssertTrue(change.canUndo)
        XCTAssertTrue(DemoPages.html(.changes, s).contains("midstory-demo://undo/\(change.runId)\">Undo"))

        let undone = demo.perform(.undo(run: change.runId))
        XCTAssertEqual(undone.screen, .changes)
        XCTAssertEqual(undone.flash?.ok, true)
        s = demo.snapshot()
        XCTAssertEqual(s.asks.firstIndex { $0.id == id }, at, "the question is back, where it was")
        XCTAssertEqual(s.asks.count, 4)
        XCTAssertFalse(s.changes[0].canUndo)
        XCTAssertTrue(DemoPages.html(.changes, s).contains("(undone)"))
        XCTAssertEqual(demo.perform(.undo(run: change.runId)).flash?.ok, false, "undo can't be repeated")
        XCTAssertEqual(demo.snapshot().asks.count, 4, "and doesn't add the question twice")
    }

    func testAnAnswerThatAppliesNothingIsRecordedWithoutAChange() {
        // As in the real Lookout: only a yes that applies a change goes on Changes. "Not now", or a yes to a plain question, is
        // recorded and the question leaves Waiting, and Changes stays as it was.
        let demo = DemoLookout()
        let before = demo.snapshot().changes.count
        for (id, option) in [(DemoLookout.questionId, "yes"), (DemoLookout.applyId, "no")] {
            let r = demo.perform(.answer(id: id, option: option))
            XCTAssertEqual(r.flash?.text, "Done. Your answer was recorded.")
            XCTAssertFalse(demo.snapshot().asks.contains { $0.id == id })
        }
        XCTAssertEqual(demo.snapshot().changes.count, before)
    }

    func testAnApplyAnswerAndTheNativeScreensAgree() async throws {
        let (c, demo) = try client()
        _ = demo.perform(.answer(id: DemoLookout.applyId, option: "yes"))
        let asks = try await c.asks().asks
        XCTAssertEqual(asks.count, 3)
        let changes = try await c.changes().changes
        XCTAssertEqual(changes.first?.summary, "Applied: Add Pat Example's reply to today's note?")
        _ = try await c.undo(runId: try XCTUnwrap(changes.first).runId)
        let back = try await c.asks().asks
        XCTAssertEqual(back.map(\.id), demo.snapshot().asks.map(\.id))
        XCTAssertEqual(back.count, 4)
    }

    func testABadAnswerIsRefusedWithASentence() {
        let demo = DemoLookout()
        XCTAssertEqual(demo.perform(.answer(id: DemoLookout.questionId, option: "maybe")).flash?.ok, false)
        XCTAssertEqual(demo.perform(.answer(id: DemoLookout.unshownId, option: "yes")).flash?.ok, false, "yes is refused when the change can't be shown")
        XCTAssertEqual(demo.perform(.answer(id: DemoLookout.cardId, option: "yes")).flash?.ok, false, "a card has no answers")
        XCTAssertEqual(demo.perform(.dismiss(id: DemoLookout.questionId)).flash?.ok, false, "only a card is dismissed")
        XCTAssertEqual(demo.snapshot().asks.count, 4, "nothing moved")
        XCTAssertEqual(demo.perform(.dismiss(id: DemoLookout.cardId)).flash?.ok, true)
        XCTAssertEqual(demo.snapshot().asks.count, 3)
    }

    func testATickToggles() {
        let demo = DemoLookout()
        XCTAssertEqual(demo.snapshot().ticks, [2])
        XCTAssertEqual(demo.perform(.tick(0)).screen, .today)
        XCTAssertEqual(demo.snapshot().ticks, [0, 2])
        _ = demo.perform(.tick(2))
        XCTAssertEqual(demo.snapshot().ticks, [0])
        _ = demo.perform(.tick(0))
        XCTAssertEqual(demo.snapshot().ticks, [])
        _ = demo.perform(.tick(9))
        XCTAssertEqual(demo.snapshot().ticks, [], "a line that isn't there can't be ticked")
    }

    func testAnsweringEverythingLeavesTheNappingOwl() {
        let demo = DemoLookout()
        _ = demo.perform(.answer(id: DemoLookout.questionId, option: "no"))
        _ = demo.perform(.answer(id: DemoLookout.applyId, option: "no"))
        _ = demo.perform(.answer(id: DemoLookout.unshownId, option: "no"))
        let last = demo.perform(.dismiss(id: DemoLookout.cardId))
        let html = DemoPages.html(last.screen, demo.snapshot(), n: last.n, flash: last.flash)
        XCTAssertTrue(html.contains("All clear. The lookout is napping.") && html.contains("owl happy") && html.contains("Dismissed."))
    }
}

extension Change {
    static func sample(summary: String) -> Change {
        let object: [String: Any] = ["run_id": "r", "kind": "apply", "summary": summary, "module": "you",
                                     "at": "2026-12-02T13:00:00+00:00", "files": 1, "person": true, "can_undo": true, "via": NSNull()]
        return try! JSONDecoder().decode(Change.self, from: JSONSerialization.data(withJSONObject: object))
    }
}
