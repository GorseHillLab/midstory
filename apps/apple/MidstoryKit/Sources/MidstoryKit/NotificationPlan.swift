import Foundation

/// When the Mac app posts a local notification (design, section 4): when the number of blocking questions goes up, or, with none
/// blocking, when the status first says something needs a look. A question that doesn't hold a job up raises the menu bar's
/// count but posts no banner. The text carries a count, never a title or a note's text.
public enum NotificationPlan {
    public struct Note: Equatable, Sendable {
        public let id: String
        public let body: String
    }

    public static func decide(previousBlocking: Int, blocking: Int, allWell: Bool, statusFirstLine: String, lastAlert: String) -> Note? {
        if blocking > previousBlocking {
            return Note(id: "blocking", body: blocking == 1 ? "1 question is waiting for you." : "\(blocking) questions are waiting for you.")
        }
        if blocking == 0, !allWell, statusFirstLine != lastAlert {
            return Note(id: "status", body: "Midstory needs a look. Open the app.")
        }
        return nil
    }

    /// Whether macOS will show what is posted: authorised or provisional. Anything else is logged, and nothing is posted.
    public static func canShow(authorized: Bool, alertsOn: Bool) -> Bool { authorized && alertsOn }
}
