import XCTest
@testable import MidstoryKit

final class DevModeDecisionTests: XCTestCase {
    func testAnUnsignedOrAdHocBuildHasItOn() {
        XCTAssertTrue(DevMode.decide(teamID: nil, environment: [:], defaultsValue: nil).on)
        XCTAssertTrue(DevMode.decide(teamID: "", environment: [:], defaultsValue: nil).on)
        XCTAssertTrue(DevMode.decide(teamID: nil, environment: [:], defaultsValue: nil).reason.contains("Team ID"))
    }

    func testASignedReleaseBuildHasItOffUnlessTurnedOn() {
        let off = DevMode.decide(teamID: "ABCDE12345", environment: [:], defaultsValue: nil)
        XCTAssertFalse(off.on)
        XCTAssertFalse(DevMode.decide(teamID: "ABCDE12345", environment: [:], defaultsValue: false).on)
        XCTAssertFalse(DevMode.decide(teamID: "ABCDE12345", environment: ["MIDSTORY_DEV": "0"], defaultsValue: nil).on)
        XCTAssertFalse(DevMode.decide(teamID: "ABCDE12345", environment: ["OTHER": "1"], defaultsValue: nil).on)
    }

    func testTheEnvironmentTurnsItOn() {
        let d = DevMode.decide(teamID: "ABCDE12345", environment: ["MIDSTORY_DEV": "1"], defaultsValue: nil)
        XCTAssertTrue(d.on)
        XCTAssertTrue(d.reason.contains("MIDSTORY_DEV=1"))
    }

    func testTheDefaultsSettingTurnsItOn() {
        let d = DevMode.decide(teamID: "ABCDE12345", environment: [:], defaultsValue: true)
        XCTAssertTrue(d.on)
        XCTAssertTrue(d.reason.contains("devMode"))
    }

    func testASignatureThatCannotBeReadMeansOff() {
        let d = DevMode.decide(teamID: nil, signatureReadable: false, environment: [:], defaultsValue: nil)
        XCTAssertFalse(d.on)
        XCTAssertTrue(DevMode.decide(teamID: nil, signatureReadable: false, environment: ["MIDSTORY_DEV": "1"], defaultsValue: nil).on, "a person's own choice still counts")
        XCTAssertTrue(DevMode.decide(teamID: nil, signatureReadable: false, environment: [:], defaultsValue: true).on)
    }

    func testTheSettingIsReadFromTheNamedDomainOnly() {
        let mine = "org.midstory.test-\(UUID().uuidString)", other = "org.midstory.test-\(UUID().uuidString)"
        let defaults = UserDefaults.standard
        defer { defaults.removePersistentDomain(forName: mine); defaults.removePersistentDomain(forName: other) }
        XCTAssertNil(DevMode.setting(domain: mine))
        defaults.setPersistentDomain([DevMode.defaultsKey: true], forName: other)
        XCTAssertNil(DevMode.setting(domain: mine), "another domain's value is not this app's")
        defaults.setPersistentDomain([DevMode.defaultsKey: true], forName: mine)
        XCTAssertEqual(DevMode.setting(domain: mine), true)
        defaults.setPersistentDomain([DevMode.defaultsKey: "yes"], forName: mine)
        XCTAssertNil(DevMode.setting(domain: mine), "not a Boolean")
    }

    func testTheRuntimeCommandsPassTheVariableOnlyWhileItIsOn() {
        let on = RuntimeCommands(runtimeRoot: "/r", home: "/h", pathFolders: ["/usr/bin"], environment: ["MIDSTORY_DEV": "1"], dev: true)
        let off = RuntimeCommands(runtimeRoot: "/r", home: "/h", pathFolders: ["/usr/bin"], environment: ["MIDSTORY_DEV": "1"], dev: false)
        XCTAssertEqual(on.scheduleInstall().environment["MIDSTORY_DEV"], "1")
        XCTAssertNil(off.scheduleInstall().environment["MIDSTORY_DEV"], "not inherited when dev mode is off")
    }

