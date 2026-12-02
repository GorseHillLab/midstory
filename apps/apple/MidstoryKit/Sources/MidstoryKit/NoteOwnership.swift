import Foundation

/// Which Mac a note belongs to, when the phone can't simply say "the one paired now" (a note from the watch, and notes kept from
/// before the phone recorded a Mac). Kept here so `swift test` covers it.
public enum NoteOwnership {
    /// A note from the watch is for the Mac paired now only if it was made at or after that pairing. A note made earlier (for a
    /// Mac that was paired then, or for none) is held, never stamped with the new Mac. With no pairing time saved (a phone paired
    /// before the time was kept), the note is taken as made for the Mac paired now.
    public static func madeForCurrentMac(made: Date, pairedAt: Date?) -> Bool {
        guard let pairedAt = pairedAt else { return true }
        return made >= pairedAt
    }

    /// Old notes are stamped with the Mac paired at the first launch of the version that records a Mac, and never again: a note
    /// without a Mac later is held until the person sends it.
    public static func shouldStampLegacy(alreadyDone: Bool) -> Bool { !alreadyDone }
}
