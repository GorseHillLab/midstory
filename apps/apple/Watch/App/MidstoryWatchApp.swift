import SwiftUI

@main
struct MidstoryWatchApp: App {
    @StateObject private var model = WatchModel.shared
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            WatchRootView(model: model)
        }
        .onChange(of: phase) { _, new in if new == .active { model.foreground() } }
    }
}
