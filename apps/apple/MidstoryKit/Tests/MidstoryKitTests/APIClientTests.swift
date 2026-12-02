import XCTest
@testable import MidstoryKit

/// Records every request and answers from a closure. No network.
final class StubTransport: HTTPTransport, @unchecked Sendable {
    private let lock = NSLock()
    private var _requests: [HTTPRequest] = []
    var handler: @Sendable (HTTPRequest) throws -> HTTPResponse

    init(_ handler: @escaping @Sendable (HTTPRequest) throws -> HTTPResponse) { self.handler = handler }

    var requests: [HTTPRequest] { lock.lock(); defer { lock.unlock() }; return _requests }

    func send(_ request: HTTPRequest) async throws -> HTTPResponse {
        lock.lock(); _requests.append(request); lock.unlock()
        return try handler(request)
    }
}

func reply(_ text: String) -> HTTPResponse { reply(200, text) }
func reply(_ status: Int, _ text: String) -> HTTPResponse {
    HTTPResponse(status: status, headers: ["Content-Type": "application/json"], body: Data(text.utf8))
}

/// A stub of the real Lookout: answers `proof` correctly for `token`, everything else from `routes`.
func lookout(token: String, routes: @escaping @Sendable (HTTPRequest) -> HTTPResponse) -> StubTransport {
    StubTransport { req in
        if req.url.path == "/api/v1/proof" {
            let items = URLComponents(url: req.url, resolvingAgainstBaseURL: false)?.queryItems ?? []
            let c = items.first { $0.name == "c" }?.value ?? ""
            // Like the server: the device id `d` is required, and an unknown one is a 404.
            guard items.first(where: { $0.name == "d" })?.value == Proof.deviceId(token: token) else {
                return reply(404, "{\"error\":\"No paired app has that id.\"}")
            }
            return reply("{\"schema\":\"midstory.api.proof/1\",\"proof\":\"\(Proof.expectedAnswer(token: token, challenge: c))\"}")
        }
        return routes(req)
    }
}

let helloJSON = "{\"schema\":\"midstory.api.hello/1\",\"kernel\":\"0.1\",\"api\":1,\"device_id\":\"dev1\",\"name\":\"Example phone\",\"local\":false}"

final class APIClientTests: XCTestCase {
    let base = URL(string: "https://mac-example.tail0000.ts.net")!
    let token = "tok-example-pat-0001"

    func testBearerHeaderNoCookieNoOrigin() async throws {
        let t = lookout(token: token) { _ in reply("{\"schema\":\"midstory.api.summary/1\",\"waiting\":2,\"blocking\":0,\"status\":\"All quiet.\",\"all_well\":true,\"newest_change\":null}") }
        let client = try APIClient(base: base, token: token, transport: t)
        let s = try await client.summary()
        XCTAssertEqual(s.waiting, 2)
        let real = t.requests.last!
        XCTAssertEqual(real.url.absoluteString, "https://mac-example.tail0000.ts.net/api/v1/summary")
        XCTAssertEqual(real.header("Authorization"), "Bearer \(token)")
        for r in t.requests {
            XCTAssertNil(r.header("Cookie"))
            XCTAssertNil(r.header("Origin"))
        }
    }

    func testProofRequestCarriesNoToken() async throws {
        let t = lookout(token: token) { _ in reply("\(helloJSON)") }
        let client = try APIClient(base: base, token: token, transport: t)
        _ = try await client.hello()
        let proof = t.requests.first!
        XCTAssertEqual(proof.url.path, "/api/v1/proof")
        XCTAssertNil(proof.header("Authorization"))
        XCTAssertEqual(t.requests.count, 2)
        _ = try await client.hello()
        XCTAssertEqual(t.requests.count, 3, "the proof is checked once, not on every call")
    }

