import SwiftUI
import MidstoryKit

/// The app: the Lookout's pages in one web view, with their strip of four buttons at the bottom. The recorder and Settings open as
/// sheets (the Record and Settings rows on More, or the app's own strip until the page has one).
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
        .onChange(of: model.settingsRequests) { _, _ in openSettingsFromQuickAction() }
        .onAppear { if model.settingsRequests > 0 { openSettingsFromQuickAction() } } // a cold launch sets it before this view exists
        .onChange(of: model.mode) { _, mode in
            if mode != .unpaired, path == nil { path = "/" } // a new console view loads the front page
            handle(model.pendingLink)
        }
    }

    /// The home-screen "Settings" action: Settings when paired or in the demo, the first screen (where pairing is) when not.
    private func openSettingsFromQuickAction() {
        showRecord = false
        if model.mode == .unpaired { showSettings = false; return }
        showPair = false
        showSettings = true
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
            Button("Pair with your Mac") { showPair = true }
                .buttonStyle(OrganizerButtonStyle(filled: true, minHeight: 58, fillsWidth: true))
            Button("Try the demo (no Mac needed)") { model.enterDemo() }
                .buttonStyle(OrganizerButtonStyle(minHeight: 58, fillsWidth: true))
            Spacer(minLength: 0)
        }
    }
}
