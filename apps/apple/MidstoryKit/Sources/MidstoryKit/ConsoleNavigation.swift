import Foundation

/// How the iPhone app's one web view of the Lookout treats a navigation, and where a `midstory://` link opens in it.
/// Pure logic, so it can be tested without a web view.
public enum ConsoleNavigation {
    /// A piece the app does natively and opens as a sheet.
    public enum Native: Equatable, Sendable { case record, settings }

    public enum Decision: Equatable, Sendable {
        /// Load it in the web view (same origin as the Lookout).
        case load
        /// Cancel the navigation and open the native piece.
        case native(Native)
        /// Cancel it: another origin, or a scheme that is not http or https. The web view never leaves the Lookout.
        case refuse
        /// Cancel it in the web view and hand the link to Safari: a person tapped an https link to another origin.
        case openInSafari
    }

    public static let recordPath = "/app/record"
    public static let settingsPath = "/app/settings"

    /// `tappedLink` is true for a main-frame navigation WebKit reports as a link activation. Only then may an `https` link to
    /// another origin open outside the app (iOS gives it to Safari or to an app that claims that site); other navigations to
    /// another origin, other schemes and a URL with a user name or password are refused. This flag is a convenience, not a
    /// guard: WebKit also reports a script's `a.click()` as a link activation and keeps a tap's type through a redirect. The
    /// real guards are the Lookout's CSP (`script-src 'self'`) and that every `Location` it sends is a local path.
    public static func decide(_ url: URL?, allowed: Origin, tappedLink: Bool = false) -> Decision {
        guard let url = url else { return .refuse }
        if url.absoluteString.lowercased() == "about:blank" { return .load }
        guard let origin = Origin(url), origin == allowed else {
            if tappedLink, url.scheme?.lowercased() == "https", let host = url.host, !host.isEmpty,
               url.user == nil, url.password == nil { return .openInSafari }
            return .refuse
        }
        switch url.path.lowercased() {
        // Record and Settings open only from a tapped link: a page that loads them by itself (a redirect, a frame, a script's
        // navigation) opens nothing. WebKit also reports a script's `a.click()` as a tap, so the Lookout's CSP stays the real guard.
        case recordPath, recordPath + "/": return tappedLink ? .native(.record) : .refuse
        case settingsPath, settingsPath + "/": return tappedLink ? .native(.settings) : .refuse
        default: return .load
        }
    }

    /// The Lookout path a link opens: `midstory://asks/<id>` is `/?ask=<id>`; `midstory://` is `/`. An id that is not 26 base32
    /// characters maps to `/`.
    public static func path(for link: AppLink?) -> String {
        if case .ask(let id)? = link, VoiceNoteID.isValid(id) { return "/?ask=\(id)" }
        return "/"
    }

    /// A raw URL: one `AppLink` refuses (a bad id, a stray query, another scheme) maps to `/`.
    public static func path(for url: URL) -> String { path(for: AppLink.parse(url)) }

    /// Script run (in an isolated content world) after each load: true when the page has the Lookout's own strip of page buttons
    /// (it always has a link to `/more`), so the app's native bar can go. Record and Settings are listed on that page for an app's
    /// web view, so every page of the Lookout has them one tap away.
    public static let pageHasKeysScript = "document.querySelector('a[href$=\"/more\"]') !== null"

    /// The demo has no Lookout: it shows the local page that matches a path (Waiting for `/`, and for `/?ask=<id>`).
    public static func demoScreenName(forPath path: String) -> String {
        let first = path.split(separator: "?").first.map(String.init) ?? path
        switch first.trimmingCharacters(in: CharacterSet(charactersIn: "/")).lowercased() {
        case "today": return "today"
        case "changes": return "changes"
        case "more": return "more"
        case "status": return "status"
        default: return "waiting"
        }
    }

    /// The Lookout path a `--screen` launch option opens (screenshots and tests), or nil when the screen is a native one.
    public static func path(forLaunchScreen name: String?) -> String? {
        switch name {
        case "waiting": return "/"
        case "today", "changes", "more", "status": return "/" + (name ?? "")
        case "ask": return "/?ask=\(DemoLookout.applyId)"
        default: return nil
        }
    }
}
