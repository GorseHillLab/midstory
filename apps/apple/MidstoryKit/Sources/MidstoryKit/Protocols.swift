import Foundation

/// The keychain lives in the app targets; the package only knows this shape.
/// Service is `midstory.lookout`, account is the Lookout's base address (design, section 2).
public protocol TokenStore: Sendable {
    func token(forAccount account: String) throws -> String?
    func saveToken(_ token: String, forAccount account: String) throws
    func deleteToken(forAccount account: String) throws
}

/// Core Image's QR generator lives in the Mac app target.
public protocol QRDrawing: Sendable {
    /// PNG data of a QR code holding `payload`.
    func pngData(for payload: String) throws -> Data
}

/// A clock, so retry logic is testable.
public protocol Clock: Sendable {
    func now() -> Date
}

public struct SystemClock: Clock {
    public init() {}
    public func now() -> Date { Date() }
}

/// Existence checks for the login-PATH parser.
public protocol DirectoryChecking: Sendable {
    func directoryExists(atPath path: String) -> Bool
}

public struct FileManagerDirectoryChecker: DirectoryChecking {
    public init() {}
    public func directoryExists(atPath path: String) -> Bool {
        var isDir: ObjCBool = false
        return FileManager.default.fileExists(atPath: path, isDirectory: &isDir) && isDir.boolValue
    }
}
