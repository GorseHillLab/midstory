import Foundation

/// What the demo's pages show, read from the `DemoLookout` in one go.
public struct DemoSnapshot: Sendable {
    public var asks: [Ask]
    public var changes: [Change]
    /// Which lines of `DemoLookout.checklist` are ticked.
    public var ticks: Set<Int>
    public var status: String

    public init(asks: [Ask], changes: [Change], ticks: Set<Int>, status: String) {
        self.asks = asks; self.changes = changes; self.ticks = ticks; self.status = status
    }
}

/// A sentence shown at the top of a page after a tap: what was recorded, or why it wasn't.
public struct DemoFlash: Equatable, Sendable {
    public let ok: Bool
    public let text: String

    public init(ok: Bool, text: String) { self.ok = ok; self.text = text }
}

/// Which page to show after a tap. `n` is the 1-based card on Waiting.
public struct DemoResult: Equatable, Sendable {
    public let screen: DemoPages.Screen
    public let n: Int
    public let flash: DemoFlash?

    public init(screen: DemoPages.Screen, n: Int, flash: DemoFlash?) {
        self.screen = screen; self.n = n; self.flash = flash
    }
}

/// A tap on a demo page. The pages hold no script: every button is a link to a `midstory-demo://` address, which the web view's
/// navigation delegate cancels and turns into one of these. `parse` accepts only the exact shapes below and nothing else
/// (no query, no fragment, no port, no user, no extra part), so a link from anywhere else can do nothing.
///
///     midstory-demo://page/<waiting|today|changes|more|status>     midstory-demo://page/waiting/<n>
///     midstory-demo://answer/<ask id>/<option>                     midstory-demo://dismiss/<ask id>
///     midstory-demo://undo/<run id>                                midstory-demo://tick/<n>
///     midstory-demo://app/<record|settings>
public enum DemoAction: Equatable, Sendable {
    case show(DemoPages.Screen, n: Int)
    case answer(id: String, option: String)
    case dismiss(id: String)
    case undo(run: String)
    case tick(Int)
    case app(ConsoleNavigation.Native)

    public static let scheme = "midstory-demo"

    public var url: URL {
        switch self {
        case .show(let screen, let n): return Self.make("page/\(screen.rawValue)" + (screen == .waiting && n > 1 ? "/\(n)" : ""))
        case .answer(let id, let option): return Self.make("answer/\(id)/\(option)")
        case .dismiss(let id): return Self.make("dismiss/\(id)")
        case .undo(let run): return Self.make("undo/\(run)")
        case .tick(let n): return Self.make("tick/\(n)")
        case .app(let piece): return Self.make("app/\(piece == .record ? "record" : "settings")")
        }
    }

    private static func make(_ rest: String) -> URL { URL(string: "\(scheme)://\(rest)") ?? URL(string: "\(scheme)://page/waiting")! }

    private static func word(_ s: String, max: Int, allowed: (Character) -> Bool) -> Bool {
        !s.isEmpty && s.count <= max && s.allSatisfy { $0.isASCII && allowed($0) }
    }

    private static func number(_ s: String, upTo limit: Int) -> Int? {
        guard word(s, max: 3, allowed: { $0.isNumber }), let n = Int(s), n >= 0, n < limit else { return nil }
        return n
    }

