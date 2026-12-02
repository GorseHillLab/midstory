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
                    Button("Open Setup") { Task { await model.openSetupTab() } }
                }
                .padding(8)
                .background(Color.yellow.opacity(0.25))
            }
            if let who = model.justPaired {
                Text("A device just paired: \(who)").font(.callout).padding(6).frame(maxWidth: .infinity).background(Color.green.opacity(0.2))
            }
            content
        }
        .toolbar {
            ToolbarItem {
                Button("Pair a phone…") { showQR = true }.disabled(model.phase != .ready)
            }
        }
        .sheet(isPresented: $showQR, onDismiss: { model.endQR() }) { QRSheet(model: model, isPresented: $showQR) }
    }

    @ViewBuilder private var content: some View {
        switch model.phase {
        case .starting:
            ProgressView("Starting…").frame(maxWidth: .infinity, maxHeight: .infinity)
        case .blocked(let why):
            Message(title: "Move Midstory to Applications", text: why)
        case .failed(let why):
            Message(title: "Midstory can't start", text: why)
        case .needsServices:
            VStack(spacing: 12) {
                Text("Midstory's background services aren't running").font(.title2)
                Text("They keep the timer and the Lookout going when this window is closed. Installing them runs the same step as the Setup tab's button.")
                    .multilineTextAlignment(.center).foregroundStyle(.secondary).frame(maxWidth: 460)
                HStack {
                    Button("Install background services") { Task { await model.installServices() } }.disabled(model.busy)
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
    }
}

struct MidstoryMenuItems: View {
    @ObservedObject var model: AppModel
    var body: some View {
        Button("Install the midstory command") { model.installCommandLink() }
        Button("Remove background services") { Task { await model.removeServices() } }
    }
}

struct MenuBarContent: View {
    @ObservedObject var model: AppModel
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Text(model.waiting > 0 ? "\(model.waiting) waiting — \(model.statusLine)" : model.statusLine)
        if let note = model.servicesNote { Text(note) }
        Divider()
        Button("Open Midstory") {
            openWindow(id: "main")
            NSApp.activate(ignoringOtherApps: true)
        }
        Divider()
        MidstoryMenuItems(model: model)
        Divider()
        Button("Quit Midstory") { NSApplication.shared.terminate(nil) }.keyboardShortcut("q")
    }
}
