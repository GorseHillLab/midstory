import XCTest
@testable import MidstoryKit

final class ConsoleNavigationTests: XCTestCase {
    let origin = Origin(scheme: "https", host: "mac-example.tail0000.ts.net", port: 443)
    let base = "https://mac-example.tail0000.ts.net"
    func decide(_ s: String) -> ConsoleNavigation.Decision { ConsoleNavigation.decide(URL(string: s), allowed: origin) }

    func testSameOriginLoads() {
        XCTAssertEqual(decide(base + "/"), .load)
        XCTAssertEqual(decide(base + "/status?x=1"), .load)
        XCTAssertEqual(decide(base + ":443/changes"), .load)
        XCTAssertEqual(decide("about:blank"), .load)
    }

    func testNativePiecesAreIntercepted() {
        XCTAssertEqual(decide(base + "/app/record"), .native(.record))
        XCTAssertEqual(decide(base + "/app/record/?from=key"), .native(.record))
        XCTAssertEqual(decide(base + "/app/settings"), .native(.settings))
        XCTAssertEqual(decide(base + "/APP/Settings"), .native(.settings))
        XCTAssertEqual(decide(base + "/app/recorder"), .load)
    }

    func testOtherOriginsAndSchemesAreRefused() {
        XCTAssertEqual(decide("https://example.com/"), .refuse)
        XCTAssertEqual(decide("https://example.com/app/record"), .refuse)
        XCTAssertEqual(decide("http://mac-example.tail0000.ts.net/"), .refuse)
        XCTAssertEqual(decide("https://mac-example.tail0000.ts.net:8443/"), .refuse)
        XCTAssertEqual(decide("file:///etc/hosts"), .refuse)
        XCTAssertEqual(decide("javascript:alert(1)"), .refuse)
        XCTAssertEqual(decide("midstory://asks/x"), .refuse)
        XCTAssertEqual(decide("data:text/html,hi"), .refuse)
        XCTAssertEqual(ConsoleNavigation.decide(nil, allowed: origin), .refuse)
    }

    func testLinksMapToPaths() {
        let id = DemoLookout.applyId
        XCTAssertEqual(ConsoleNavigation.path(for: URL(string: "midstory://asks/\(id)")!), "/?ask=\(id)")
        XCTAssertEqual(ConsoleNavigation.path(for: URL(string: "midstory://")!), "/")
        XCTAssertEqual(ConsoleNavigation.path(for: nil as AppLink?), "/")
        XCTAssertEqual(ConsoleNavigation.path(for: URL(string: "midstory://asks/notanid")!), "/")
        XCTAssertEqual(ConsoleNavigation.path(for: URL(string: "midstory://asks/\(id)?x=1")!), "/")
        XCTAssertEqual(ConsoleNavigation.path(for: .ask("short")), "/")
        XCTAssertEqual(ConsoleNavigation.path(for: URL(string: "https://example.com/")!), "/")
    }

    func testLaunchScreensAndDemoPages() {
        XCTAssertEqual(ConsoleNavigation.path(forLaunchScreen: "status"), "/status")
        XCTAssertEqual(ConsoleNavigation.path(forLaunchScreen: "waiting"), "/")
        XCTAssertNil(ConsoleNavigation.path(forLaunchScreen: "settings"))
        XCTAssertNil(ConsoleNavigation.path(forLaunchScreen: nil))
        XCTAssertEqual(ConsoleNavigation.demoScreenName(forPath: "/changes"), "changes")
        XCTAssertEqual(ConsoleNavigation.demoScreenName(forPath: "/?ask=abc"), "today")
    }
}
