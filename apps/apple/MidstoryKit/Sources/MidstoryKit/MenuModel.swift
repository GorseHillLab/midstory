import Foundation

/// What the menu bar's first line says and whether it can be chosen. With questions waiting the line is a button that opens the
/// window on the Waiting page; with none it is plain text (nothing to open).
public struct MenuStatusItem: Equatable, Sendable {
    public enum Action: Equatable, Sendable { case none, openWaiting }
    public let title: String
    public let enabled: Bool
    public let action: Action

    public init(waiting: Int, statusLine: String) {
        if waiting > 0 {
            // The status line already says "2 waiting" then; say it once.
            let count = "\(waiting) waiting"
            title = statusLine.isEmpty || statusLine == count ? count : "\(count) — \(statusLine)"
            enabled = true
            action = .openWaiting
        } else {
            title = statusLine
            enabled = false
            action = .none
        }
    }

    /// The menu bar item's name for VoiceOver: the app's name, and how many questions wait.
    public static func menuBarLabel(waiting: Int) -> String {
        waiting > 0 ? "Midstory, \(waiting) waiting" : "Midstory"
    }
}

/// The Lookout's Waiting page is its front page.
public enum LookoutPages {
    public static let waitingPath = "/"
}
