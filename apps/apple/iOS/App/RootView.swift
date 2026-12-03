import SwiftUI
import MidstoryKit

/// The app: the Lookout's console in one web view with its page keys at the top and nothing at the bottom. The recorder and Settings
/// open as sheets (the page's RECORD and SETTINGS keys, or the app's own strip until the page has them).
struct RootView: View {
    @ObservedObject var model: AppModel
    /// The Lookout path to load next (a launch option or a `midstory://` link).
    @State private var path: String? = ConsoleNavigation.path(forLaunchScreen: LaunchOptions.screen) ?? "/"
    @State private var showSettings = LaunchOptions.screen == "settings"
    @State private var showRecord = LaunchOptions.screen == "notes"
    @State private var showPair = LaunchOptions.screen == "pair"

    var body: some View {
        Group {
            if model.mode == .unpaired {
                WelcomeView(model: model, showPair: $showPair)
            } else {
                ConsoleView(model: model, path: $path) { piece in
                    switch piece {
                    case .record: showRecord = true
                    case .settings: showSettings = true
                    }
                }
                .sheet(isPresented: $showRecord) { NotesView(model: model, onDone: { showRecord = false }) }
                .sheet(isPresented: $showSettings) { SettingsView(model: model, isPresented: $showSettings, showPair: $showPair) }
            }
        }
        .sheet(isPresented: $showPair) { PairView(model: model, isPresented: $showPair) }
        .alert("Midstory", isPresented: Binding(get: { model.message != nil }, set: { if !$0 { model.message = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(model.message ?? "") }
        .onChange(of: model.pendingLink) { _, link in handle(link) }
        .onChange(of: model.mode) { _, mode in
            if mode != .unpaired, path == nil { path = "/" } // a new console view loads the front page
            handle(model.pendingLink)
        }
    }

    /// `midstory://asks/<id>` loads `/?ask=<id>`; `midstory://` loads `/`.
    private func handle(_ link: AppLink?) {
        guard let link = link, model.mode != .unpaired else { return }
        path = ConsoleNavigation.path(for: link)
        showRecord = false
        showSettings = false
        model.pendingLink = nil
    }
}

struct WelcomeView: View {
    @ObservedObject var model: AppModel
    @Binding var showPair: Bool

    var body: some View {
        OrganizerScreen(title: "Midstory") {
            OrganizerCard(title: "Welcome") {
                Text("Answer your questions and add notes from your phone.")
                Text("Midstory runs on your own Mac; this app only talks to it, over Tailscale.")
            }
            Button("PAIR WITH YOUR MAC") { showPair = true }
                .buttonStyle(OrganizerButtonStyle(filled: true, minHeight: 58, fillsWidth: true))
            Button("TRY THE DEMO (NO MAC NEEDED)") { model.enterDemo() }
                .buttonStyle(OrganizerButtonStyle(minHeight: 58, fillsWidth: true))
            Spacer(minLength: 0)
        }
    }
}