    /// The action an address stands for, or nil for anything else.
    public static func parse(_ url: URL?) -> DemoAction? {
        guard let url = url, let c = URLComponents(url: url, resolvingAgainstBaseURL: false), c.scheme == scheme,
              c.user == nil, c.password == nil, c.port == nil, c.query == nil, c.fragment == nil,
              let host = c.host, c.path.hasPrefix("/") else { return nil }
        let parts = c.path.dropFirst().split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        switch (host, parts) {
        case ("page", let p) where p.count == 1:
            return DemoPages.Screen(rawValue: p[0]).map { .show($0, n: 1) }
        case ("page", let p) where p.count == 2 && p[0] == "waiting":
            guard let n = number(p[1], upTo: 100), n >= 1 else { return nil }
            return .show(.waiting, n: n)
        case ("answer", let p) where p.count == 2:
            guard VoiceNoteID.isValid(p[0]), word(p[1], max: 32, allowed: { $0.isLowercase || $0.isNumber || $0 == "-" || $0 == "_" }) else { return nil }
            return .answer(id: p[0], option: p[1])
        case ("dismiss", let p) where p.count == 1:
            return VoiceNoteID.isValid(p[0]) ? .dismiss(id: p[0]) : nil
        case ("undo", let p) where p.count == 1:
            return word(p[0], max: 64, allowed: { $0.isLetter || $0.isNumber || $0 == "-" }) ? .undo(run: p[0]) : nil
        case ("tick", let p) where p.count == 1:
            return number(p[0], upTo: DemoLookout.checklist.count).map { .tick($0) }
        case ("app", let p) where p.count == 1:
            return p[0] == "record" ? .app(.record) : (p[0] == "settings" ? .app(.settings) : nil)
        default:
            return nil
        }
    }
}

/// The demo's web screens: local pages in the organizer look, made from invented data, so Waiting, Today, Changes and More can be
/// used without a Mac. They hold no script. Every button is a link to a `midstory-demo://` address (see `DemoAction`) that the app
/// catches; every piece of text is escaped.
public enum DemoPages {
    public enum Screen: String, CaseIterable, Sendable { case waiting, today, changes, more, status }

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
    /// its faint grid, a title tab, outlined cards, outlined buttons (the suggested one filled), a dark strip of four buttons along
    /// the bottom and ink text, "Match the system" (Classic, Night in dark mode). Atkinson Hyperlegible comes inline from the app's
    /// bundled files (`DemoFonts`) when given, else the system font.
    private static let style = """
        :root{\(variables(dark: false))}
        @media (prefers-color-scheme: dark){:root{\(variables(dark: true))}}
        html{background:var(--screen)}
        body{margin:0;min-height:100vh;box-sizing:border-box;padding:16px 16px 110px;background-color:var(--screen);
        background-image:linear-gradient(var(--grid) 1px,transparent 1px),linear-gradient(90deg,var(--grid) 1px,transparent 1px);
        background-size:3px 3px;color:var(--ink);font:17px/1.4 "Atkinson Hyperlegible",-apple-system,system-ui,sans-serif}
        main{max-width:560px;margin:0 auto}
        a{color:inherit;text-decoration:none}
        h1{display:inline-block;margin:0 0 12px;padding:4px 14px 2px;background:var(--ink);color:var(--screen);
        font:700 20px/1.3 "Atkinson Hyperlegible",-apple-system,system-ui,sans-serif;border-radius:0 10px 10px 0}
        h1 .n{display:inline-block;min-width:20px;margin-left:6px;padding:0 6px;background:var(--screen);color:var(--ink);border-radius:10px;
        font-size:16px;text-align:center}
        h2{font:700 21px/1.3 "Atkinson Hyperlegible",-apple-system,system-ui,sans-serif;margin:6px 0 10px}
        .demo{color:var(--ink-2);font-size:14px;margin:0 0 14px;padding-bottom:8px;border-bottom:2px solid var(--ink)}
        .card{background:var(--tint);border:2px solid var(--ink);border-radius:12px;padding:12px 14px;margin:0 0 10px}
        .meta,.muted{color:var(--ink-2);font-size:14px}
        .notice{border:2px solid var(--ink);border-radius:12px;padding:8px 12px;margin:0 0 10px;font-size:15px}
        .notice.bad{background:var(--ink);color:var(--screen)}
        ul{list-style:none;margin:0;padding:0}
        pre{background:var(--tint);border:2px solid var(--ink);border-radius:12px;padding:12px;margin:0 0 10px;overflow-x:auto;
        white-space:pre-wrap;overflow-wrap:anywhere;
        font:14px/1.4 ui-monospace,Menlo,monospace}
        pre .add b{margin-right:6px}pre .del s{opacity:.8}
        p{margin:0 0 10px}
        .btn{display:inline-flex;align-items:center;justify-content:center;box-sizing:border-box;min-height:44px;padding:6px 18px;margin:4px 8px 4px 0;
        border:2px solid var(--ink);border-radius:12px;background:transparent;color:var(--ink)}
        .btn.on{background:var(--ink);color:var(--screen)}
        .btn.sm{padding:6px 14px}
        .btn[aria-disabled=true]{opacity:.5}
        .sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
        .navrow{display:flex;align-items:center;justify-content:space-between;margin:6px 0}
        .owl{width:44px;height:44px;fill:var(--ink)}.owl.xl{width:96px;height:96px}
        .done{display:flex;align-items:center;gap:10px;border:2px solid var(--ink);border-radius:12px;padding:6px 12px;margin:0 0 10px}
        .nap{text-align:center;padding:10px 0}
        .item{display:flex;align-items:center;gap:12px;min-height:44px;padding:6px 0}
        .chk{flex:none;width:24px;height:24px;box-sizing:border-box;border:2px solid var(--ink);border-radius:6px;text-align:center;line-height:20px;font-size:18px}
        .item.on .t{text-decoration:line-through;color:var(--ink-2)}
        .rows .row{display:flex;justify-content:space-between;align-items:center;min-height:44px}
        .rows small{display:block;color:var(--ink-2);font-size:14px}
        .acts{margin-top:6px}
        .strip{position:fixed;left:0;right:0;bottom:0;display:flex;background:var(--ink);color:var(--screen);padding:10px 8px calc(8px + env(safe-area-inset-bottom))}
        .strip a{flex:1;display:flex;flex-direction:column;align-items:center;min-height:48px;font-size:13px;opacity:.85}
        .strip a[aria-current=page]{font-weight:700;opacity:1;text-decoration:underline}
        .strip .ic{position:relative;display:block;width:34px;height:30px}
        .strip .ic svg{width:34px;height:30px}
        .strip .cnt{position:absolute;top:-6px;right:-12px;min-width:20px;padding:0 5px;background:var(--screen);color:var(--ink);
        border-radius:10px;font-size:15px;line-height:20px;text-align:center}
        """

