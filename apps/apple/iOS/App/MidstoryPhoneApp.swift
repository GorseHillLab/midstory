import SwiftUI
import BackgroundTasks
import MidstoryKit
import UIKit

/// The home-screen quick action (press and hold the icon, "Settings"): a way to Settings, and so to "Forget this Mac", that no page
/// can hide. Declared in Info.plist; handled here on a cold launch and while the app runs.
enum QuickAction {
    static let settings = "org.midstory.Midstory.iphone.settings"

    @MainActor static func handle(_ item: UIApplicationShortcutItem) -> Bool {
        guard item.type == settings else { return false }
        AppModel.shared.requestSettings()
        return true
    }
}

final class MidstoryAppDelegate: NSObject, UIApplicationDelegate {
    func application(_ application: UIApplication, configurationForConnecting connectingSceneSession: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {
        let config = UISceneConfiguration(name: nil, sessionRole: connectingSceneSession.role)
        config.delegateClass = MidstorySceneDelegate.self
        return config
    }
}

final class MidstorySceneDelegate: NSObject, UIWindowSceneDelegate {
    /// A cold launch from the quick action arrives in the connection options.
    func scene(_ scene: UIScene, willConnectTo session: UISceneSession, options: UIScene.ConnectionOptions) {
        if let item = options.shortcutItem { _ = QuickAction.handle(item) }
    }

    /// The app was already running.
    func windowScene(_ windowScene: UIWindowScene, performActionFor shortcutItem: UIApplicationShortcutItem,
                     completionHandler: @escaping (Bool) -> Void) {
        completionHandler(QuickAction.handle(shortcutItem))
    }
}

@main
struct MidstoryPhoneApp: App {
    static let refreshId = "org.midstory.Midstory.iphone.refresh"
    @UIApplicationDelegateAdaptor(MidstoryAppDelegate.self) private var appDelegate
    @StateObject private var model = AppModel.shared
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            RootView(model: model)
                .onOpenURL { model.open($0) }
        }
        .onChange(of: phase) { _, new in
            switch new {
            case .active:
                model.recheckOutbox()
                Task { await model.forgetProof(); await model.refresh(); await model.retryNow() }
            case .background:
                Self.scheduleRefresh()
            default:
                break
            }
        }
        // The system gives the app a little time now and then: update the badge, notify about a new blocking question, retry the outbox.
        .backgroundTask(.appRefresh(Self.refreshId)) {
            await AppModel.shared.backgroundRefresh()
            await MainActor.run { Self.scheduleRefresh() }
        }
        // A background upload finished while the app was not running: reconnect to the session so its results are delivered.
        .backgroundTask(.urlSession(BackgroundUploader.identifier)) {
            BackgroundUploader.shared.reconnect()
        }
    }

    static func scheduleRefresh() {
        guard !LaunchOptions.demo else { return }
        let request = BGAppRefreshTaskRequest(identifier: refreshId)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
        try? BGTaskScheduler.shared.submit(request) // the Simulator refuses this; a phone accepts it
    }
}
