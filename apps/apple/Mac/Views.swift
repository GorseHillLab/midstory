import SwiftUI
import AppKit
import MidstoryKit

struct MainView: View {
    @ObservedObject var model: AppModel
    @State private var showQR = false

    var body: some View {
        VStack(spacing: 0) {
            if let note = model.servicesNote, model.phase == .ready {
                OrganizerBanner(text: note, buttonTitle: "Open Setup") {
                    AppLog.log(.ui, "banner button: Open Setup clicked"); Task { await model.openSetupTab() }
                }
            }
            content
        }
        // The screen colour around the web view, so the page and the window frame meet without a seam.
        .background(Organizer.screen)
        .toolbar {
            // The toolbar draws its own button, so "Pair a phone…" stays a native toolbar button.
            ToolbarItem {
                Button("Pair a phone…") { AppLog.log(.ui, "toolbar: Pair a phone… clicked"); showQR = true }.disabled(!model.pairButtonEnabled)
            }
        }
        .sheet(isPresented: $showQR, onDismiss: { model.endQR() }) { QRSheet(model: model, isPresented: $showQR) }
    }

    @ViewBuilder private var content: some View {
        switch model.phase {
        case .starting:
            OrganizerScreen(title: "Starting") {
                HStack(spacing: 10) {
                    ProgressView().controlSize(.small).tint(Organizer.ink)
                    Text("Starting…").foregroundStyle(Organizer.ink)
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel("Starting")
            }
        case .chooseHome(let note):
            OrganizerScreen(title: "Home") {
                OrganizerCard(title: "Where should Midstory keep its home?") {
                    if let note = note { Text(note).font(Organizer.bodyBold(15)).multilineTextAlignment(.center) }
                    Text("The home is a folder for Midstory's settings, records and undo history. It is not your notes folder. Make a new one, or choose one you already have.")
                        .multilineTextAlignment(.center)
                    HStack(spacing: 14) {
                        Button("Make a new home…") { Task { await model.chooseHome(existing: false) } }.buttonStyle(OrganizerButtonStyle(filled: true))
                        Button("Choose an existing home…") { Task { await model.chooseHome(existing: true) } }.buttonStyle(OrganizerButtonStyle())
                    }
                }
            }
        case .blocked(let why):
            Message(title: "Move Midstory to Applications", text: why)
        case .failed(let why):
            Message(title: "Midstory can't start", text: why)
        case .needsServices:
            OrganizerScreen(title: "Services") {
                OrganizerCard(title: "Midstory's background services aren't running") {
                    if let done = model.removalNote {
                        Text(done).foregroundStyle(Organizer.ink2).multilineTextAlignment(.center)
                    }
                    Text("They keep the timer and the Lookout going when this window is closed. Installing them runs the same step as the Setup tab's button.")
                        .multilineTextAlignment(.center)
                    HStack(spacing: 14) {
                        Button("Install background services") { AppLog.log(.ui, "button: Install background services clicked"); Task { await model.installServices() } }
                            .buttonStyle(OrganizerButtonStyle(filled: true)).disabled(model.busy)
                        Button("Check again") { Task { await model.connect() } }.buttonStyle(OrganizerButtonStyle())
                    }
                }
            }
        case .settingUp, .ready:
            VStack(spacing: 0) {
                if model.phase == .settingUp, model.claudeFound == false {
                    OrganizerBanner(text: "Midstory didn't find the `claude` command. You can carry on with setup; install Claude Code (https://claude.com/claude-code) before the jobs run.")
                }
                LookoutWebView(controller: model.web)
            }
        }
    }
}

struct Message: View {
    let title: String
    let text: String
    var body: some View {
        OrganizerScreen(title: "Notice") {
            OrganizerCard(title: title) {
                Text(text).multilineTextAlignment(.center)
            }
        }
    }
}

struct QRSheet: View {
    @ObservedObject var model: AppModel
    @Binding var isPresented: Bool