    func testACommandLabelNamesTheCallAndNothingElse() {
        let c = RuntimeCommands(runtimeRoot: "/r", home: "/h", pathFolders: [])
        XCTAssertEqual(c.scheduleInstall(takeOver: true).label, "schedule install")
        XCTAssertEqual(c.pair(kind: "app", ttl: 120).label, "lookout pair")
        XCTAssertEqual(c.setupApp().label, "setup")
        let revoke = c.revoke(code: "Zx9Cv8Bn7Mq6We5Rt4Yu3Io2Pl1Ka0Sd")
        XCTAssertFalse(revoke.label.contains("Zx9"))
        XCTAssertEqual(c.forget(deviceId: "ab12cd34").label, "lookout forget")
    }
}

final class DevRedactionTests: XCTestCase {
    let token = "kT3vQ9xLm2PzR7wYb4NcA8dEf1GhJ6sU0oVtXqZyWiM"
    let code26 = "Qw3Er5Ty7Ui9Op1As2Df4Gh6Jk"
    let code32 = "Zx9Cv8Bn7Mq6We5Rt4Yu3Io2Pl1Ka0Sd"

    func testPlantedSecretsAreRemoved() {
        let lines = [
            "Authorization: Bearer \(token)",
            "sent header Bearer \(token) to the Lookout",
            "open http://127.0.0.1:8765/pair/\(code32) on the phone",
            "link=https://pat-mac.example.ts.net/pair/\(code32)",
            "the page /setup/\(code26) was opened",
            "{\"token\": \"\(token)\", \"name\": \"Pat\"}",
            "pairing code \(code26) was minted",
            "password: \(code26)",
            "leftover \(code26)",
        ]
        for line in lines {
            let out = DevRedaction.redact(line)
            for secret in [token, code26, code32] { XCTAssertFalse(out.contains(secret), "\(line) -> \(out)") }
            XCTAssertTrue(out.contains(DevRedaction.marker), out)
        }
    }

    func testShortSecretsAreRemovedToo() {
        let cases: [(String, String)] = [
            ("key=q7x9", "q7x9"), ("topic=pat-alerts", "pat-alerts"), ("{\"topic\": \"pat-alerts\"}", "pat-alerts"),
            ("{\"key\":\"q7x9\"}", "q7x9"), ("GET /api/summary?key=q7x9", "q7x9"),
            ("fetch https://example.com/feed?a=1&key=q7x9&b=2", "q7x9"), ("subscribed with Topic: pat-alerts", "pat-alerts"),
        ]
        for (line, secret) in cases {
            let out = DevRedaction.redact(line)
            XCTAssertFalse(out.contains(secret), "\(line) -> \(out)")
            XCTAssertTrue(out.contains(DevRedaction.marker), out)
        }
        XCTAssertEqual(DevRedaction.redact("a monkey turkey: ready"), "a monkey turkey: ready")
    }

    func testWhatTheBuildNeedsStays() {
        let ask = "abcdefghijklmnopqrstuvwxy2"
        XCTAssertEqual(ask.count, 26)
        for text in ["ask=\(ask) answered", "ask \(ask) shown", "run 20261202T121503Z-3f9a0c1e undone", "3 waiting, exit code: 1",
                     "file budget-review-for-december-planning.md", "home /tmp/midstory-home", "Midstory needs a look."] {
            XCTAssertEqual(DevRedaction.redact(text), text)
        }
    }
}

