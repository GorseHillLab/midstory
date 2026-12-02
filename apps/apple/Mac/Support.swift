import AppKit
import UserNotifications
import MidstoryKit

enum Dialogs {
    @MainActor
    static func show(_ title: String, _ detail: String) {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = detail
        a.addButton(withTitle: "OK")
        _ = runLogged(a)
    }

    @MainActor
    static func confirm(_ title: String, detail: String, ok: String) -> Bool {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = detail
        a.addButton(withTitle: ok)
        a.addButton(withTitle: "Cancel")
        return runLogged(a) == .alertFirstButtonReturn
    }
}

/// Local notifications (UserNotifications). They carry a count, never a title or a note's text, and they need no Apple push.
/// A banner opens the app; nothing is answered from a banner (an apply ask needs its diff seen first).
@MainActor
final class Notifier: NSObject, UNUserNotificationCenterDelegate {
    static let shared = Notifier()
    private var center: UNUserNotificationCenter? {
        Bundle.main.bundleIdentifier == nil ? nil : UNUserNotificationCenter.current()
    }

    func requestPermission() async {
        guard let center = center else { AppLog.log(.ui, "notifications: no bundle identifier, so none can be posted", error: true); return }
        center.delegate = self
        do {
            let granted = try await center.requestAuthorization(options: [.alert, .sound])
            AppLog.log(.ui, "notifications: macOS \(granted ? "allowed" : "did not allow") alerts and sounds")
        } catch {
            AppLog.log(.ui, "notifications: asking macOS failed: \(error.localizedDescription)", error: true)
        }
        let s = await center.notificationSettings()
        AppLog.log(.ui, "notifications: authorization \(Self.describe(s.authorizationStatus)), alerts \(Self.describe(s.alertSetting)), sounds \(Self.describe(s.soundSetting))")
    }

    private static func describe(_ status: UNAuthorizationStatus) -> String {
        switch status {
        case .notDetermined: return "not asked yet"
        case .denied: return "denied"
        case .authorized: return "allowed"
        case .provisional: return "provisional"
        case .ephemeral: return "ephemeral"
        @unknown default: return "unknown"
        }
    }

    private static func describe(_ setting: UNNotificationSetting) -> String {
        switch setting {
        case .notSupported: return "not supported"
        case .disabled: return "off"
        case .enabled: return "on"
        @unknown default: return "unknown"
        }
    }

    func post(title: String, body: String, id: String) async {
        guard let center = center else { return }
        let content = UNMutableNotificationContent()
        content.title = title
        content.body = body
        let settings = await center.notificationSettings()
        let authorized = settings.authorizationStatus == .authorized || settings.authorizationStatus == .provisional
        guard NotificationPlan.canShow(authorized: authorized, alertsOn: settings.alertSetting == .enabled) else {
            AppLog.log(.ui, "notification (\(id)) NOT posted: macOS authorization is \(Self.describe(settings.authorizationStatus)), alerts \(Self.describe(settings.alertSetting)); the menu bar count still shows", error: true)
            return
        }
        do {
            try await center.add(UNNotificationRequest(identifier: id, content: content, trigger: nil))
            AppLog.log(.ui, "notification posted (\(id)): \(title) | \(body); macOS authorization is \(Self.describe(settings.authorizationStatus)), alerts \(Self.describe(settings.alertSetting))")
        } catch {
            AppLog.log(.ui, "notification (\(id)) was not posted: \(error.localizedDescription)", error: true)
        }
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse) async {
        AppLog.log(.ui, "notification clicked: opening the window")
        await MainActor.run { Self.showWindow() }
    }

    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions {
        [.banner, .sound]
    }

    static func showWindow() {
        NSApp.activate(ignoringOtherApps: true)
        NSApp.windows.first { $0.canBecomeMain }?.makeKeyAndOrderFront(nil)
    }
}
