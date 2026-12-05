import SwiftUI
import WebKit
import Combine
import UIKit
import MidstoryKit

/// The phone's page sign-in, once per launch. The pages know a browser by a cookie only the Lookout can set, so the app asks the Mac
/// for a one-time page code (with its bearer token, after the server's proof), and a web view of its own posts that code to the
/// Mac's `/pair/<code>` route. The Mac answers with a session cookie for a child of this app's device. The cookie lives in a
/// non-persistent data store shared by every page the web view opens: it ends with the app's process, nothing is written to disk, and the
/// app never reads it. The bearer token is never in a web view.
@MainActor
final class PagesSession: NSObject, ObservableObject, WKNavigationDelegate {
    static let shared = PagesSession()

    enum State: Equatable { case idle, signingIn, ready, failed(String) }

    /// One non-persistent store for every page tab, so one sign-in serves all three.
    private(set) var store = WKWebsiteDataStore.nonPersistent()
    @Published private(set) var state: State = .idle
    private var signer: WKWebView?
    private var allowed: Origin?

    /// Signs in unless a sign-in is under way or done. Pass `force` to sign in again (the Mac forgot this session).
    func signIn(model: AppModel, force: Bool = false) async {
        if state == .signingIn || (state == .ready && !force) { return }
        state = .signingIn
        do {
            let request = try await model.pagesSignInRequest()
            guard let url = request.url, let origin = Origin(url) else { throw PagesSignInError.notThePairedMac }
            allowed = origin
            let config = WKWebViewConfiguration()
            config.websiteDataStore = store
            let view = WKWebView(frame: .zero, configuration: config)
            view.navigationDelegate = self
            signer = view
            var timed = request
            timed.timeoutInterval = 20
            view.load(timed)
        } catch {
            state = .failed(error.localizedDescription)
        }
    }

    /// Forget the session: the pairing changed or was removed. The cookie goes with the store.
    func reset() async {
        signer?.stopLoading()
        signer = nil
        state = .idle
        await store.removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = navigationAction.request.url
        if let allowed = allowed, NavigationPolicy.decide(url, allowed: allowed) == .allow { decisionHandler(.allow) } else { decisionHandler(.cancel) }
    }

    /// The Mac answers a good code with a redirect to `/`; any other page (its "already used or expired" page) is a failure.
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard webView === signer else { return }
        let path = webView.url?.path ?? ""
        finish(path == "/" || path.isEmpty ? .ready : .failed("The Mac didn't accept the sign-in code. Try again."))
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if webView === signer { finish(.failed("The Mac couldn't be reached to show this page.")) }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if webView === signer { finish(.failed("The Mac couldn't be reached to show this page.")) }
    }

    private func finish(_ result: State) {
        signer = nil
        state = result
    }
}