final class DevLogFileTests: XCTestCase {
    private func temp() throws -> URL {
        let url = URL(fileURLWithPath: NSTemporaryDirectory()).appendingPathComponent("midstory-devlog-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        return url
    }

    func testALineIsStampedRedactedAndOnOneLine() throws {
        let home = try temp()
        defer { try? FileManager.default.removeItem(at: home) }
        let log = DevLogFile(now: { Date(timeIntervalSince1970: 1_796_205_600) }, logsFolder: { home.appendingPathComponent("logs") })
        log.append(category: "ui", message: "alert shown: Hello\nBearer kT3vQ9xLm2PzR7wYb4NcA8dEf1GhJ6sU0oVtXqZyWiM")
        let text = try String(contentsOf: home.appendingPathComponent("logs/app.log"), encoding: .utf8)
        XCTAssertEqual(text.split(separator: "\n").count, 1)
        XCTAssertTrue(text.hasPrefix("2026-12-"), text)
        XCTAssertTrue(text.contains(" ui alert shown: Hello Bearer [redacted]"), text)
        XCTAssertFalse(text.contains("kT3vQ9"))
    }

    func testNothingIsWrittenBeforeTheHomeExistsAndTheLinesWait() throws {
        let home = try temp()
        defer { try? FileManager.default.removeItem(at: home) }
        var ready = false
        let log = DevLogFile(logsFolder: { ready ? home.appendingPathComponent("logs") : nil })
        log.append(category: "move", message: "decision: offer")
        XCTAssertFalse(FileManager.default.fileExists(atPath: home.appendingPathComponent("logs").path))
        ready = true
        log.append(category: "ui", message: "second")
        let lines = try String(contentsOf: home.appendingPathComponent("logs/app.log"), encoding: .utf8).split(separator: "\n")
        XCTAssertEqual(lines.count, 2)
        XCTAssertTrue(lines[0].contains(" move decision: offer"))
    }

    func testItRotatesAndKeepsOneOlderFile() throws {
        let home = try temp()
        defer { try? FileManager.default.removeItem(at: home) }
        let log = DevLogFile(maxBytes: 500, logsFolder: { home.appendingPathComponent("logs") })
        for i in 0..<40 { log.append(category: "ui", message: "event number \(i) " + String(repeating: "x", count: 20)) }
        let names = try FileManager.default.contentsOfDirectory(atPath: home.appendingPathComponent("logs").path).sorted()
        XCTAssertEqual(names, ["app.log", "app.log.1"])
        let size = try FileManager.default.attributesOfItem(atPath: home.appendingPathComponent("logs/app.log").path)[.size] as? Int ?? 0
        XCTAssertLessThan(size, 500 + 120)
        let newest = try String(contentsOf: home.appendingPathComponent("logs/app.log"), encoding: .utf8)
        let older = try String(contentsOf: home.appendingPathComponent("logs/app.log.1"), encoding: .utf8)
        XCTAssertTrue(newest.contains("event number 39") || older.contains("event number 39"))
    }

    func testAPlantedLinkAtTheLogNameIsNotFollowed() throws {
        let home = try temp()
        defer { try? FileManager.default.removeItem(at: home) }
        let logs = home.appendingPathComponent("logs")
        try FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
        let elsewhere = home.appendingPathComponent("elsewhere.txt")
        try "kept\n".write(to: elsewhere, atomically: true, encoding: .utf8)
        try FileManager.default.createSymbolicLink(at: logs.appendingPathComponent("app.log"), withDestinationURL: elsewhere)
        let log = DevLogFile(logsFolder: { logs })
        log.append(category: "ui", message: "something happened")
        XCTAssertEqual(try String(contentsOf: elsewhere, encoding: .utf8), "kept\n")
        XCTAssertNotNil(try? FileManager.default.destinationOfSymbolicLink(atPath: logs.appendingPathComponent("app.log").path))
    }

    func testManyThreadsMakeWholeLines() throws {
        let home = try temp()
        defer { try? FileManager.default.removeItem(at: home) }
        let log = DevLogFile(logsFolder: { home.appendingPathComponent("logs") })
        DispatchQueue.concurrentPerform(iterations: 50) { i in log.append(category: "ui", message: "line \(i)") }
        let lines = try String(contentsOf: home.appendingPathComponent("logs/app.log"), encoding: .utf8).split(separator: "\n")
        XCTAssertEqual(lines.count, 50)
        XCTAssertTrue(lines.allSatisfy { $0.hasPrefix("20") && $0.contains(" ui line ") })
    }
}
