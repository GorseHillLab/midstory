import SwiftUI
import WebKit
import AppKit
import MidstoryKit

/// The window: a `WKWebView` on the Lookout's pages, in a non-persistent data store, limited to one exact origin
/// (`NavigationPolicy`). Anything else goes to the default browser (http and https) or nowhere (every other scheme).
/// It carries only the window's own browser-kind cookie (`BrowserCookie`); the app's bearer token is never given to it.
@MainActor
final class WebController: NSObject, WKNavigationDelegate, WKUIDelegate {
    let webView: WKWebView
    private(set) var allowed: Origin?

    override init() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        webView = WKWebView(frame: .zero, configuration: config)
        super.init()
        webView.navigationDelegate = self
        webView.uiDelegate = self
    }

    /// Loads `url` (which must be inside `origin`), after setting the window's cookie if there is one.
    func show(_ url: URL, origin: Origin, cookie: HTTPCookie?) async {
        allowed = origin
        if let cookie = cookie { await webView.configuration.websiteDataStore.httpCookieStore.setCookie(cookie) }
        guard NavigationPolicy.decide(url, allowed: origin) == .allow else { return }
        webView.load(URLRequest(url: url))
    }

    func clear() {
        allowed = nil
        webView.loadHTMLString("", baseURL: nil)
    }

    private func route(_ url: URL?) -> Bool {
        guard let allowed = allowed else { return false }
        switch NavigationPolicy.decide(url, allowed: allowed) {
        case .allow: return true
        case .openInBrowser:
            if let url = url { NSWorkspace.shared.open(url) }
            return false
        case .block: return false
        }
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        decisionHandler(route(navigationAction.request.url) ? .allow : .cancel)
    }

    /// A link that wants a new window (`target="_blank"`): never a new web view; http(s) goes to the default browser.
    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url, let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" {
            NSWorkspace.shared.open(url)
        }
        return nil
    }
}

struct LookoutWebView: NSViewRepresentable {
    let controller: WebController
    func makeNSView(context: Context) -> WKWebView { controller.webView }
    func updateNSView(_ nsView: WKWebView, context: Context) {}
}
