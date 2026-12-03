import XCTest
@testable import MidstoryKit

// `midstory lookout tailscale --json` as the Mac app reads it, and what the "Set up Tailscale for my phone" view shows for each
// status. Invented names only; nothing here runs a command or touches the network.

final class TailscaleSetupTests: XCTestCase {
    private func parse(_ json: String) throws -> TailscaleSetup { try CLIOutput.tailscaleSetup(json) }

    func testOkCarriesTheNameAndBase() throws {
        let r = try parse(#"{"status": "ok", "message": "Your phone can now pair.", "host": "laptop.example.ts.net", "base": "https://laptop.example.ts.net"}"#)
        XCTAssertTrue(r.isOK)
        XCTAssertEqual(r.host, "laptop.example.ts.net")
        XCTAssertEqual(r.extra, .none)
    }

    func testOtherTextBeforeTheJSONIsIgnored() throws {
        let r = try parse("note\n" + #"{"status": "no_name", "message": "Turn on MagicDNS."}"#)
        XCTAssertEqual(r.status, "no_name")
        XCTAssertFalse(r.isOK)
        XCTAssertNil(r.host)
        XCTAssertThrowsError(try parse("no json here"))
    }

    func testEveryStoppedStatusShowsItsSentenceWithoutAnExtraButton() throws {
        for status in ["not_signed_in", "no_name", "port_in_use", "funnel_on", "failed", "config_failed", "something_new"] {
            let r = try parse(#"{"status": "\#(status)", "message": "A sentence."}"#)
            XCTAssertEqual(r.message, "A sentence.")
            XCTAssertEqual(r.extra, .none, status)
        }
    }

    func testNotInstalledOffersTheDownloadPage() throws {
        let r = try parse(#"{"status": "not_installed", "message": "Install Tailscale."}"#)
        XCTAssertEqual(r.extra, .downloadTailscale)
        XCTAssertEqual(TailscaleSetup.downloadURL.absoluteString, "https://tailscale.com/download")
    }

    func testNeedsEnablingOpensOnlyATailscaleLoginLink() throws {
        let good = try parse(#"{"status": "needs_enabling", "message": "Turn it on.", "link": "https://login.tailscale.com/f/serve?node=n123"}"#)
        XCTAssertEqual(good.extra, .openTailscalePage(URL(string: "https://login.tailscale.com/f/serve?node=n123")!))
        for bad in ["https://login.tailscale.com.evil.example/x", "http://login.tailscale.com/x", "https://example.com/?a=login.tailscale.com",
                    "https://login.tailscale.com" + "@evil.example/x", "https://login.tailscale.com:8443/x", "file:///etc/hosts", "", "https://login.tailscale.com/x\\u001B[31m"] {
            let r = try parse(#"{"status": "needs_enabling", "message": "Turn it on.", "link": "\#(bad)"}"#)
            XCTAssertEqual(r.extra, .none, bad)
        }
        // A link on any other status is never offered.
        let wrong = try parse(#"{"status": "failed", "message": "No.", "link": "https://login.tailscale.com/x"}"#)
        XCTAssertEqual(wrong.extra, .none)
    }

    func testTheCommandIsTheBundledCLIWithJSON() {
        let c = RuntimeCommands(runtimeRoot: "/runtime/", home: "/home/example", pathFolders: ["/usr/bin"], environment: ["HOME": "/home/example"]).tailscaleSetup()
        XCTAssertTrue(c.arguments.contains("midstory"))
        XCTAssertEqual(Array(c.arguments.drop(while: { $0 != "midstory" }).dropFirst().prefix(3)), ["lookout", "tailscale", "--json"])
        XCTAssertEqual(c.label, "lookout tailscale")
    }
}
