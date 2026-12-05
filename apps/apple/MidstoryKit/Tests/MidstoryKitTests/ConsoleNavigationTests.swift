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

    func testNativePiecesOpenOnlyFromATap() {
        XCTAssertEqual(tapped(base + "/app/record/?from=key"), .native(.record))
        XCTAssertEqual(tapped(base + "/APP/Settings"), .native(.settings))
        XCTAssertEqual(tapped(base + "/app/recorder"), .load)
        // Not tapped (a page that loads it by itself): refused, so no sheet opens.
        XCTAssertEqual(decide(base + "/app/record"), .refuse)
        XCTAssertEqual(decide(base + "/app/record/?from=key"), .refuse)
        XCTAssertEqual(decide(base + "/app/settings"), .refuse)
        XCTAssertEqual(decide(base + "/APP/Settings"), .refuse)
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

    func tapped(_ s: String) -> ConsoleNavigation.Decision {
        ConsoleNavigation.decide(URL(string: s), allowed: origin, tappedLink: true)
    }

    func testTappedHttpsLinkToAnotherOriginOpensInSafari() {
        XCTAssertEqual(tapped("https://example.com/page?x=1"), .openInSafari)
        XCTAssertEqual(tapped("https://mac-example.tail0000.ts.net:8443/"), .openInSafari)
        // The same URLs not reported as a link activation are refused. (WebKit reports a script's click and a redirected tap as
        // activations too; the Lookout's CSP and its local-only redirects are what stop those.)
        XCTAssertEqual(decide("https://example.com/page?x=1"), .refuse)
        XCTAssertEqual(ConsoleNavigation.decide(URL(string: "https://example.com/"), allowed: origin, tappedLink: false), .refuse)
    }

    func testTappedLinksOtherThanPlainHttpsAreRefused() {
        for s in ["http://example.com/", "javascript:alert(1)", "data:text/html,hi", "file:///etc/hosts", "midstory://asks/x",
                  "tel:5550100", "mailto:pat%40example.com"] {
            XCTAssertEqual(tapped(s), .refuse, s)
        }
        var parts = URLComponents()
        parts.scheme = "https"
        parts.host = "example.com"
        parts.user = "pat"
        parts.password = "pw"
        parts.path = "/"
        XCTAssertEqual(ConsoleNavigation.decide(parts.url, allowed: origin, tappedLink: true), .refuse)
        parts.password = nil
        XCTAssertEqual(ConsoleNavigation.decide(parts.url, allowed: origin, tappedLink: true), .refuse)
        XCTAssertEqual(ConsoleNavigation.decide(nil, allowed: origin, tappedLink: true), .refuse)
    }

    func testTappingDoesNotChangeSameOriginDecisions() {
        XCTAssertEqual(tapped(base + "/status"), .load)
        XCTAssertEqual(tapped(base + "/app/record"), .native(.record))
        XCTAssertEqual(tapped(base + "/app/settings"), .native(.settings))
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
        XCTAssertEqual(ConsoleNavigation.demoScreenName(forPath: "/?ask=abc"), "waiting")
        XCTAssertEqual(ConsoleNavigation.demoScreenName(forPath: "/"), "waiting")
        XCTAssertEqual(ConsoleNavigation.demoScreenName(forPath: "/today"), "today")
        XCTAssertEqual(ConsoleNavigation.demoScreenName(forPath: "/more"), "more")
    }

    func testThePageCheckLooksForTheLookoutsOwnStrip() {
        // The app hides its native bar while the loaded page has the Lookout's strip (its link to More).
        XCTAssertEqual(ConsoleNavigation.pageHasKeysScript, "document.querySelector('a[href$=\"/more\"]') !== null")
    }
}