/// A `WKWebView` limited to the exact origin of the paired Lookout (`ConsoleNavigation`): another origin, `file:`, `javascript:` and
/// the like are refused (an `https` link WebKit reports as tapped opens outside the app instead, in Safari or an app that claims that site; the real guards
/// against a page sending the person away are the Lookout's CSP and that its redirects are always local paths), and `/app/record` and `/app/settings` are
/// cancelled and handed to the app's own sheets. The app's bearer token is never in it. The pages know a browser by a session cookie of its own (a `browser`-kind child of this app's device,
/// signed in by `PagesSession`), which only the Lookout can set and which the app never reads. In demo mode the view loads local pages
/// made from invented data, and the only links it follows are the pages' own `midstory-demo://` buttons (`DemoAction`); it can go nowhere else.
@MainActor
final class WebController: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    let webView: WKWebView
    /// True once the loaded page carries the Lookout's own strip of page buttons (its link to `/more`), so the app's own bar can go.
    @Published private(set) var pageHasKeys = false
    /// Set when a page could not be loaded: one sentence.
    @Published private(set) var failure: String?
    var onNative: (ConsoleNavigation.Native) -> Void = { _ in }
    var onPullToRefresh: () async -> Void = {}
    /// The demo Lookout whose pages are showing (nil outside the demo), and what to do after a tap changed it.
    var demoSource: () -> DemoLookout? = { nil }
    var onDemoChanged: () -> Void = {}
    private var allowed: Origin?
    private var demo = false

    override init() {
        let config = WKWebViewConfiguration()
        // Never the persistent store: the demo's pages get their own throwaway store, the real pages the session's shared one.
        config.websiteDataStore = AppModel.shared.isDemo ? .nonPersistent() : PagesSession.shared.store
        webView = WKWebView(frame: .zero, configuration: config)
        super.init()
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.isOpaque = false
        webView.backgroundColor = UIColor(Organizer.screen)
        webView.scrollView.backgroundColor = UIColor(Organizer.screen)
        webView.allowsBackForwardNavigationGestures = true
        let refresh = UIRefreshControl()
        refresh.addAction(UIAction { [weak self, weak refresh] _ in
            Task { @MainActor in
                await self?.onPullToRefresh()
                refresh?.endRefreshing()
            }
        }, for: .valueChanged)
        webView.scrollView.refreshControl = refresh
    }

    /// Shows the demo's local page for a Lookout path (`/`, `/today`, `/changes`, `/more`, `/status`, `/?ask=<id>`). The pages carry their own
    /// strip of four buttons, so the app's own bar goes. The caller passes the demo Lookout, so the page never depends on which
    /// `.task` ran first; with none, nothing changes (the app's own bar stays).
    func loadDemo(path: String, lookout given: DemoLookout?) {
        guard let lookout = given ?? demoSource() else { return }
        demo = true
        allowed = nil
        failure = nil
        pageHasKeys = true
        let screen = DemoPages.Screen(rawValue: ConsoleNavigation.demoScreenName(forPath: path)) ?? .waiting
        let items = URLComponents(string: path)?.queryItems ?? []
        let snapshot = lookout.snapshot()
        let n = items.first { $0.name == "ask" }?.value.flatMap { id in snapshot.asks.firstIndex { $0.id == id }.map { $0 + 1 } }
            ?? items.first { $0.name == "n" }?.value.flatMap(Int.init) ?? 1
        showDemo(DemoResult(screen: screen, n: n, flash: nil), of: lookout)
    }

    private func showDemo(_ result: DemoResult, of lookout: DemoLookout) {
        webView.loadHTMLString(DemoPages.html(result.screen, lookout.snapshot(), n: result.n, flash: result.flash, fonts: Self.demoFonts), baseURL: nil)
    }

    /// The bundled Atkinson Hyperlegible files, read once; the demo's pages carry them inline (`font-src data:`, nothing from outside).
    private static let demoFonts: DemoFonts = {
        func file(_ name: String) -> Data? { Bundle.main.url(forResource: name, withExtension: "ttf").flatMap { try? Data(contentsOf: $0) } }
        return DemoFonts(regular: file("AtkinsonHyperlegible-Regular"), bold: file("AtkinsonHyperlegible-Bold"))
    }()

    /// A tap on a demo page: Record and Settings open the app's own sheets; everything else changes the in-memory demo and loads the page it leads to.
    private func demoTapped(_ action: DemoAction) {
        if case .app(let piece) = action { onNative(piece); return }
        guard let lookout = demoSource() else { return }
        showDemo(lookout.perform(action), of: lookout)
        onDemoChanged()
    }

    /// Loads a path of the Lookout (`/`, `/?ask=<id>`, `/status`).
    func load(path: String, base: URL) {
        demo = false
        failure = nil
        guard let origin = Origin(base), let url = URL(string: path, relativeTo: base)?.absoluteURL,
              ConsoleNavigation.decide(url, allowed: origin) == .load else { return }
        allowed = origin
        webView.load(URLRequest(url: url))
    }

    /// Loads the page on screen again (or the Lookout's front page when nothing has loaded).
    func reloadCurrent(base: URL) {
        if !demo, webView.url != nil, webView.url?.scheme != nil, let allowed = allowed,
           ConsoleNavigation.decide(webView.url, allowed: allowed) == .load { webView.reload() } else { load(path: "/", base: base) }
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let url = navigationAction.request.url
        if demo {
            // Only the page's own load (about:blank) and a tapped `midstory-demo://` link in the page itself; nothing else is ever loaded.
            let tapped = navigationAction.navigationType == .linkActivated && navigationAction.targetFrame?.isMainFrame == true
            if url?.absoluteString.lowercased() == "about:blank" {
                decisionHandler(.allow)
            } else if tapped, let action = DemoAction.parse(url) {
                decisionHandler(.cancel)
                demoTapped(action)
            } else {
                decisionHandler(.cancel)
            }
            return
        }
        guard let allowed = allowed else { decisionHandler(.cancel); return }
        let tapped = navigationAction.navigationType == .linkActivated && navigationAction.targetFrame?.isMainFrame == true
        switch ConsoleNavigation.decide(url, allowed: allowed, tappedLink: tapped) {
        case .load: decisionHandler(.allow)
        case .openInSafari:
            decisionHandler(.cancel)
            if let url = url { UIApplication.shared.open(url) }
        case .native(let piece):
            decisionHandler(.cancel)
            onNative(piece)
        case .refuse: decisionHandler(.cancel)
        }
    }

    /// Looks for the Lookout's own strip of page buttons after each load. The script runs in an isolated content world, never the page's.
    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        guard !demo else { return }
        webView.evaluateJavaScript(ConsoleNavigation.pageHasKeysScript, in: nil, in: .defaultClient) { [weak self] result in
            if case .success(let value) = result, let has = value as? Bool { self?.pageHasKeys = has } else { self?.pageHasKeys = false }
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        fail(error)
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        fail(error)
    }

    private func fail(_ error: Error) {
        if (error as NSError).code == NSURLErrorCancelled { return } // a refused or intercepted navigation is not a failure
        failure = "The Mac couldn't be reached to show this page."
        pageHasKeys = false // no page is showing: the app's own strip comes back, so Record and Settings stay reachable
    }

    /// A link that wants a new window: never a new web view, and nothing is opened.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? { nil }
}

