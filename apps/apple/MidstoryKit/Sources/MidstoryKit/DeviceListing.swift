import Foundation

/// One row of the Mac app's Devices window.
public struct DeviceRow: Equatable, Identifiable, Sendable {
    public let id: String
    public let name: String
    public let kind: String
    public let platform: String
    public let lastSeen: String
    /// One of the app's own two devices (its API login and its window's login). Forgetting either would break the app.
    public let isOwn: Bool
    public var canForget: Bool { !isOwn }

    /// The sentence the confirmation names the device in.
    public var forgetQuestion: String { "Forget “\(name)”?" }
    public var forgetDetail: String {
        "“\(name)” (\(kind), \(platform)) will be unpaired at once and can no longer open the Lookout. It can be paired again with a new code."
    }
}

public enum DeviceListing {
    /// The ids of the app's own devices, from the two tokens it holds in the keychain.
    public static func ownIds(appToken: String?, windowToken: String?) -> Set<String> {
        Set([appToken, windowToken].compactMap { $0 }.map { Proof.deviceId(token: $0) })
    }

    public static func rows(_ devices: [DeviceRecord], ownIds: Set<String>, now: Date = Date()) -> [DeviceRow] {
        devices.map {
            DeviceRow(id: $0.id, name: $0.name.isEmpty ? $0.label : $0.name, kind: $0.kind, platform: $0.platform,
                      lastSeen: lastSeenText($0.lastSeen, now: now), isOwn: ownIds.contains($0.id))
        }
    }

    /// "5 minutes ago"; the kernel's own text when it can't be read.
    public static func lastSeenText(_ iso: String, now: Date) -> String {
        guard let date = ISO8601DateFormatter().date(from: iso) else { return iso.isEmpty ? "never" : iso }
        let s = Int(now.timeIntervalSince(date))
        if s < 60 { return "just now" }
        func n(_ v: Int, _ unit: String) -> String { "\(v) \(unit)\(v == 1 ? "" : "s") ago" }
        if s < 3600 { return n(s / 60, "minute") }
        if s < 86400 { return n(s / 3600, "hour") }
        return n(s / 86400, "day")
    }

    /// Whether the app may run `lookout forget <id>`: the id is on the list, and it is not one of the app's own.
    public static func mayForget(id: String, devices: [DeviceRecord], ownIds: Set<String>) -> Bool {
        devices.contains { $0.id == id } && !ownIds.contains(id)
    }
}

public enum PairingWatch {
    /// The device a phone's scan just made: a new `app` device that wasn't in `before` and isn't the app's own.
    public static func newPhone(before: [DeviceRecord], after: [DeviceRecord], ownIds: Set<String>) -> DeviceRecord? {
        CLIOutput.newDevices(before: before, after: after).first { $0.kind == "app" && !ownIds.contains($0.id) }
    }
}
