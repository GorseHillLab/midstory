import XCTest
@testable import MidstoryKit

// The Mac app's updater (brief 9, Sparkle): when it may start, and when the first launch after an update rewrites the stamp.
// Invented values only; nothing touches the network.

final class UpdateSettingsTests: XCTestCase {
    let key = Data(repeating: 7, count: 32).base64EncodedString()

    func testReadyOverHTTPS() {
        XCTAssertEqual(UpdateSettings.evaluate(feedURL: "https://updates.example.com/appcast.xml", publicKey: key, debug: false).feed?.host, "updates.example.com")
    }

    func testMissingPiecesLeaveItOff() {
        let cases: [(String?, String?)] = [(nil, key), ("", key), ("https://updates.example.com/a.xml", nil),
                                           ("https://updates.example.com/a.xml", ""), ("https://updates.example.com/a.xml", "short")]
        for (f, k) in cases {
            XCTAssertNotNil(UpdateSettings.evaluate(feedURL: f, publicKey: k, debug: true).reason, "\(String(describing: f)) \(String(describing: k))")
        }
    }

    func testPlainHTTPOnlyForLoopbackInDebug() {
        let local = "http://127.0.0.1:8080/appcast.xml"
        XCTAssertNotNil(UpdateSettings.evaluate(feedURL: local, publicKey: key, debug: true).feed)
        XCTAssertNotNil(UpdateSettings.evaluate(feedURL: local, publicKey: key, debug: false).reason)
        XCTAssertNotNil(UpdateSettings.evaluate(feedURL: "http://example.com/a.xml", publicKey: key, debug: true).reason)
        XCTAssertNotNil(UpdateSettings.evaluate(feedURL: "http://localhost:8080/a.xml", publicKey: key, debug: true).reason)
        XCTAssertNotNil(UpdateSettings.evaluate(feedURL: "ftp://updates.example.com/a.xml", publicKey: key, debug: true).reason)
        XCTAssertNotNil(UpdateSettings.evaluate(feedURL: "https://pat:pw@updates.example.com/a.xml", publicKey: key, debug: false).reason)
    }
}

final class UpdateFeedAddressTests: XCTestCase {
    let key = Data(repeating: 7, count: 32).base64EncodedString()

    /// The updater's delegate answers with this and nothing else: the address the build's own settings passed, never a stored default.
    func testTheFeedAddressIsTheCheckedOne() {
        let ready = UpdateSettings.evaluate(feedURL: "  https://updates.example.com/midstory/appcast.xml ", publicKey: key, debug: false)
        XCTAssertEqual(ready.feedURLString, "https://updates.example.com/midstory/appcast.xml")
        XCTAssertNil(UpdateSettings.evaluate(feedURL: "http://updates.example.com/a.xml", publicKey: key, debug: false).feedURLString)
        XCTAssertNil(UpdateSettings.evaluate(feedURL: "https://updates.example.com/a.xml", publicKey: "short", debug: false).feedURLString)
        XCTAssertNil(UpdateSettings.off(reason: "x").feedURLString)
    }

    func testLoopbackOnlyInDebug() {
        let local = "http://127.0.0.1:8123/appcast.xml"
        XCTAssertEqual(UpdateSettings.evaluate(feedURL: local, publicKey: key, debug: true).feedURLString, local)
        XCTAssertNil(UpdateSettings.evaluate(feedURL: local, publicKey: key, debug: false).feedURLString)
    }
}

final class ServiceStampTests: XCTestCase {
    func testDecision() {
        let now = ServiceStamp.current(version: "0.2.0", build: "5", packageHash: "abc")
        XCTAssertEqual(ServiceStamp.decide(current: now, recorded: nil, servicesInstalled: true), .rewrite)
        XCTAssertEqual(ServiceStamp.decide(current: now, recorded: "0.1.0|4|abc", servicesInstalled: true), .rewrite)
        let rebuilt = ServiceStamp.current(version: "0.2.0", build: "5", packageHash: "abd")
        XCTAssertEqual(ServiceStamp.decide(current: now, recorded: rebuilt, servicesInstalled: true), .rewrite)
        XCTAssertEqual(ServiceStamp.decide(current: now, recorded: now, servicesInstalled: true), .nothing)
        XCTAssertEqual(ServiceStamp.decide(current: now, recorded: nil, servicesInstalled: false), .nothing)
    }

    func testNeverMovesToOlderCode() {
        let now = ServiceStamp.current(version: "0.2.0", build: "5", packageHash: "abc")
        func d(_ mine: String?, _ disk: String?, recorded: String? = nil) -> ServiceStamp.Decision {
            ServiceStamp.decide(current: now, recorded: recorded, servicesInstalled: true, myBuild: mine, diskBuild: disk)
        }
        XCTAssertEqual(d("6", "5"), .rewrite)                 // newer
        XCTAssertEqual(d("5", "5", recorded: now), .nothing)  // same
        XCTAssertEqual(d("5", "5"), .rewrite)                 // same build number, rebuilt: as before
        XCTAssertEqual(d("4", "5"), .older)                   // older
        XCTAssertEqual(d("9", "10"), .older)                  // numbers, not text
        XCTAssertEqual(d("10", "9"), .rewrite)
        XCTAssertEqual(d(nil, "5"), .rewrite)                 // unknown: today's behaviour
        XCTAssertEqual(d("5", nil), .rewrite)
        XCTAssertEqual(d("x", "5"), .rewrite)
        XCTAssertEqual(ServiceStamp.decide(current: now, recorded: nil, servicesInstalled: false, myBuild: "4", diskBuild: "5"), .nothing)
    }

    func testReadsTheBuildFromAStampFile() {
        XCTAssertEqual(ServiceStamp.build(inStampText: "0.2.0\n/p/python3\nabc\n12\n"), "12")
        XCTAssertNil(ServiceStamp.build(inStampText: "0.2.0\n/p/python3\n"))       // an older two-line stamp
        XCTAssertNil(ServiceStamp.build(inStampText: "0.2.0\n/p/python3\n\n\n"))   // outside an app
        XCTAssertNil(ServiceStamp.build(inStampText: nil))
    }
}