    /// The lookout in 14 by 14 square cells (the same drawing as the Lookout's pages): awake, asleep and happy.
    private static let owls = [
        "awake": "M1 0h1v1h-1zM12 0h1v1h-1zM1 1h2v1h-2zM11 1h2v1h-2zM1 2h12v1h-12zM0 3h14v1h-14zM0 4h2v1h-2zM6 4h2v1h-2zM12 4h2v1h-2zM0 5h2v1h-2zM3 5h2v1h-2zM6 5h2v1h-2zM9 5h2v1h-2zM12 5h2v1h-2zM0 6h2v1h-2zM3 6h2v1h-2zM6 6h2v1h-2zM9 6h2v1h-2zM12 6h2v1h-2zM0 7h2v1h-2zM6 7h2v1h-2zM12 7h2v1h-2zM0 8h14v1h-14zM1 9h12v1h-12zM1 10h1v1h-1zM3 10h2v1h-2zM6 10h2v1h-2zM9 10h2v1h-2zM12 10h1v1h-1zM2 11h10v1h-10zM3 12h2v1h-2zM9 12h2v1h-2zM2 13h3v1h-3zM9 13h3v1h-3z",
        "asleep": "M1 0h1v1h-1zM12 0h1v1h-1zM1 1h2v1h-2zM11 1h2v1h-2zM1 2h12v1h-12zM0 3h14v1h-14zM0 4h14v1h-14zM0 5h14v1h-14zM0 6h2v1h-2zM6 6h2v1h-2zM12 6h2v1h-2zM0 7h14v1h-14zM0 8h14v1h-14zM1 9h12v1h-12zM1 10h1v1h-1zM3 10h2v1h-2zM6 10h2v1h-2zM9 10h2v1h-2zM12 10h1v1h-1zM2 11h10v1h-10zM3 12h2v1h-2zM9 12h2v1h-2zM2 13h3v1h-3zM9 13h3v1h-3z",
        "happy": "M1 0h1v1h-1zM12 0h1v1h-1zM1 1h2v1h-2zM11 1h2v1h-2zM1 2h12v1h-12zM0 3h14v1h-14zM0 4h14v1h-14zM0 5h3v1h-3zM5 5h4v1h-4zM11 5h3v1h-3zM0 6h2v1h-2zM3 6h2v1h-2zM6 6h2v1h-2zM9 6h2v1h-2zM12 6h2v1h-2zM0 7h14v1h-14zM0 8h14v1h-14zM1 9h12v1h-12zM1 10h1v1h-1zM3 10h2v1h-2zM6 10h2v1h-2zM9 10h2v1h-2zM12 10h1v1h-1zM2 11h10v1h-10zM3 12h2v1h-2zM9 12h2v1h-2zM2 13h3v1h-3zM9 13h3v1h-3z",
    ]

