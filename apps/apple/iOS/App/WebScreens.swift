import SwiftUI
import WebKit
import UIKit
import MidstoryKit

/// A `WKWebView` limited to the exact origin of the paired Lookout (`NavigationPolicy`): another host, another port or a user name in a
/// link goes to Safari instead, and `file:`, `javascript:` and the like go nowhere. The app's bearer token is never in it. The pages know
/// a browser by a cookie of its own (a `browser`-kind device, paired from a second link), which only the Lookout can set and which the app
/// never reads. In demo mode the view loads local pages made from invented data and can go nowhere else.
@MainActor
final class WebController: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate {
    let webView: WKWebView
    private var allowed: Origin?
    private var demo = false
    private var pairing = false
    var onPaired: (() -> Void)?

    override init() {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = AppModel.shared.isDemo ? .nonPersistent() : .default()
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

    /// Loads a page of the Lookout. `isPairing` is true for the `/pair/<code>` page: after its button is pressed the Lookout
    /// sends the web view to `/`, which tells the app the pages are paired.
    func load(_ url: URL, isPairing: Bool = false) {
        demo = false
        guard let origin = Origin(url), NavigationPolicy.decide(url, allowed: origin) == .allow else { return }
        allowed = origin
        pairing = isPairing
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

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if pairing, let url = webView.url, url.path == "/" || url.path.isEmpty {
            pairing = false
            onPaired?()
        }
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
    let screen: DemoPages.Screen
    @StateObject private var controller = WebController()
    @State private var pasted = ""
    @State private var problem: String?
    @State private var showingPairPage = false

    private var title: String { screen.rawValue.capitalized }

    var body: some View {
        NavigationStack {
            content
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    if !model.isDemo && model.pagesPaired {
                        ToolbarItem(placement: .topBarTrailing) { Button { reload() } label: { Image(systemName: "arrow.clockwise") } }
                    }
                }
        }
        .task { controller.onPaired = { model.pagesPaired(true); reload() } }
    }

    @ViewBuilder private var content: some View {
        if model.isDemo {
            WebHost(controller: controller)
                .task(id: model.changes.map(\.runId).joined() + model.changes.map { "\($0.canUndo)" }.joined()) {
                    controller.loadDemo(html: DemoPages.html(screen, changes: model.changes, status: model.demo?.summaryStatus ?? ""))
                }
        } else if model.pagesPaired {
            WebHost(controller: controller).task { reload() }
        } else if showingPairPage {
            WebHost(controller: controller)
        } else {
            Form {
                Section {
                    Text("Today, Changes and Status are pages from your Mac. To show them here, this phone's page view needs its own pairing, one more link, made on your Mac with:")
                        .font(.callout)
                    Text("midstory lookout pair").font(.system(.callout, design: .monospaced))
                    Text("The link opens your Mac's pairing page here. Press its “Pair this device” button.").font(.callout)
                }
                Section("Paste the link") {
                    TextField("https://…/pair/…", text: $pasted, axis: .vertical)
                        .textInputAutocapitalization(.never).autocorrectionDisabled().lineLimit(1...4)
                    Button("Paste from the clipboard") { pasted = UIPasteboard.general.string ?? pasted }
                    Button("Open the pairing page") { openPairPage() }.disabled(pasted.isEmpty)
                }
                if let problem = problem { Section { Text(problem).foregroundStyle(.red) } }
                if model.offline != nil { Section { Text(model.offline ?? "").font(.caption) } }
            }
        }
    }

    private func openPairPage() {
        guard let base = model.base else { return }
        do {
            let url = try PhonePairing.pagesPairURL(pasted, pairedBase: base)
            problem = nil
            showingPairPage = true
            controller.load(url, isPairing: true)
        } catch {
            problem = "That link isn't for the Mac this phone is paired with."
        }
    }

    private func reload() {
        guard let base = model.base else { return }
        controller.load(base.appendingPathComponent(screen.rawValue))
    }
}
