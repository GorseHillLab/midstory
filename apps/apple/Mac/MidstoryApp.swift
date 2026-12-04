import SwiftUI
import AppKit

final class AppDelegate: NSObject, NSApplicationDelegate {
    /// Set by `MidstoryApp` so the delegate can reach the model when the app quits or the Mac wakes.
    @MainActor static var model: AppModel?

    func applicationWillTerminate(_ notification: Notification) {
        AppLog.log(.ui, "quit")
        MainActor.assumeIsolated { AppDelegate.model?.revokeOnQuit() }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didWakeNotification, object: nil, queue: .main) { _ in
            AppLog.log(.ui, "the Mac woke: refreshing the count")
            Task { @MainActor in await AppDelegate.model?.refreshSummary(notify: true) }
        }
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }
}

@main
struct MidstoryApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var model = AppModel()

    init() { AppLog.start(); Organizer.registerFonts() }

    var body: some Scene {
        Window("Midstory", id: "main") {
            MainView(model: model)
                .frame(minWidth: 760, minHeight: 560)
                .task {
                    AppDelegate.model = model
                    await model.start()
                }
        }
        .commands {
            CommandGroup(after: .appSettings) { MidstoryMenuItems(model: model) }
        }

        Window("Devices", id: "devices") {
            DevicesView(model: model)
        }
        .commandsRemoved()  // "Devices…" in the Midstory menu is the one way in, and it is off until the services run

        MenuBarExtra {
            MenuBarContent(model: model)
        } label: {
            Group {
                if model.waiting > 0 {
                    Label("\(model.waiting)", systemImage: "tray.full")
                } else {
                    Image(systemName: "tray")
                }
            }
            .accessibilityLabel(model.menuBarLabel)
        }
    }
}
