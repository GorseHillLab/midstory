import SwiftUI
import AppKit
import MidstoryKit

struct MainView: View {
    @ObservedObject var model: AppModel
    @State private var showQR = false

    var body: some View {
        VStack(spacing: 0) {
            if let note = model.servicesNote, model.phase == .ready {
                ConsoleBanner(text: note, buttonTitle: "Open Setup") {
                    AppLog.log(.ui, "banner button: Open Setup clicked"); Task { await model.openSetupTab() }
                }
            }
            content
        }
        // The panel colour around the web view, so the console and the window frame meet without a seam.
        .background(Console.panel)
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
            ConsoleScreen(title: "Starting") {
                HStack(spacing: 10) {
                    ProgressView().controlSize(.small).colorScheme(.dark)
                    Text("Starting…").foregroundStyle(Color(ConsolePalette.screenHighlight))
                }
                .accessibilityElement(children: .combine)
                .accessibilityLabel("Starting")
            }
        case .chooseHome(let note):
            ConsoleScreen(title: "Home") {
                ConsoleDialog(title: "Where should Midstory keep its home?") {
                    if let note = note { Text(note).fontWeight(.bold).multilineTextAlignment(.center) }
                    Text("The home is a folder for Midstory's settings, records and undo history. It is not your notes folder. Make a new one, or choose one you already have.")
                        .multilineTextAlignment(.center)
                    HStack(spacing: 14) {
                        Button("Make a new home…") { Task { await model.chooseHome(existing: false) } }.buttonStyle(DOSButtonStyle(isDefault: true))
                        Button("Choose an existing home…") { Task { await model.chooseHome(existing: true) } }.buttonStyle(DOSButtonStyle())
                    }
                }
            }
        case .blocked(let why):
            Message(title: "Move Midstory to Applications", text: why)
        case .failed(let why):
            Message(title: "Midstory can't start", text: why)
        case .needsServices:
            ConsoleScreen(title: "Services") {
                ConsoleDialog(title: "Midstory's background services aren't running") {
                    if let done = model.removalNote {
                        Text(done).foregroundStyle(Color(ConsolePalette.dialogAccent)).multilineTextAlignment(.center)
                    }
                    Text("They keep the timer and the Lookout going when this window is closed. Installing them runs the same step as the Setup tab's button.")
                        .multilineTextAlignment(.center)
                    HStack(spacing: 14) {
                        Button("Install background services") { AppLog.log(.ui, "button: Install background services clicked"); Task { await model.installServices() } }
                            .buttonStyle(DOSButtonStyle(isDefault: true)).disabled(model.busy)
                        Button("Check again") { Task { await model.connect() } }.buttonStyle(DOSButtonStyle())
                    }
                }
            }
        case .settingUp, .ready:
            VStack(spacing: 0) {
                if model.phase == .settingUp, model.claudeFound == false {
                    ConsoleBanner(text: "Midstory didn't find the `claude` command. You can carry on with setup; install Claude Code (https://claude.com/claude-code) before the jobs run.")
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
        ConsoleScreen(title: "Notice") {
            ConsoleDialog(title: title) {
                Text(text).multilineTextAlignment(.center)
            }
        }
    }
}

struct QRSheet: View {
    @ObservedObject var model: AppModel
    @Binding var isPresented: Bool

    var body: some View {
        ConsoleScreen(title: "Pair a phone") {
            ConsoleDialog(title: "Pair a phone", maxWidth: 440) {
                switch model.qr {
                case .idle, .working:
                    ProgressView().controlSize(.small)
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
                            .font(Console.screen(13))
                    }
                case .paired(let name):
                    Text("A device just paired: \(name)").fontWeight(.bold)
                    Text("The code is cancelled. This closes by itself.").font(Console.screen(13))
                case .needsTailscale:
                    Text("Your phone can't reach this Mac yet, so there is no code to show. Set up Tailscale serve first, and add your Tailscale name to the Lookout's allowed hosts. The phone guide (docs/lookout-on-your-phone.md) has the steps.")
                        .multilineTextAlignment(.center)
                case .expired:
                    Text("That code ran out.")
                    Button("Make a new one") { model.beginQR() }.buttonStyle(DOSButtonStyle(isDefault: true))
                case .failed(let why):
                    Text(why).multilineTextAlignment(.center)
                }
                Button("Close") { isPresented = false }.keyboardShortcut(.cancelAction).buttonStyle(DOSButtonStyle())
            }
        }
        .frame(minWidth: 480, minHeight: 520)
        .onAppear { model.beginQR() }
        .onChange(of: model.closeQR) { _, close in if close { isPresented = false } }
    }
}

/// The Devices window: every paired device, with Forget. The app's own two are marked and have no Forget button.
struct DevicesView: View {
    @ObservedObject var model: AppModel

    var body: some View {
        ConsoleScreen(title: "Devices") {
            VStack(alignment: .leading, spacing: 8) {
                if let note = model.devicesNote {
                    Text(note).foregroundStyle(Color(ConsolePalette.screenAccent))
                }
                switch model.devices {
                case .loading:
                    ProgressView().controlSize(.small).colorScheme(.dark).frame(maxWidth: .infinity, maxHeight: .infinity)
                case .failed(let why):
                    Text(why).frame(maxWidth: .infinity, maxHeight: .infinity)
                case .rows(let rows):
                    if rows.isEmpty {
                        Text("No device is paired.").frame(maxWidth: .infinity, maxHeight: .infinity)
                    } else {
                        ScrollView {
                            ConsoleList {
                                ForEach(rows) { row in
                                    HStack {
                                        VStack(alignment: .leading, spacing: 2) {
                                            Text(row.name).fontWeight(.bold).foregroundStyle(Color(ConsolePalette.screenHighlight))
                                            Text("\(row.kind) · \(row.platform) · last seen \(row.lastSeen)").font(Console.screen(12))
                                        }
                                        .accessibilityElement(children: .combine)
                                        Spacer()
                                        if row.isOwn {
                                            Text("This app's own").font(Console.screen(12))
                                        } else {
                                            Button("Forget") { Task { await model.forget(row) } }.buttonStyle(DOSButtonStyle())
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
                    Button("Refresh") { Task { await model.loadDevices() } }.buttonStyle(DOSButtonStyle())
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