    private static func owl(_ state: String, _ size: String = "") -> String {
        "<svg class=\"owl \(state)\(size.isEmpty ? "" : " " + size)\" viewBox=\"0 0 14 14\" aria-hidden=\"true\" focusable=\"false\"><path d=\"\(owls[state] ?? "")\"/></svg>"
    }

    private static let ring = "<circle cx=\"17\" cy=\"15\" r=\"13\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\"/>"
    private static let icons: [Screen: String] = [
        .waiting: ring + "<path d=\"M9 16h5l2 3h2l2-3h5M10 16l3-6h8l3 6\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\" stroke-linejoin=\"round\"/>",
        .today: ring + "<rect x=\"10\" y=\"9\" width=\"14\" height=\"13\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\"/><path d=\"M10 13h14M13 7v4M21 7v4\" stroke=\"currentColor\" stroke-width=\"2\"/>",
        .changes: ring + "<path d=\"M10 12h12l-3-3M24 18H12l3 3\" fill=\"none\" stroke=\"currentColor\" stroke-width=\"2\" stroke-linecap=\"round\" stroke-linejoin=\"round\"/>",
        .more: ring + "<circle cx=\"11\" cy=\"15\" r=\"1.8\" fill=\"currentColor\"/><circle cx=\"17\" cy=\"15\" r=\"1.8\" fill=\"currentColor\"/><circle cx=\"23\" cy=\"15\" r=\"1.8\" fill=\"currentColor\"/>",
    ]

    private static func href(_ action: DemoAction) -> String { escape(action.url.absoluteString) }