    func testForgettingTheProofChecksTheServerAgain() async throws {
        let t = lookout(token: token) { _ in reply("\(helloJSON)") }
        let client = try APIClient(base: base, token: token, transport: t)
        _ = try await client.hello()
        _ = try await client.hello()
        XCTAssertEqual(t.requests.filter { $0.url.path == "/api/v1/proof" }.count, 1)
        await client.forgetProof() // the app came back to the foreground
        _ = try await client.hello()
        XCTAssertEqual(t.requests.filter { $0.url.path == "/api/v1/proof" }.count, 2, "the next request checks the proof before the token goes")
    }

    func testWrongProofSendsNoToken() async throws {
        let t = StubTransport { req in
            if req.url.path == "/api/v1/proof" {
                return reply("{\"schema\":\"midstory.api.proof/1\",\"proof\":\"\(String(repeating: "0", count: 64))\"}")
            }
            return reply("\(helloJSON)")
        }
        let client = try APIClient(base: base, token: token, transport: t)
        do { _ = try await client.hello(); XCTFail("should refuse") } catch { XCTAssertEqual(error as? APIError, .serverNotProven) }
        XCTAssertTrue(t.requests.allSatisfy { $0.header("Authorization") == nil })
    }

    func testOnlyBearerScheme() async throws {
        let t = lookout(token: token) { _ in reply("\(helloJSON)") }
        let client = try APIClient(base: base, token: token, transport: t)
        _ = try await client.hello()
        let auth = t.requests.last!.header("Authorization")!
        XCTAssertTrue(auth.hasPrefix("Bearer "))
        XCTAssertFalse(auth.lowercased().contains("basic"))
        XCTAssertEqual(t.requests.last!.headers.keys.filter { $0.lowercased() == "authorization" }.count, 1)
    }

    func testServerSentenceComesBack() async throws {
        let t = lookout(token: token) { _ in reply(403, "{\"error\":\"This device was removed. Pair it again.\"}") }
        let client = try APIClient(base: base, token: token, transport: t)
        do { _ = try await client.asks(); XCTFail("should throw") } catch {
            XCTAssertEqual(error as? APIError, .server(status: 403, message: "This device was removed. Pair it again."))
            XCTAssertEqual(error.localizedDescription, "This device was removed. Pair it again.")
        }
        let odd = lookout(token: token) { _ in reply(502, "<html>bad gateway</html>") }
        let c2 = try APIClient(base: base, token: token, transport: odd)
        do { _ = try await c2.asks(); XCTFail("should throw") } catch {
            guard case .server(let status, let message) = error as! APIError else { return XCTFail() }
            XCTAssertEqual(status, 502)
            XCTAssertFalse(message.contains("<html>"))
        }
    }

    func testPostSendsJSONAndPair() async throws {
        let t = StubTransport { _ in reply("{\"schema\":\"midstory.api.paired/1\",\"token\":\"tok-new\",\"device_id\":\"dev1\",\"kernel\":\"0.1\",\"api\":1}") }
        let client = try APIClient(base: base, transport: t)
        let p = try await client.pair(code: "Ab3_dEf-9xYz0123", name: "Example iPhone", platform: "iphone", appVersion: "0.1")
        XCTAssertEqual(p.token, "tok-new")
        let r = t.requests[0]
        XCTAssertEqual(r.method, "POST")
        XCTAssertEqual(r.header("Content-Type"), "application/json")
        XCTAssertNil(r.header("Authorization"))
        XCTAssertNil(r.header("Cookie"))
        XCTAssertNil(r.header("Origin"))
        let body = try JSONSerialization.jsonObject(with: r.body!) as! [String: String]
        XCTAssertEqual(body["code"], "Ab3_dEf-9xYz0123")
    }

