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
            title = "\(waiting) waiting — \(statusLine)"
            enabled = true
            action = .openWaiting
        } else {
            title = statusLine
            enabled = false
            action = .none
        }
    }
}

/// The Lookout's Waiting page is its front page.
public enum LookoutPages {
    public static let waitingPath = "/"
}
