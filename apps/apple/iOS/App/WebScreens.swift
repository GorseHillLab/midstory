import SwiftUI
import WebKit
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
/// made from invented data and can go nowhere else.
@MainActor
final class WebController: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    let webView: WKWebView
    /// True once the loaded page carries the Lookout's own strip of page buttons (its link to `/more`), so the app's own bar can go.
    @Published private(set) var pageHasKeys = false
    /// Set when a page could not be loaded: one sentence.
    @Published private(set) var failure: String?
    var onNative: (ConsoleNavigation.Native) -> Void = { _ in }
    var onPullToRefresh: () async -> Void = {}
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
        webView.backgroundColor = UIColor(Console.steel2)
        webView.scrollView.backgroundColor = UIColor(Console.steel2)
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

    /// Shows the demo's local page for a Lookout path.
    func loadDemo(path: String, changes: [Change], status: String) {
        demo = true
        allowed = nil
        failure = nil
        pageHasKeys = false
        let screen = DemoPages.Screen(rawValue: ConsoleNavigation.demoScreenName(forPath: path)) ?? .today
        webView.loadHTMLString(DemoPages.html(screen, changes: changes, status: status), baseURL: nil)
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
            decisionHandler(url?.absoluteString.lowercased() == "about:blank" ? .allow : .cancel)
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

/// The whole app, once paired: the Lookout's console in one web view, with nothing at the bottom. Until the loaded page carries
/// its own RECORD and SETTINGS keys, a slim strip at the top gives them.
struct ConsoleView: View {
    @ObservedObject var model: AppModel
    @ObservedObject private var session = PagesSession.shared
    /// A Lookout path to open (set by a link or a launch option); cleared once it has been loaded.
    @Binding var path: String?
    var openNative: (ConsoleNavigation.Native) -> Void
    @StateObject private var controller = WebController()

    private var ready: Bool { model.isDemo || session.state == .ready }

    var body: some View {
        VStack(spacing: 0) {
            if !controller.pageHasKeys && ready { ConsoleStrip(waiting: model.summary?.waiting ?? 0, openNative: openNative) }
            content
        }
        .background(Console.steel2.ignoresSafeArea())
        .task {
            controller.onNative = openNative
            controller.onPullToRefresh = { await refresh() }
            if !model.isDemo { await session.signIn(model: model) }
            await model.refresh()
        }
        .task(id: LoadKey(ready: ready, path: path)) {
            guard ready, let base = model.base, let p = path else { return }
            if model.isDemo {
                controller.loadDemo(path: p, changes: model.changes, status: model.demo?.summaryStatus ?? "")
            } else {
                controller.load(path: p, base: base)
            }
            path = nil
        }
    }

    private struct LoadKey: Equatable { let ready: Bool; let path: String? }

    @ViewBuilder private var content: some View {
        if case .failed(let why) = session.state, !model.isDemo {
            ConsoleErrorView(headline: "The console couldn't be opened.", why: why, offline: model.offline) {
                Task { await session.signIn(model: model, force: true); if path == nil { path = "/" } }
            }
        } else if let why = controller.failure, !model.isDemo {
            ConsoleErrorView(headline: "That page couldn't be opened.", why: why, offline: model.offline) { Task { await refresh() } }
        } else if ready {
            WebHost(controller: controller)
        } else {
            ConsolePanel {
                DOSScreen(bar: "MIDSTORY") { Text("Opening the console from your Mac…") }
            }
            .accessibilityLabel("Opening the console from your Mac")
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

/// The slim header strip until the Lookout's own page has its strip of page buttons: grey-green panel, a black MIDSTORY plate and two
/// square pushbuttons.
struct ConsoleStrip: View {
    let waiting: Int
    let openNative: (ConsoleNavigation.Native) -> Void

    var body: some View {
        HStack(spacing: 10) {
            Plate(text: "Midstory", size: 17)
                .accessibilityLabel(waiting > 0 ? "Midstory, \(waiting) waiting" : "Midstory")
            Spacer(minLength: 0)
            Button("RECORD") { openNative(.record) }
                .buttonStyle(PushbuttonStyle(lit: true, minHeight: 40)).frame(width: 110)
                .accessibilityLabel("Record a voice note")
            Button("SETTINGS") { openNative(.settings) }
                .buttonStyle(PushbuttonStyle(minHeight: 40)).frame(width: 110)
                .accessibilityLabel("Settings")
        }
        .padding(.horizontal, 12).padding(.top, 8).padding(.bottom, 4)
        .background(Console.steel)
        .overlay(alignment: .bottom) { Rectangle().fill(Console.edge).frame(height: 1) }
    }
}

/// A page that couldn't open: a DOS dialog with the reason and a green Try again button.
struct ConsoleErrorView: View {
    let headline: String
    let why: String
    let offline: String?
    let retry: () -> Void

    var body: some View {
        ConsolePanel(title: "Midstory") {
            DOSScreen(bar: "ERROR") {
                DOSDialog(title: "Not opened") {
                    Text(headline)
                    Text(why)
                    if let offline = offline { Text(offline).font(Console.mono(.footnote)) }
                    HStack { Spacer(); Button("Try again", action: retry).buttonStyle(DOSButtonStyle(def: true)); Spacer() }
                }
            }
            Spacer(minLength: 0)
        }
    }
}