    var body: some View {
        OrganizerScreen(title: "Pair a phone") {
            OrganizerCard(maxWidth: 440) {
                switch model.qr {
                case .idle, .working:
                    ProgressView().controlSize(.small).tint(Organizer.ink)
                case .code(let png, let expires):
                    if let image = NSImage(data: png) {
                        // A code needs dark on light to scan, so it sits on white inside a black frame, like a list on the screen.
                        Image(nsImage: image).interpolation(.none).resizable().frame(width: 240, height: 240)
                            .padding(10).background(Color.white)
                            .padding(6).background(Color.black)
                            .accessibilityLabel("Pairing code")
                    }
                    Text("Scan this in the Midstory app on your iPhone.")
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        Text("Works for \(max(0, Int(expires.timeIntervalSince(context.date)))) more seconds, once.")
                            .font(Organizer.body(13))
                    }
                case .paired(let name):
                    Text("A device just paired: \(name)").font(Organizer.bodyBold(15))
                    Text("The code is cancelled. This closes by itself.").font(Organizer.body(13))
                case .needsTailscale:
                    Text("Your phone can't reach this Mac yet, so there is no code to show. One step sets that up: Midstory puts the Lookout on your private Tailscale network, never the public internet, and only a phone you pair can use it.")
                        .multilineTextAlignment(.center)
                    Button("Set up Tailscale for my phone") { model.setUpTailscale() }
                        .buttonStyle(OrganizerButtonStyle(filled: true))
                        .accessibilityLabel("Set up Tailscale for my phone")
                        .accessibilityHint("Puts the Lookout on your private Tailscale network, then shows the pairing code")
                    Text("Or do it yourself: run tailscale serve --bg \(String(model.lookoutPort)), then add your Tailscale name to allowed_hosts in config.toml. The phone guide has the steps.")
                        .font(Organizer.body(13)).multilineTextAlignment(.center)
                case .settingUpTailscale:
                    ProgressView().controlSize(.small).tint(Organizer.ink)
                    Text("Setting up Tailscale…").accessibilityLabel("Setting up Tailscale, please wait")
                case .tailscaleStopped(let result):
                    Text(result.message).multilineTextAlignment(.center)
                    switch result.extra {
                    case .openTailscalePage(let url):
                        Button("Open Tailscale's page") { model.openTailscalePage(url) }
                            .buttonStyle(OrganizerButtonStyle(filled: true))
                            .accessibilityLabel("Open Tailscale's page to turn on HTTPS")
                    case .downloadTailscale:
                        Button("Get Tailscale") { model.openTailscalePage(TailscaleSetup.downloadURL) }
                            .buttonStyle(OrganizerButtonStyle(filled: true))
                            .accessibilityLabel("Open Tailscale's download page")
                    case .none:
                        EmptyView()
                    }
                    Button("Try again") { model.setUpTailscale() }.buttonStyle(OrganizerButtonStyle())
                case .expired:
                    Text("That code ran out.")
                    Button("Make a new one") { model.beginQR() }.buttonStyle(OrganizerButtonStyle(filled: true))
                case .failed(let why):
                    Text(why).multilineTextAlignment(.center)
                }
                Button("Close") { isPresented = false }.keyboardShortcut(.cancelAction).buttonStyle(OrganizerButtonStyle())
            }
        }
        .frame(minWidth: 480, idealWidth: 480, minHeight: 440, idealHeight: 440)
        .onAppear { model.beginQR() }
        .onChange(of: model.closeQR) { _, close in if close { isPresented = false } }
    }
}

/// The Devices window: every paired device, with Forget. The app's own two are marked and have no Forget button.
struct DevicesView: View {
    @ObservedObject var model: AppModel

    var body: some View {
        OrganizerScreen(title: "Devices") {
            VStack(alignment: .leading, spacing: 8) {
                if let note = model.devicesNote {
                    Text(note).foregroundStyle(Organizer.ink)
                }
                switch model.devices {
                case .loading:
                    ProgressView().controlSize(.small).tint(Organizer.ink).frame(maxWidth: .infinity, maxHeight: .infinity)
                case .failed(let why):
                    Text(why).frame(maxWidth: .infinity, maxHeight: .infinity)
                case .rows(let rows):
                    if rows.isEmpty {
                        Text("No device is paired.").frame(maxWidth: .infinity, maxHeight: .infinity)
                    } else {
                        ScrollView {
                            OrganizerList {
                                ForEach(rows) { row in
                                    HStack {
                                        VStack(alignment: .leading, spacing: 2) {
                                            Text(row.name).font(Organizer.bodyBold(14))
                                            Text("\(row.kind) · \(row.platform) · last seen \(row.lastSeen)").font(Organizer.body(13))
                                        }
                                        .accessibilityElement(children: .combine)
                                        Spacer()
                                        if row.isOwn {
                                            Text("This app's own").font(Organizer.body(13))
                                        } else {
                                            Button("Forget") { Task { await model.forget(row) } }.buttonStyle(OrganizerButtonStyle())
                                        }
                                    }
                                    .frame(minHeight: 44)
                                }
                            }
                        }
                    }
                }
                HStack {
                    Spacer()
                    Button("Refresh") { Task { await model.loadDevices() } }.buttonStyle(OrganizerButtonStyle())
                }
            }
            .padding(14)
        }
        .frame(minWidth: 520, minHeight: 360)
        .task { model.devicesNote = nil; await model.loadDevices() }
    }
}

struct MidstoryMenuItems: View {
    @ObservedObject var model: AppModel
    @Environment(\.openWindow) private var openWindow
    var body: some View {
        CheckForUpdatesItem(updater: AppUpdater.shared)
        Button("Devices…") { AppLog.log(.ui, "menu: Devices… clicked"); openWindow(id: "devices"); NSApp.activate(ignoringOtherApps: true) }.disabled(!model.devicesMenuEnabled)
        Button("Install the midstory command") { AppLog.log(.ui, "menu: Install the midstory command clicked"); model.installCommandLink() }
        Button("Remove background services") { AppLog.log(.ui, "menu: Remove background services clicked"); Task { await model.removeServices() } }
            .disabled(!model.removeServicesEnabled)
    }
}

struct MenuBarContent: View {
    @ObservedObject var model: AppModel
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        let status = model.menuStatus
        if status.enabled {
            Button(status.title) {
                AppLog.log(.ui, "menu: \(status.title) clicked: opening the window on the Waiting page")
                openWindow(id: "main")
                NSApp.activate(ignoringOtherApps: true)
                Task { await model.openWaitingPage() }
            }
        } else {
            Text(status.title)
        }
        if let note = model.servicesNote { Text(note) }
        if AppLog.devOn { Text("Dev mode on") }  // what the app writes is readable by the build; a signed release says so too
        Divider()
        Button("Open Midstory") {
            AppLog.log(.ui, "menu: Open Midstory clicked")
            openWindow(id: "main")
            NSApp.activate(ignoringOtherApps: true)
        }
        Divider()
        MidstoryMenuItems(model: model)
        Divider()
        Button("Quit Midstory") { NSApplication.shared.terminate(nil) }.keyboardShortcut("q")
    }
}
