import SwiftUI
import MidstoryKit

enum PhoneTab: String, Hashable { case waiting, notes, today, changes, status }

struct RootView: View {
    @ObservedObject var model: AppModel
    @State private var tab: PhoneTab = PhoneTab(rawValue: LaunchOptions.screen ?? "") ?? .waiting
    @State private var path: [String] = []
    @State private var showSettings = LaunchOptions.screen == "settings"
    @State private var showPair = LaunchOptions.screen == "pair"

    var body: some View {
        Group {
            if model.mode == .unpaired {
                WelcomeView(model: model, showPair: $showPair)
            } else {
                tabs
            }
        }
        .sheet(isPresented: $showPair) { PairView(model: model, isPresented: $showPair) }
        .alert("Midstory", isPresented: Binding(get: { model.message != nil }, set: { if !$0 { model.message = nil } })) {
            Button("OK", role: .cancel) {}
        } message: { Text(model.message ?? "") }
        .task { if LaunchOptions.screen == "ask" { path = [DemoLookout.applyId] } }
        .onChange(of: model.pendingLink) { _, link in handle(link) }
        .onChange(of: model.mode) { _, _ in handle(model.pendingLink) }
    }

    private var tabs: some View {
        TabView(selection: $tab) {
            WaitingView(model: model, path: $path, showSettings: $showSettings)
                .tabItem { Label("Waiting", systemImage: "tray") }
                .badge(model.summary?.waiting ?? 0)
                .tag(PhoneTab.waiting)
            NotesView(model: model)
                .tabItem { Label("Note", systemImage: "mic") }
                .tag(PhoneTab.notes)
            WebScreen(model: model, screen: .today)
                .tabItem { Label("Today", systemImage: "sun.max") }
                .tag(PhoneTab.today)
            WebScreen(model: model, screen: .changes)
                .tabItem { Label("Changes", systemImage: "clock.arrow.circlepath") }
                .tag(PhoneTab.changes)
            WebScreen(model: model, screen: .status)
                .tabItem { Label("Status", systemImage: "waveform.path.ecg") }
                .tag(PhoneTab.status)
        }
        .sheet(isPresented: $showSettings) { SettingsView(model: model, isPresented: $showSettings, showPair: $showPair) }
        .task { await model.refresh() }
    }

    /// `midstory://asks/<id>` opens that question; `midstory://` opens the waiting list. A link for a question that is gone opens the list.
    private func handle(_ link: AppLink?) {
        guard let link = link, model.mode != .unpaired else { return }
        tab = .waiting
        switch link {
        case .waitingList: path = []
        case .ask(let id):
            Task {
                await model.refresh()
                path = model.ask(id) != nil ? [id] : []
            }
        }
        model.pendingLink = nil
    }
}

struct WelcomeView: View {
    @ObservedObject var model: AppModel
    @Binding var showPair: Bool

    var body: some View {
        VStack(spacing: 18) {
            Spacer()
            Image(systemName: "tray.full").font(.system(size: 56)).foregroundStyle(.tint)
            Text("Midstory").font(.largeTitle.bold())
            Text("Answer your questions and add notes from your phone. Midstory runs on your own Mac; this app only talks to it, over Tailscale.")
                .multilineTextAlignment(.center).foregroundStyle(.secondary)
            Button { showPair = true } label: { Text("Pair with your Mac").frame(maxWidth: .infinity) }
                .buttonStyle(.borderedProminent).controlSize(.large)
            Button { model.enterDemo() } label: { Text("Try the demo (no Mac needed)").frame(maxWidth: .infinity) }
                .buttonStyle(.bordered).controlSize(.large)
            Spacer()
        }
        .padding(28)
    }
}
