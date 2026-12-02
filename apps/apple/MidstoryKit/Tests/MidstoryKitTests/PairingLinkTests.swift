import XCTest
@testable import MidstoryKit

final class PairingLinkTests: XCTestCase {
    let host = "mac-example.tail0000.ts.net"
    let code = "Ab3_dEf-9xYz0123"

    func testQRPayloadAccepted() throws {
        let link = try PairingLink.parse("midstory-pair:v1?url=https://\(host)&code=\(code)")
        XCTAssertEqual(link.base.absoluteString, "https://\(host)")
        XCTAssertEqual(link.code, code)
        XCTAssertTrue(link.isTailscaleHost)
    }

    func testPercentEncodedQRUrlAccepted() throws {
        let link = try PairingLink.parse("midstory-pair:v1?url=https%3A%2F%2F\(host)&code=\(code)")
        XCTAssertEqual(link.host, host)
    }

    func testPastedLinkAccepted() throws {
        let link = try PairingLink.parse("  https://\(host)/pair/\(code)\n")
        XCTAssertEqual(link.host, host)
        XCTAssertEqual(link.code, code)
        XCTAssertNoThrow(try PairingLink.parse("https://\(host)/pair/\(code)/"))
        XCTAssertNoThrow(try PairingLink.parse("https://\(host):443/pair/\(code)"))
    }

    func testHostIsLowercased() throws {
        XCTAssertEqual(try PairingLink.parse("https://MAC-Example.tail0000.TS.NET/pair/\(code)").host, host)
    }

    func testRefusesHTTP() {
        XCTAssertThrowsError(try PairingLink.parse("http://\(host)/pair/\(code)")) { XCTAssertEqual($0 as? PairingLinkError, .notHTTPS) }
        XCTAssertThrowsError(try PairingLink.parse("midstory-pair:v1?url=http://\(host)&code=\(code)")) {
            XCTAssertEqual($0 as? PairingLinkError, .notHTTPS)
        }
    }

    func testRefusesOtherHostsUnlessAllowed() throws {
        XCTAssertThrowsError(try PairingLink.parse("https://example.com/pair/\(code)")) {
            XCTAssertEqual($0 as? PairingLinkError, .otherHost("example.com"))
        }
        XCTAssertThrowsError(try PairingLink.parse("https://evil." + "ts.net.example.com/pair/\(code)"))
        XCTAssertThrowsError(try PairingLink.parse("https://ts." + "net/pair/\(code)"))
        let link = try PairingLink.parse("https://example.com/pair/\(code)", allowOtherHosts: true)
        XCTAssertFalse(link.isTailscaleHost)
        XCTAssertEqual(link.base.absoluteString, "https://example.com")
    }

    func testRefusesUserInfo() {
        XCTAssertThrowsError(try PairingLink.parse("https://pat@\(host)/pair/\(code)")) { XCTAssertEqual($0 as? PairingLinkError, .userInfo) }
        XCTAssertThrowsError(try PairingLink.parse("https://pat:pw@\(host)/pair/\(code)"))
        XCTAssertThrowsError(try PairingLink.parse("https://\(host)@example.com/pair/\(code)"))
    }

    func testRefusesPorts() {
        XCTAssertThrowsError(try PairingLink.parse("https://\(host):8443/pair/\(code)")) { XCTAssertEqual($0 as? PairingLinkError, .port) }
        XCTAssertThrowsError(try PairingLink.parse("midstory-pair:v1?url=https://\(host):8080&code=\(code)"))
    }

    func testRefusesOddCodes() {
        for bad in ["short", "has space1234", "semi;colon1234", "dots.dots.dots", "slash/slash1234", String(repeating: "a", count: 129)] {
            XCTAssertThrowsError(try PairingLink.parse("midstory-pair:v1?url=https://\(host)&code=\(bad)"), bad)
        }
        XCTAssertThrowsError(try PairingLink.parse("https://\(host)/pair/a%2Fbcdefgh"))
    }

    func testRefusesMalformed() {
        let bad = ["", "   ", "hello", "https://", "https:///pair/\(code)", "https://\(host)/", "https://\(host)/pair/",
                   "https://\(host)/pair/\(code)/extra", "https://\(host)/pair/\(code)?x=1", "https://\(host)/pair/\(code)#frag",
                   "https://\(host)/other/\(code)", "midstory-pair:v2?url=https://\(host)&code=\(code)",
                   "midstory-pair:v1?url=https://\(host)", "midstory-pair:v1?code=\(code)",
                   "midstory-pair:v1?url=https://\(host)&code=\(code)&extra=1", "midstory-pair:v1?url=https://\(host)/x&code=\(code)",
                   "ftp://\(host)/pair/\(code)", "javascript:alert(1)", "https://[::1]/pair/\(code)", "https://127.0.0.1/pair/\(code)",
                   "https://\(host)/pair/\(code)\nhttps://other.example.com"]
        for text in bad {
            XCTAssertThrowsError(try PairingLink.parse(text, allowOtherHosts: true), text)
        }
    }
}
