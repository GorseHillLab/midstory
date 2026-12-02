import XCTest
@testable import MidstoryKit

final class PagesSignInTests: XCTestCase {
    let base = URL(string: "https://mac-example.tail0000.ts.net")!
    let token = "tok-example-pat-0001"
    let code = "Zm9vYmFyYmF6cXV4Zm9vYmFyYmF6cXV4"

    func testTheClientPostsForAPageCodeWithTheBearerTokenAndReadsTheAnswer() async throws {
        let t = lookout(token: token) { _ in
            reply("{\"schema\":\"midstory.api.page-code/1\",\"code\":\"\(self.code)\",\"expires\":\"2026-12-02T12:01:00Z\"}")
        }
        let client = try APIClient(base: base, token: token, transport: t)
        let answer = try await client.pageCode()
        XCTAssertEqual(answer.code, code)
        XCTAssertEqual(answer.expires, "2026-12-02T12:01:00Z")
        let real = t.requests.last!
        XCTAssertEqual(real.method, "POST")
        XCTAssertEqual(real.url.absoluteString, "https://mac-example.tail0000.ts.net/api/v1/page-code")
        XCTAssertEqual(real.header("Authorization"), "Bearer \(token)")
        XCTAssertEqual(real.header("Content-Type"), "application/json")
        XCTAssertNil(real.header("Cookie"))
        XCTAssertNil(real.header("Origin"))
        XCTAssertFalse(real.url.absoluteString.contains(code), "the code is never in the request that asks for it")
    }

    func testTheClientChecksTheServerBeforeSendingTheTokenForACode() async throws {
        let t = StubTransport { req in
            if req.url.path == "/api/v1/proof" { return reply("{\"schema\":\"midstory.api.proof/1\",\"proof\":\"wrong\"}") }
            return reply("{\"schema\":\"midstory.api.page-code/1\",\"code\":\"x\",\"expires\":\"y\"}")
        }
        let client = try APIClient(base: base, token: token, transport: t)
        do { _ = try await client.pageCode(); XCTFail("a server that fails the proof must not get the token") } catch {}
        XCTAssertFalse(t.requests.contains { $0.header("Authorization") != nil })
    }

    func testAnAnswerOfTheWrongKindIsRefused() async throws {
        let t = lookout(token: token) { _ in reply("{\"schema\":\"midstory.api.hello/1\"}") }
        let client = try APIClient(base: base, token: token, transport: t)
        do { _ = try await client.pageCode(); XCTFail("wrong schema") } catch {}
    }

    func testTheCodeGoesOnlyToThePairedHost() throws {
        let request = try PagesSignIn.redemption(code: code, pairedBase: base)
        XCTAssertEqual(request.url?.absoluteString, "https://mac-example.tail0000.ts.net/pair/\(code)")
        XCTAssertEqual(request.httpMethod, "POST")
        XCTAssertNil(request.httpBody)
        XCTAssertNil(request.value(forHTTPHeaderField: "Origin"))
        XCTAssertNil(request.value(forHTTPHeaderField: "Authorization"), "the bearer token never goes to the web view")
        let slashed = try PagesSignIn.redemption(code: code, pairedBase: URL(string: "https://mac-example.tail0000.ts.net/")!)
        XCTAssertEqual(slashed.url, request.url)
        for other in ["https://other-example.tail0000.ts.net", "https://attacker.example.com", "http://mac-example.tail0000.ts.net",
                      "https://mac-example.tail0000.ts.net:8443"] {
            XCTAssertThrowsError(try PagesSignIn.redemption(code: code, pairedBase: base, target: URL(string: other)!), other)
        }
        var withUser = URLComponents(url: base, resolvingAgainstBaseURL: false)!  // a user name in the address is not the paired origin
        withUser.user = "pat"
        XCTAssertThrowsError(try PagesSignIn.redemption(code: code, pairedBase: base, target: withUser.url!))
        XCTAssertNoThrow(try PagesSignIn.redemption(code: code, pairedBase: base, target: base))
        XCTAssertThrowsError(try PagesSignIn.redemption(code: code, pairedBase: withUser.url!))
    }

    func testACodeThatIsNotPlainLettersIsNeverPutInAnAddress() {
        for bad in ["", "short", "../../x/aaaaaaaaaaaaaaaaaaaa", "aaaaaaaaaaaaaaaaaaaa?x=1", "aaaaaaaaaaaaaaaaaaaa/../..",
                    "aaaaaaaaaaaaaaaaaaaa\n", String(repeating: "a", count: 200)] {
            XCTAssertThrowsError(try PagesSignIn.redemption(code: bad, pairedBase: base), bad)
        }
    }
}