    private static func strip(here: Screen, waiting: Int) -> String {
        let items: [(Screen, String)] = [(.waiting, "Waiting"), (.today, "Today"), (.changes, "Changes"), (.more, "More")]
        let lit: Screen = here == .status ? .more : here
        let links = items.map { screen, label -> String in
            let count = screen == .waiting && waiting > 0 ? "<span class=\"cnt\">\(waiting)</span>" : ""
            let name = screen == .waiting && waiting > 0 ? "Waiting, \(waiting)" : label
            return "<a href=\"\(href(.show(screen, n: 1)))\" aria-label=\"\(escape(name))\"\(screen == lit ? " aria-current=\"page\"" : "")>"
                + "<span class=\"ic\"><svg viewBox=\"0 0 34 30\" aria-hidden=\"true\">\(icons[screen] ?? "")</svg>\(count)</span>\(label)</a>"
        }.joined()
        return "<nav class=\"strip\" aria-label=\"Pages\">\(links)</nav>"
    }

    private static func page(_ tab: String, here: Screen, waiting: Int, fonts: DemoFonts, _ body: String) -> String {
        let count = here == .waiting && waiting > 0 ? " <span class=\"n\">\(waiting)</span>" : ""
        return """
        <!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
        <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'\(fonts.isEmpty ? "" : "; font-src data:")">
        <meta name="color-scheme" content="light dark">
        <title>\(escape(tab))</title><style>
        \(fonts.css)\(style)
        </style></head><body><main><h1>\(escape(tab))\(count)</h1><div class="demo">Demo: invented notes, no Mac.</div>\(body)</main>\(strip(here: here, waiting: waiting))</body></html>
        """
    }

    private static func notice(_ flash: DemoFlash?) -> String {
        guard let flash = flash else { return "" }
        if flash.ok { return "<div class=\"done\" role=\"status\">\(owl("happy"))<span>\(escape(flash.text))</span></div>" }
        return "<div class=\"notice bad\" role=\"status\">\(escape(flash.text))</div>"
    }

    private static func diff(_ text: String) -> String {
        let lines = text.split(separator: "\n", omittingEmptySubsequences: false).map { line -> String in
            if line.hasPrefix("+") && !line.hasPrefix("+++") { return "<span class=\"add\"><b>+</b>\(escape(String(line.dropFirst())))</span>" }
            if line.hasPrefix("-") && !line.hasPrefix("---") { return "<span class=\"del\"><b>\u{2212}</b><s>\(escape(String(line.dropFirst())))</s></span>" }
            return "<span>\(escape(String(line)))</span>"
        }
        return "<pre>" + lines.joined(separator: "\n") + "</pre>"
    }

    private static func waitingPage(_ s: DemoSnapshot, n: Int, flash: DemoFlash?, fonts: DemoFonts) -> String {
        let total = s.asks.count
        var out = notice(flash)
        guard total > 0 else {
            out += "<div class=\"nap\">\(owl("asleep", "xl"))<h2>All clear. The lookout is napping.</h2><p class=\"muted\">Nothing is waiting for you. "
                + "The next question will show up here.</p><a class=\"btn\" href=\"\(href(.show(.today, n: 1)))\">See Today</a></div>"
            return page("Waiting", here: .waiting, waiting: 0, fonts: fonts, out)
        }
        let at = min(max(n, 1), total)
        let ask = s.asks[at - 1]
        let blocked = ask.blockedOptionIds
        out += "<section class=\"card\" aria-label=\"Waiting on you, \(at) of \(total)\"><div class=\"meta\">\(at) of \(total)"
            + (ask.kind == "card" ? " &middot; for your information" : "") + "</div><h2>\(escape(ask.title))</h2>"
        if ask.blocks { out += "<p class=\"muted\">A job is waiting on this.</p>" }
        out += ask.body.split(separator: "\n").map { "<p>\(escape(String($0)))</p>" }.joined()
        if let plan = ask.plan {
            if plan.ok {
                out += plan.diffs.map { "<p class=\"muted\">\(escape($0.path))</p>" + diff($0.diff) }.joined()
            } else {
                out += "<div class=\"notice bad\">The planned changes for this question could not be shown, so it cannot be approved here.</div>"
            }
        }
        out += "<div class=\"acts\">"
        if ask.kind == "card" {
            out += "<a class=\"btn on\" href=\"\(href(.dismiss(id: ask.id)))\">Got it</a>"
        } else {
            out += ask.options.map { o -> String in
                if blocked.contains(o.id) { return "<span class=\"btn\" aria-disabled=\"true\">\(escape(o.label))</span>" }
                let mark = o.recommended ? "<span class=\"sr\"> (suggested)</span>" : ""
                return "<a class=\"btn\(o.recommended ? " on" : "")\" href=\"\(href(.answer(id: ask.id, option: o.id)))\">\(escape(o.label))\(mark)</a>"
            }.joined()
        }
        out += "</div></section>"
        if total > 1 {
            let prev = (at - 2 + total) % total + 1, next = at % total + 1
            out += "<div class=\"navrow\"><a class=\"btn sm\" rel=\"prev\" href=\"\(href(.show(.waiting, n: prev)))\">&#9666; Prev</a>\(owl("awake"))"
                + "<a class=\"btn sm\" rel=\"next\" href=\"\(href(.show(.waiting, n: next)))\">Next &#9656;</a></div>"
        } else {
            out += "<div class=\"navrow\">\(owl("awake"))</div>"
        }
        return page("Waiting", here: .waiting, waiting: total, fonts: fonts, out)
    }

    private static let calendar = ["9:30 Call with Pat Example about the Q3 numbers", "11:00 Planning with Sam Sample", "15:00 Example Corp: Q3 review"]

    private static func todayPage(_ s: DemoSnapshot, flash: DemoFlash?, fonts: DemoFonts) -> String {
        let events = calendar.map { "<li>\(escape($0))</li>" }.joined()
        let lines = DemoLookout.checklist.enumerated().map { i, text -> String in
            let done = s.ticks.contains(i)
            return "<li><a class=\"item\(done ? " on" : "")\" href=\"\(href(.tick(i)))\" role=\"checkbox\" aria-checked=\"\(done)\">"
                + "<span class=\"chk\">\(done ? "&#10003;" : "")</span><span class=\"t\">\(escape(text))</span></a></li>"
        }.joined()
        let body = notice(flash) + "<p class=\"muted\">Wednesday, 2 December</p><section class=\"card\"><h2>Calendar</h2><ul>\(events)</ul></section>"
            + "<section class=\"card\"><h2>To do</h2><ul>\(lines)</ul></section>"
        return page("Today", here: .today, waiting: s.asks.count, fonts: fonts, body)
    }

    private static func changesPage(_ s: DemoSnapshot, flash: DemoFlash?, fonts: DemoFonts) -> String {
        let rows = s.changes.map { c -> String in
            let tail = c.canUndo ? "<div class=\"acts\"><a class=\"btn sm\" href=\"\(href(.undo(run: c.runId)))\">Undo</a></div>" : " (undone)"
            return "<li class=\"card\">\(escape(c.summary))\(tail)</li>"
        }.joined()
        return page("Changes", here: .changes, waiting: s.asks.count, fonts: fonts, notice(flash) + (rows.isEmpty ? "<p>No changes yet.</p>" : "<ul>\(rows)</ul>"))
    }

    private static func morePage(_ s: DemoSnapshot, fonts: DemoFonts) -> String {
        func row(_ action: DemoAction, _ name: String, _ note: String) -> String {
            "<a class=\"card row\" href=\"\(href(action))\"><span><b>\(escape(name))</b><small>\(escape(note))</small></span><span>&#9656;</span></a>"
        }
        let rows = row(.app(.record), "Record", "Record a voice note") + row(.app(.settings), "Settings", "This app and this phone")
            + row(.show(.status, n: 1), "Status", "Is everything running?")
        return page("More", here: .more, waiting: s.asks.count, fonts: fonts, "<nav class=\"rows\" aria-label=\"More pages\">\(rows)</nav>")
    }

    /// One screen. `n` is the 1-based card on Waiting; `flash` is the sentence a tap just earned.
    public static func html(_ screen: Screen, _ state: DemoSnapshot, n: Int = 1, flash: DemoFlash? = nil, fonts: DemoFonts = .none) -> String {
        switch screen {
        case .waiting: return waitingPage(state, n: n, flash: flash, fonts: fonts)
        case .today: return todayPage(state, flash: flash, fonts: fonts)
        case .changes: return changesPage(state, flash: flash, fonts: fonts)
        case .more: return morePage(state, fonts: fonts)
        case .status: return page("Status", here: .status, waiting: state.asks.count, fonts: fonts, "<pre>\(escape(state.status))</pre>")
        }
    }
}
