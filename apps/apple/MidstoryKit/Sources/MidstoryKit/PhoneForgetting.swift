import Foundation

/// How long a background upload may run before the system gives up on it (15 minutes). A task that can't finish in that time fails
/// back into the outbox, whose next run checks the server's proof before anything is sent again. The system's default is 7 days of
/// retries that carry the token with no new proof (design, "Defaults the maintainer may change").
public enum UploadPolicy {
    public static let resourceTimeout: TimeInterval = 15 * 60
}

/// What "Forget this Mac" does outside the package: each step is a real call in the app and a recorded call in a test.
public protocol PhoneEffects: AnyObject {
    /// Stops every upload task the background session still holds (each one carries the token in a header).
    func cancelUploads() async
    func deleteToken(forAccount account: String)
    /// Clears the phone's web view of everything it stored (the cookie that pairs it as a browser lasts ten years, and isn't tied to
    /// this device). The web view only ever loads the paired Mac, so nothing else is lost.
    func clearWebData() async
}

/// "Forget this Mac": the order matters. Uploads are cancelled before the token goes, so no task is left carrying it.
public enum PhoneForgetting {
    public static func forget(base: URL?, effects: PhoneEffects) async {
        await effects.cancelUploads()
        if let base = base { effects.deleteToken(forAccount: PhonePairing.account(for: base)) }
        await effects.clearWebData()
    }
}

extension PhoneForgetting {
    /// A new pairing succeeded: the old Mac's uploads stop and its token is deleted. Nothing happens when it is the same Mac (the
    /// keychain account is the same, so the token just stored would go).
    public static func replace(old: URL?, with new: URL, effects: PhoneEffects) async {
        guard let old = old, PhonePairing.account(for: old) != PhonePairing.account(for: new) else { return }
        await forget(base: old, effects: effects)
    }
}
