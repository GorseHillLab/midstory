import SwiftUI
import AppKit
import MidstoryKit

struct MainView: View {
    @ObservedObject var model: AppModel
    @State private var showQR = false

    var body: some View {
        VStack(spacing: 0) {
            if let note = model.servicesNote, model.phase == .ready {
                HStack {
                    Text(note).font(.callout).lineLimit(2)
                    Spacer()
                    Button("Open Setup") { AppLog.log(.ui, "banner button: Open Setup clicked"); Task { await model.openSetupTab() } }
                }
                .padding(8)
                .background(Color.yellow.opacity(0.25))
            }
            content
        }
        .toolbar {
            ToolbarItem {
                Button("Pair a phone…") { AppLog.log(.ui, "toolbar: Pair a phone… clicked"); showQR = true }.disabled(!model.pairButtonEnabled)
            }
        }
        .sheet(isPresented: $showQR, onDismiss: { model.endQR() }) { QRSheet(model: model, isPresented: $showQR) }
    }

    @ViewBuilder private var content: some View {
        switch model.phase {
        case .starting:
            ProgressView("Starting…").frame(maxWidth: .infinity, maxHeight: .infinity)
        case .chooseHome(let note):
            VStack(spacing: 14) {
                Text("Where should Midstory keep its home?").font(.title2)
                if let note = note { Text(note).foregroundStyle(.orange) }
                Text("The home is a folder for Midstory's settings, records and undo history. It is not your notes folder. Make a new one, or choose one you already have.")
                    .multilineTextAlignment(.center).foregroundStyle(.secondary).frame(maxWidth: 460)
                HStack {
                    Button("Make a new home…") { Task { await model.chooseHome(existing: false) } }
                    Button("Choose an existing home…") { Task { await model.chooseHome(existing: true) } }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        case .blocked(let why):
            Message(title: "Move Midstory to Applications", text: why)
        case .failed(let why):
            Message(title: "Midstory can't start", text: why)
        case .needsServices:
            VStack(spacing: 12) {
                Text("Midstory's background services aren't running").font(.title2)
                if let done = model.removalNote { Text(done).foregroundStyle(.green).multilineTextAlignment(.center).frame(maxWidth: 460) }
                Text("They keep the timer and the Lookout going when this window is closed. Installing them runs the same step as the Setup tab's button.")
                    .multilineTextAlignment(.center).foregroundStyle(.secondary).frame(maxWidth: 460)
                HStack {
                    Button("Install background services") { AppLog.log(.ui, "button: Install background services clicked"); Task { await model.installServices() } }.disabled(model.busy)
                    Button("Check again") { Task { await model.connect() } }
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
        case .settingUp, .ready:
            VStack(spacing: 0) {
                if model.phase == .settingUp, model.claudeFound == false {
                    Text("Midstory didn't find the `claude` command. You can carry on with setup; install Claude Code (https://claude.com/claude-code) before the jobs run.")
                        .font(.callout).padding(8).frame(maxWidth: .infinity, alignment: .leading).background(Color.yellow.opacity(0.25))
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
        VStack(spacing: 10) {
            Text(title).font(.title2)
            Text(text).multilineTextAlignment(.center).foregroundStyle(.secondary).frame(maxWidth: 480)
        }
        .padding()
        .frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

struct QRSheet: View {
    @ObservedObject var model: AppModel
    @Binding var isPresented: Bool

    var body: some View {
        VStack(spacing: 12) {
            Text("Pair a phone").font(.title2)
            switch model.qr {
            case .idle, .working:
                ProgressView()
            case .code(let png, let expires):
                if let image = NSImage(data: png) {
                    Image(nsImage: image).interpolation(.none).resizable().frame(width: 240, height: 240)
                }
                Text("Scan this in the Midstory app on your iPhone.").font(.callout)
                TimelineView(.periodic(from: .now, by: 1)) { context in
                    Text("Works for \(max(0, Int(expires.timeIntervalSince(context.date)))) more seconds, once.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            case .paired(let name):
                Text("A device just paired: \(name)").font(.headline)
                Text("The code is cancelled. This closes by itself.").font(.caption).foregroundStyle(.secondary)
            case .needsTailscale:
                Text("Your phone can't reach this Mac yet, so there is no code to show. Set up Tailscale serve first, and add your Tailscale name to the Lookout's allowed hosts. The phone guide (docs/lookout-on-your-phone.md) has the steps.")
                    .multilineTextAlignment(.center).frame(maxWidth: 380)
            case .expired:
                Text("That code ran out.")
                Button("Make a new one") { model.beginQR() }
            case .failed(let why):
                Text(why).multilineTextAlignment(.center).frame(maxWidth: 380)
            }
            Button("Close") { isPresented = false }.keyboardShortcut(.cancelAction)
        }
        .padding(24)
        .frame(minWidth: 420)
        .onAppear { model.beginQR() }
        .onChange(of: model.closeQR) { _, close in if close { isPresented = false } }
    }
}

/// The Devices window: every paired device, with Forget. The app's own two are marked and have no Forget button.
struct DevicesView: View {
    @ObservedObject var model: AppModel

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let note = model.devicesNote { Text(note).font(.callout) }
            switch model.devices {
            case .loading:
                ProgressView().frame(maxWidth: .infinity, maxHeight: .infinity)
            case .failed(let why):
                Text(why).foregroundStyle(.secondary).frame(maxWidth: .infinity, maxHeight: .infinity)
            case .rows(let rows):
                if rows.isEmpty {
                    Text("No device is paired.").foregroundStyle(.secondary).frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    List(rows) { row in
                        HStack {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(row.name).font(.headline)
                                Text("\(row.kind) · \(row.platform) · last seen \(row.lastSeen)").font(.caption).foregroundStyle(.secondary)
                            }
                            Spacer()
                            if row.isOwn {
                                Text("This app's own").font(.caption).foregroundStyle(.secondary)
                            } else {
                                Button("Forget") { Task { await model.forget(row) } }
                            }
                        }
                    }
                }
            }
            HStack {
                Spacer()
                Button("Refresh") { Task { await model.loadDevices() } }
            }
        }
        .padding()
        .frame(minWidth: 480, minHeight: 320)
        .task { model.devicesNote = nil; await model.loadDevices() }
    }
}

struct MidstoryMenuItems: View {
    @ObservedObject var model: AppModel
    @Environment(\.openWindow) private var openWindow
    var body: some View {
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
