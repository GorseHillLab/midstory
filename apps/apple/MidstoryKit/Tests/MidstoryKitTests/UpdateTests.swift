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
}