struct WebHost: UIViewRepresentable {
    let controller: WebController
    func makeUIView(context: Context) -> WKWebView { controller.webView }
    func updateUIView(_ uiView: WKWebView, context: Context) {}
}

/// The whole app, once paired: the Lookout's pages in one web view. The pages carry their own strip of buttons (with Record and
/// Settings on More); until a loaded page has it (the demo's pages, or a page that failed), the app's own strip sits at the bottom.
struct ConsoleView: View {
    @ObservedObject var model: AppModel
    @ObservedObject private var session = PagesSession.shared
    /// A Lookout path to open (set by a link or a launch option); cleared once it has been loaded.
    @Binding var path: String?
    var openNative: (ConsoleNavigation.Native) -> Void
    @StateObject private var controller = WebController()

    private var ready: Bool { model.isDemo || session.state == .ready }
    /// True when a page of the Lookout is on screen (not the opening, failed or error screens).
    private var pageShowing: Bool { ready && (model.isDemo || controller.failure == nil) }

    var body: some View {
        VStack(spacing: 0) {
            // Drawn by the app in every state (opening, failed, a page showing, the demo): no page can hide or cover it.
            OrganizerSettingsBar { openNative(.settings) }
            content
            // The page's own strip when one is showing; otherwise (opening, failed, error) the app's own, so Record and Settings
            // ("Forget this Mac") stay reachable.
            if !(pageShowing && controller.pageHasKeys) {
                OrganizerStrip(waiting: model.summary?.waiting ?? 0, current: nil, openPage: { path = $0 }, openNative: openNative)
            }
        }
        .background(Organizer.screen.ignoresSafeArea())
        .task {
            controller.onNative = openNative
            controller.onPullToRefresh = { await refresh() }
            controller.demoSource = { model.demo }
            controller.onDemoChanged = { Task { await model.refresh() } }
            if !model.isDemo { await session.signIn(model: model) }
            await model.refresh()
        }
        .onReceive(model.$demoResets.dropFirst()) { _ in path = "/" } // "Reset the demo" starts it over at Waiting
        .onReceive(model.$pairings.dropFirst()) { _ in path = "/" }   // "Pair again…" while paired: front page, once signed in
        .task(id: LoadKey(ready: ready, path: path, resets: model.demoResets)) {
            guard ready, let base = model.base, let p = path else { return }
            if model.isDemo {
                controller.loadDemo(path: p, lookout: model.demo)
            } else {
                controller.load(path: p, base: base)
            }
            path = nil
        }
    }

    /// `resets` reloads the page after "Reset the demo" even when the path was already "/" (demo taps never change `path`).
    private struct LoadKey: Equatable { let ready: Bool; let path: String?; let resets: Int }

    @ViewBuilder private var content: some View {
        if case .failed(let why) = session.state, !model.isDemo {
            OrganizerErrorView(headline: "The Lookout couldn't be opened.", why: why, offline: model.offline) {
                Task { await session.signIn(model: model, force: true); if path == nil { path = "/" } }
            }
        } else if let why = controller.failure, !model.isDemo {
            OrganizerErrorView(headline: "That page couldn't be opened.", why: why, offline: model.offline) { Task { await refresh() } }
        } else if ready {
            // The demo's own strip is the page's last thing: let its web view reach the bottom edge so the strip fills the
            // home-indicator area. The paired pages are left as they were.
            WebHost(controller: controller).ignoresSafeArea(edges: model.isDemo ? .bottom : [])
        } else {
            OrganizerScreen(title: "Midstory") {
                Text("Opening the Lookout from your Mac…")
                Spacer(minLength: 0)
            }
            .accessibilityElement(children: .combine)
            .accessibilityLabel("Opening the Lookout from your Mac")
        }
    }

    /// Pull down: sign in again (a session the Mac has forgotten is replaced), then load the page again.
    private func refresh() async {
        guard let base = model.base else { return }
        if model.isDemo { await model.refresh(); return }
        if !model.isDemo {
            await session.signIn(model: model, force: true)
            guard session.state == .ready else { return }
        }
        await model.refresh()
        controller.reloadCurrent(base: base)
    }
}

/// A page that couldn't open: an outlined card with the reason and a filled Try again button.
struct OrganizerErrorView: View {
    let headline: String
    let why: String
    let offline: String?
    let retry: () -> Void

    var body: some View {
        OrganizerScreen(title: "Midstory") {
            OrganizerCard(title: "Not opened") {
                Text(headline)
                Text(why)
                if let offline = offline { Text(offline).font(Organizer.small) }
                HStack { Spacer(); Button("Try again", action: retry).buttonStyle(OrganizerButtonStyle(filled: true)); Spacer() }
            }
            Spacer(minLength: 0)
        }
    }
}
