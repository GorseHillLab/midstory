import SwiftUI
import WebKit
import UIKit
import MidstoryKit

/// The phone's page sign-in, once per launch. The pages know a browser by a cookie only the Lookout can set, so the app asks the Mac
/// for a one-time page code (with its bearer token, after the server's proof), and a web view of its own posts that code to the
/// Mac's `/pair/<code>` route. The Mac answers with a session cookie for a child of this app's device. The cookie lives in a
/// non-persistent data store shared by the three page tabs: it ends with the app's process, nothing is written to disk, and the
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

/// A `WKWebView` limited to the exact origin of the paired Lookout (`NavigationPolicy`): another host, another port or a user name in a
/// link goes to Safari instead, and `file:`, `javascript:` and the like go nowhere. The app's bearer token is never in it. The pages know
/// a browser by a session cookie of its own (a `browser`-kind child of this app's device, signed in by `PagesSession`), which only the
/// Lookout can set and which the app never reads. In demo mode the view loads local pages made from invented data and can go
/// nowhere else.
@MainActor
final class WebController: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    let webView: WKWebView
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
    }

    func loadDemo(html: String) {
        demo = true
        allowed = nil
        webView.loadHTMLString(html, baseURL: nil)
    }

    /// Loads a page of the Lookout.
    func load(_ url: URL) {
        demo = false
        guard let origin = Origin(url), NavigationPolicy.decide(url, allowed: origin) == .allow else { return }
        allowed = origin
        webView.load(URLRequest(url: url))
    }

    private func route(_ url: URL?) -> Bool {
        if demo { return url?.absoluteString.lowercased() == "about:blank" }
        guard let allowed = allowed else { return false }
        switch NavigationPolicy.decide(url, allowed: allowed) {
        case .allow: return true
        case .openInBrowser:
            if let url = url, url.scheme?.lowercased() == "https" { UIApplication.shared.open(url) }
            return false
        case .block: return false
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(route(navigationAction.request.url) ? .allow : .cancel)
    }

    /// A link that wants a new window: never a new web view; an https address goes to Safari.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if !demo, let url = navigationAction.request.url, url.scheme?.lowercased() == "https" { UIApplication.shared.open(url) }
        return nil
    }
}

struct WebHost: UIViewRepresentable {
    let controller: WebController
    func makeUIView(context: Context) -> WKWebView { controller.webView }
    func updateUIView(_ uiView: WKWebView, context: Context) {}
}

struct WebScreen: View {
    @ObservedObject var model: AppModel
    @ObservedObject private var session = PagesSession.shared
    let screen: DemoPages.Screen
    @StateObject private var controller = WebController()

    private var title: String { screen.rawValue.capitalized }

    var body: some View {
        NavigationStack {
            content
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    if !model.isDemo && session.state == .ready {
                        ToolbarItem(placement: .topBarTrailing) { Button { Task { await reload() } } label: { Image(systemName: "arrow.clockwise") } }
                    }
                }
        }
        .task { if !model.isDemo { await session.signIn(model: model) } }
    }

    @ViewBuilder private var content: some View {
        if model.isDemo {
            WebHost(controller: controller)
                .task(id: model.changes.map(\.runId).joined() + model.changes.map { "\($0.canUndo)" }.joined()) {
                    controller.loadDemo(html: DemoPages.html(screen, changes: model.changes, status: model.demo?.summaryStatus ?? ""))
                }
        } else if session.state == .ready {
            WebHost(controller: controller).task { await reload(signIn: false) }
        } else if case .failed(let why) = session.state {
            Form {
                Section {
                    Text("Today, Changes and Status are pages from your Mac. They couldn't be opened just now.").font(.callout)
                    Text(why).font(.callout).foregroundStyle(.red)
                    Button("Try again") { Task { await session.signIn(model: model, force: true) } }
                }
                if model.offline != nil { Section { Text(model.offline ?? "").font(.caption) } }
            }
        } else {
            ProgressView("Opening the pages from your Mac…")
        }
    }

    /// Loads the page. The refresh button signs in again first, so a session the Mac has forgotten is replaced.
    private func reload(signIn: Bool = true) async {
        guard let base = model.base else { return }
        if signIn { await session.signIn(model: model, force: true) }
        guard session.state == .ready else { return }
        controller.load(base.appendingPathComponent(screen.rawValue))
    }
}
