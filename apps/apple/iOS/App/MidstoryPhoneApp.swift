import SwiftUI
import BackgroundTasks
import MidstoryKit

@main
struct MidstoryPhoneApp: App {
    static let refreshId = "org.midstory.Midstory.iphone.refresh"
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
