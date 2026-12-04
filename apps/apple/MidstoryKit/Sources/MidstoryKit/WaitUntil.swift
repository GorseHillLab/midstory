import Foundation

/// Waiting for something that takes a moment to come up, such as the Lookout just after its background service was installed or
/// restarted on a new build: one try at once, then one every `every` seconds until it says yes or `timeout` seconds have passed.
public enum WaitUntil {
    public static func ready(
        timeout: TimeInterval,
        every: TimeInterval = 0.5,
        sleep: (TimeInterval) async -> Void = { try? await Task.sleep(nanoseconds: UInt64($0 * 1_000_000_000)) },
        _ check: () async -> Bool
    ) async -> Bool {
        var waited: TimeInterval = 0
        while true {
            if await check() { return true }
            if waited >= timeout || Task.isCancelled { return false }
            await sleep(every)
            waited += every
        }
    }
}
