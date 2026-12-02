import XCTest
@testable import MidstoryKit

private struct FakeDirs: DirectoryChecking {
    let existing: Set<String>
    func directoryExists(atPath path: String) -> Bool { existing.contains(path) }
}

private struct FakeRunner: ShellRunning {
    let output: ShellOutput?
    func run(shell: String, arguments: [String], timeout: TimeInterval) async throws -> ShellOutput {
        XCTAssertEqual(Array(arguments.prefix(2)), ["-l", "-c"])
        XCTAssertEqual(timeout, 5)
        guard let output = output else { throw CocoaError(.fileReadUnknown) }
        return output
    }
}

final class LoginPathTests: XCTestCase {
    private let dirs = FakeDirs(existing: ["/usr/bin", "/bin", "/opt/homebrew/bin", "/usr/local/bin", "/home/user/.local/bin"])
    let b = LoginPath.beginMarker, e = LoginPath.endMarker

    func testPlainOutput() {
        XCTAssertEqual(LoginPath.parse(output: "\(b)/usr/bin:/bin\(e)", directories: dirs), .folders(["/usr/bin", "/bin"]))
    }

    func testNoiseAroundMarkers() {
        let out = "Welcome, Pat Example!\nfortune: be kind\n\(b)/opt/homebrew/bin:/usr/bin\(e)\nlogout banner\n"
        XCTAssertEqual(LoginPath.parse(output: out, directories: dirs), .folders(["/opt/homebrew/bin", "/usr/bin"]))
    }

    func testLastCompletePairWins() {
        let out = "\(b)/bin\(e) noise \(b)/usr/bin\(e)"
        XCTAssertEqual(LoginPath.parse(output: out, directories: dirs), .folders(["/usr/bin"]))
    }

    func testTimeout() {
        XCTAssertEqual(LoginPath.parse(output: "\(b)/usr/bin\(e)", timedOut: true, directories: dirs), .timedOut)
    }

    func testEmptyAnswers() {
        XCTAssertEqual(LoginPath.parse(output: "\(b)\(e)", directories: dirs), .empty)
        XCTAssertEqual(LoginPath.parse(output: "\(b):::\(e)", directories: dirs), .empty)
        XCTAssertEqual(LoginPath.parse(output: "", directories: dirs), .noMarkers)
        XCTAssertEqual(LoginPath.parse(output: "just noise", directories: dirs), .noMarkers)
        XCTAssertEqual(LoginPath.parse(output: "\(b)/usr/bin", directories: dirs), .noMarkers)
    }

    func testRelativeAndMissingFoldersDropped() {
        let out = "\(b)bin:./bin:~/bin:../x:/no/such/dir:/usr/bin:/usr/bin\(e)"
        XCTAssertEqual(LoginPath.parse(output: out, directories: dirs), .folders(["/usr/bin"]))
        XCTAssertEqual(LoginPath.parse(output: "\(b)bin:/no/such/dir\(e)", directories: dirs), .empty)
    }

    func testMergedAddsUsualPlacesOnce() {
        let merged = LoginPath.merged(login: ["/usr/bin", "/usr/local/bin"], home: "/home/user", enginesFolder: "/missing", directories: dirs)
        XCTAssertEqual(merged, ["/usr/bin", "/usr/local/bin", "/home/user/.local/bin", "/opt/homebrew/bin"])
    }

    func testResolveThroughRunner() async {
        let ok = await LoginPath.resolve(shell: "/bin/zsh", runner: FakeRunner(output: .init(stdout: "x\(b)/bin\(e)")), directories: dirs)
        XCTAssertEqual(ok, .folders(["/bin"]))
        let slow = await LoginPath.resolve(shell: "/bin/zsh", runner: FakeRunner(output: .init(stdout: "", timedOut: true)), directories: dirs)
        XCTAssertEqual(slow, .timedOut)
        let broken = await LoginPath.resolve(shell: "/bin/zsh", runner: FakeRunner(output: nil), directories: dirs)
        XCTAssertEqual(broken, .empty)
    }

    func testScriptHasBothMarkers() {
        XCTAssertTrue(LoginPath.script.contains(b) && LoginPath.script.contains(e))
    }
}
