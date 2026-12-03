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

private struct FakeFiles: FileReading {
    var folders: [String: [String]] = [:]
    var texts: [String: String] = [:]
    var executables: Set<String> = []
    func entries(atPath path: String) -> [String] { folders[path] ?? [] }
    func text(atPath path: String) -> String? { texts[path] }
    func isExecutableFile(atPath path: String) -> Bool { executables.contains(path) }
}

private struct InteractiveRunner: ShellRunning {
    let output: ShellOutput?
    func run(shell: String, arguments: [String], timeout: TimeInterval) async throws -> ShellOutput {
        XCTAssertEqual(Array(arguments.prefix(3)), ["-l", "-i", "-c"])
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

    // MARK: Node version managers and the `claude` fallback

    private let home = "/home/user"
    private var nvmRoot: String { "\(home)/.nvm/versions/node" }

    private func mergedWith(_ files: FileReading, existing: Set<String>) -> [String] {
        LoginPath.merged(login: ["/usr/bin"], home: home, enginesFolder: nil,
                         directories: FakeDirs(existing: existing.union(["/usr/bin"])), files: files)
    }

    func testNvmDefaultAlias() {
        let files = FakeFiles(folders: [nvmRoot: ["v18.19.0", "v20.11.1", "v22.1.0"]], texts: ["\(home)/.nvm/alias/default": "20\n"])
        let bin = "\(nvmRoot)/v20.11.1/bin"
        XCTAssertEqual(mergedWith(files, existing: [bin, "\(nvmRoot)/v22.1.0/bin"]), ["/usr/bin", bin])
    }

    func testNvmAliasChainThroughLts() {
        let files = FakeFiles(folders: [nvmRoot: ["v18.19.0", "v20.11.1"]],
                              texts: ["\(home)/.nvm/alias/default": "lts/*", "\(home)/.nvm/alias/lts/*": "lts/hydrogen",
                                      "\(home)/.nvm/alias/lts/hydrogen": "v18.19.0"])
        XCTAssertEqual(LoginPath.nvmBinFolder(home: home, files: files), "\(nvmRoot)/v18.19.0/bin")
    }

    func testNvmAliasNodeOrUnknownMeansHighest() {
        for alias in ["node", "stable", "system", "99", ""] {
            let files = FakeFiles(folders: [nvmRoot: ["v9.2.0", "v10.1.0"]], texts: ["\(home)/.nvm/alias/default": alias])
            XCTAssertEqual(LoginPath.nvmBinFolder(home: home, files: files), "\(nvmRoot)/v10.1.0/bin", "alias \(alias)")
        }
    }

    func testNvmNoAliasPicksHighestAsNumbers() {
        let files = FakeFiles(folders: [nvmRoot: ["v9.11.2", "v10.24.1", "v10.3.0", "notes.txt"]])
        let bin = "\(nvmRoot)/v10.24.1/bin"
        XCTAssertEqual(mergedWith(files, existing: [bin]), ["/usr/bin", bin])
    }

    func testNvmFolderMissingOnDiskIsDropped() {
        let files = FakeFiles(folders: [nvmRoot: ["v20.1.0"]])
        XCTAssertEqual(mergedWith(files, existing: []), ["/usr/bin"])
    }

    func testVoltaAndOtherManagersInOrder() {
        let existing: Set<String> = ["\(home)/.volta/bin", "\(home)/.asdf/shims", "\(home)/.local/share/mise/shims", "\(home)/.bun/bin",
                                     "\(home)/.npm-global/bin", "\(home)/.claude/local"]
        XCTAssertEqual(mergedWith(FakeFiles(), existing: existing),
                       ["/usr/bin", "\(home)/.volta/bin", "\(home)/.asdf/shims", "\(home)/.local/share/mise/shims", "\(home)/.bun/bin",
                        "\(home)/.npm-global/bin", "\(home)/.claude/local"])
    }

    func testNoManagerAtAll() {
        XCTAssertEqual(mergedWith(FakeFiles(), existing: []), ["/usr/bin"])
    }

    func testInteractiveFallbackFindsClaude() async {
        let path = "\(nvmRoot)/v20.1.0/bin/claude"
        let out = "Welcome, Pat Example!\n\(b)\(path)\n\(e)\nbye\n"
        let found = await LoginPath.findClaudeInteractively(shell: "/bin/zsh", runner: InteractiveRunner(output: .init(stdout: out)),
                                                            files: FakeFiles(executables: [path]))
        XCTAssertEqual(found, path)
    }

    func testInteractiveFallbackTimeout() async {
        let path = "/usr/local/bin/claude"
        let found = await LoginPath.findClaudeInteractively(shell: "/bin/zsh",
                                                            runner: InteractiveRunner(output: .init(stdout: "\(b)\(path)\(e)", timedOut: true)),
                                                            files: FakeFiles(executables: [path]))
        XCTAssertNil(found)
    }

    func testInteractiveFallbackIgnoresGarbage() async {
        let files = FakeFiles(executables: ["/usr/local/bin/claude"])
        let answers = ["", "just noise", "\(b)\(e)", "\(b)claude\(e)", "\(b)./claude\(e)", "\(b)~/bin/claude\(e)",
                       "\(b)alias claude='/usr/local/bin/claude --x'\(e)", "\(b)/no/such/claude\(e)",
                       "\(b)/usr/local/bin/claude\n/usr/local/bin/claude\(e)", "\(b)/usr/local/bin/claude"]
        for answer in answers {
            let found = await LoginPath.findClaudeInteractively(shell: "/bin/zsh", runner: InteractiveRunner(output: .init(stdout: answer)), files: files)
            XCTAssertNil(found, "answer: \(answer)")
        }
        let broken = await LoginPath.findClaudeInteractively(shell: "/bin/zsh", runner: InteractiveRunner(output: nil), files: files)
        XCTAssertNil(broken)
    }

    func testClaudeScriptHasBothMarkers() {
        XCTAssertTrue(LoginPath.claudeScript.contains(b) && LoginPath.claudeScript.contains(e) && LoginPath.claudeScript.contains("command -v claude"))
    }
}
