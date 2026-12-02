import Foundation

/// "Offer to move to Applications" (design, "First run in the app", step 1). The offer is the person's choice; nothing moves
/// without a yes.
public enum MoveToApplications {
    public enum Decision: Equatable, Sendable {
        /// Already in `/Applications` or `~/Applications`, or the person said not to ask again (and the place still works).
        case none
        /// Offer a copy at `destination`. `mustMove` is true when the app can't install services from where it is
        /// (translocated or temporary), so "not now" leaves it blocked. `replacesExisting`: something is already there.
        /// `canRemoveOriginal`: the original is an ordinary file the app may put in the Trash afterwards.
        case offer(destination: String, replacesExisting: Bool, mustMove: Bool, canRemoveOriginal: Bool)
    }

    public static func isInApplications(bundlePath: String, userHome: String) -> Bool {
        let p = InstallLocation.normalize(bundlePath)
        for root in ["/applications", InstallLocation.normalize(userHome + "/Applications")] where p.hasPrefix(root + "/") { return true }
        return false
    }

    /// - Parameters:
    ///   - systemApplicationsWritable: the person may write to `/Applications` (an admin account usually may).
    ///   - declinedForever: the person chose "don't ask again" for a place that works. A blocked place is asked about anyway.
    ///   - exists: whether a path already exists (the destination).
    public static func decide(bundlePath: String, userHome: String, systemApplicationsWritable: Bool, declinedForever: Bool,
                              exists: (String) -> Bool) -> Decision {
        guard bundlePath.hasSuffix(".app") else { return .none }  // not a bundle (a test run, a debugger): nothing to move
        if isInApplications(bundlePath: bundlePath, userHome: userHome) { return .none }
        let location = InstallLocation.check(bundlePath: bundlePath)
        if location.isAllowed && declinedForever { return .none }
        let name = (bundlePath as NSString).lastPathComponent
        let folder = systemApplicationsWritable ? "/Applications" : userHome + "/Applications"
        let destination = folder + "/" + name
        return .offer(destination: destination, replacesExisting: exists(destination), mustMove: !location.isAllowed,
                      canRemoveOriginal: location.isAllowed)
    }
}