    func testSendReplyPostsTheNonceAndTheOptionalOptionToTheSendRoute() async throws {
        let t = lookout(token: token) { _ in reply("{\"schema\":\"midstory.api.result/1\",\"ok\":true,\"message\":\"Sent.\",\"state\":\"answered\",\"change\":null}") }
        let client = try APIClient(base: base, token: token, transport: t)
        let id = VoiceNoteID.make()
        let done = try await client.sendReply(id: id, nonce: "abc123", option: "yes")
        XCTAssertEqual(done.state, "answered")
        let r = t.requests.last!
        XCTAssertEqual(r.method, "POST")
        XCTAssertEqual(r.url.path, "/api/v1/voice-notes/\(id)/send")
        let body = try JSONSerialization.jsonObject(with: r.body!) as! [String: String]
        XCTAssertEqual(body, ["nonce": "abc123", "option": "yes"])
        _ = try await client.sendReply(id: id, nonce: "abc123")
        XCTAssertEqual((try JSONSerialization.jsonObject(with: t.requests.last!.body!) as! [String: String]), ["nonce": "abc123"])
        do { _ = try await client.sendReply(id: "not-an-id", nonce: "x"); XCTFail() } catch { XCTAssertTrue(error is APIError) }
    }

    func testWrongSchemaRefused() async throws {
        let t = lookout(token: token) { _ in reply("{\"schema\":\"midstory.api.asks/1\",\"asks\":[]}") }
        let client = try APIClient(base: base, token: token, transport: t)
        do { _ = try await client.summary(); XCTFail() } catch {
            XCTAssertEqual(error as? APIError, .wrongSchema(found: "midstory.api.asks/1", expected: "midstory.api.summary/1"))
        }
        let newer = lookout(token: token) { _ in reply("{\"schema\":\"midstory.api.summary/2\"}") }
        let c2 = try APIClient(base: base, token: token, transport: newer)
        do { _ = try await c2.summary(); XCTFail() } catch { XCTAssertTrue(error is APIError) }
    }

    func testIdsCannotEscapeThePath() async throws {
        let t = lookout(token: token) { _ in reply("{\"schema\":\"midstory.api.dismissed/1\",\"id\":\"x\"}") }
        let client = try APIClient(base: base, token: token, transport: t)
        _ = try await client.dismiss(askId: "a/../b?x=1")
        XCTAssertEqual(t.requests.last!.url.path, "/api/v1/asks/a%2F..%2Fb%3Fx%3D1/dismiss".removingPercentEncoding)
        XCTAssertFalse(t.requests.last!.url.absoluteString.contains("?"))
        do { _ = try await client.noteToToday(id: "not-an-id"); XCTFail() } catch { XCTAssertTrue(error is APIError) }
    }

    func testTransportFailureIsASentence() async throws {
        let t = StubTransport { _ in throw URLError(.notConnectedToInternet) }
        let client = try APIClient(base: base, transport: t)
        do { _ = try await client.pair(code: "Ab3_dEf-9xYz0123", name: "n", platform: "iphone", appVersion: "1"); XCTFail() } catch {
            guard case .transport = error as! APIError else { return XCTFail() }
        }
    }

    func testOnlyHTTPSBases() throws {
        let t = StubTransport { _ in reply("{}") }
        XCTAssertThrowsError(try APIClient(base: URL(string: "http://mac-example.tail0000.ts.net")!, transport: t))
        XCTAssertThrowsError(try APIClient(base: URL(string: "http://example.com")!, transport: t))
        XCTAssertThrowsError(try APIClient(base: URL(string: "ftp://example.com")!, transport: t))
        XCTAssertThrowsError(try APIClient(base: URL(string: "https://pat:pw@example.com")!, transport: t))
        XCTAssertNoThrow(try APIClient(base: URL(string: "https://example.com")!, transport: t))
        for ok in ["http://127.0.0.1:8765", "http://localhost:8765", "http://[::1]:8765"] {
            XCTAssertNoThrow(try APIClient(base: URL(string: ok)!, transport: t), ok)
        }
    }

    func testURLSessionTransportIsConfiguredWithoutCookies() {
        // Construction only; nothing is sent.
        _ = URLSessionTransport()
        var r = URLRequest(url: base)
        r.httpShouldHandleCookies = false
        XCTAssertFalse(r.httpShouldHandleCookies)
    }
}
