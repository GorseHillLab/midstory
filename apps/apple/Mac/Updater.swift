import SwiftUI
import AppKit
import Sparkle
import MidstoryKit

/// The Mac app's updates (Sparkle 2). The updater starts only when the build carries a usable feed address and public key
/// (`UpdateSettings`); otherwise "Check for Updates…" is disabled with the reason as its tooltip and nothing else changes.
/// Sparkle itself is held to a signed feed, verifies the download before it extracts it, and asks before it installs
/// (see `MacInfo.plist`).
@MainActor
final class AppUpdater: ObservableObject {
    static let shared = AppUpdater()

    let settings: UpdateSettings
    private let controller: SPUStandardUpdaterController?
    @Published private(set) var canCheck = false
    private var observation: NSKeyValueObservation?

    private init() {
        #if DEBUG
        let debug = true
        #else
        let debug = false
        #endif
        let info = Bundle.main.infoDictionary
        settings = UpdateSettings.evaluate(feedURL: info?["SUFeedURL"] as? String, publicKey: info?["SUPublicEDKey"] as? String, debug: debug)
        switch settings {
        case .ready:
            let c = SPUStandardUpdaterController(startingUpdater: true, updaterDelegate: nil, userDriverDelegate: nil)
            controller = c
            observation = c.updater.observe(\.canCheckForUpdates, options: [.initial, .new]) { [weak self] updater, _ in
                let can = updater.canCheckForUpdates
                Task { @MainActor in self?.canCheck = can }
            }
            AppLog.log(.ui, "updates: the updater is on")
        case .off(let reason):
            controller = nil
            AppLog.log(.ui, "updates: the updater is off: \(reason)")
        }
    }

    var tooltip: String { settings.reason ?? "Look for a newer version of Midstory. It asks before it installs anything." }
    var enabled: Bool { controller != nil && canCheck }

    func checkForUpdates() {
        AppLog.log(.ui, "menu: Check for Updates… clicked")
        controller?.checkForUpdates(nil)
    }
}

struct CheckForUpdatesItem: View {
    @ObservedObject var updater: AppUpdater
    var body: some View {
        Button("Check for Updates…") { updater.checkForUpdates() }
            .disabled(!updater.enabled)
            .help(updater.tooltip)
    }
}
