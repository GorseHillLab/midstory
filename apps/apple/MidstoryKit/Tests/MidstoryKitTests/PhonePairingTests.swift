import XCTest
@testable import MidstoryKit

final class MemoryTokenStore: TokenStore, @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String: String] = [:]
    func token(forAccount a: String) throws -> String? { lock.lock(); defer { lock.unlock() }; return items[a] }
    func saveToken(_ t: String, forAccount a: String) throws { lock.lock(); items[a] = t; lock.unlock() }
    func deleteToken(forAccount a: String) throws { lock.lock(); items[a] = nil; lock.unlock() }
    var count: Int { lock.lock(); defer { lock.unlock() }; return items.count }
}

final class PhonePairingTests: XCTestCase {
    let code = "abcdEFGH_12345678-xyz"
    let base = URL(string: "https://mac-example.tail0000.ts.net")!

    func testAPairingLinkWithAnotherHostIsRefused() {
        for text in ["https://attacker.example.com/pair/\(code)",
                     "midstory-pair:v1?url=https://attacker.example.com&code=\(code)",
                     "https://mac-example." + "ts.net.attacker.example.com/pair/\(code)",
                     "https://evilts." + "net/pair/\(code)"] {
            XCTAssertThrowsError(try PairingPrompt.from(text), text) {
                guard case PairingLinkError.otherHost = $0 else { return XCTFail("expected otherHost for \(text): \($0)") }
            }
        }
    }

    func testATailscaleLinkGivesTheHostToShow() throws {
        let p = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
        XCTAssertEqual(p.host, "mac-example.tail0000.ts.net")
        XCTAssertEqual(p.base, base)
        XCTAssertEqual(p.code, code)
        XCTAssertTrue(p.question.contains("mac-example.tail0000.ts.net"))
        let q = try PairingPrompt.from("midstory-pair:v1?url=https://mac-example.tail0000.ts.net&code=\(code)")
        XCTAssertEqual(q, p)
    }

    func testPlainHTTPAndGarbageAreRefused() {
        XCTAssertThrowsError(try PairingPrompt.from("http://mac-example.tail0000.ts.net/pair/\(code)"))
        XCTAssertThrowsError(try PairingPrompt.from("hello"))
        XCTAssertThrowsError(try PairingPrompt.from(""))
    }

    /// Every reply comes from `address` (a Tailscale address by default), as `URLSessionTaskMetrics` would report it.
    func pairingServer(token: String, proofToken: String?, address: String? = "100.64.0.7") -> StubTransport {
        StubTransport { req in
            var r: HTTPResponse
            switch req.url.path {
            case "/api/v1/pair":
                r = reply("{\"schema\":\"midstory.api.paired/1\",\"token\":\"\(token)\",\"device_id\":\"\(Proof.deviceId(token: token))\",\"kernel\":\"0.1\",\"api\":1}")
            case "/api/v1/proof":
                let items = URLComponents(url: req.url, resolvingAgainstBaseURL: false)?.queryItems ?? []
                let c = items.first { $0.name == "c" }?.value ?? ""
                let key = proofToken ?? "wrong-token"
                r = reply("{\"schema\":\"midstory.api.proof/1\",\"proof\":\"\(Proof.expectedAnswer(token: key, challenge: c))\"}")
            default: r = reply(404, "{\"error\":\"no\"}")
            }
            r.remoteAddress = address
            return r
        }
    }

    func testAPairingRequestToAPublicAddressKeepsNoToken() async throws {
        // A stranger's public `.ts.net` name resolves to a public address (documentation range here).
        for address in ["192.0.2.10", "2001:db8::1", "100.128.0.1", nil] as [String?] {
            let t = pairingServer(token: "tok-example-pat-9999", proofToken: "tok-example-pat-9999", address: address)
            let store = MemoryTokenStore()
            let prompt = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
            do {
                _ = try await PhonePairing.pair(prompt, transport: t, store: store, deviceName: "Example phone", appVersion: "0.1.0")
                XCTFail("should not pair with \(address ?? "nil")")
            } catch let error as APIError {
                XCTAssertEqual(error, .notOnTailscale)
                XCTAssertTrue(error.localizedDescription.contains("isn't on your Tailscale network"))
            }
            XCTAssertEqual(store.count, 0)
            XCTAssertEqual(t.requests.map(\.url.path), ["/api/v1/pair"], "no proof request goes to an address that isn't Tailscale")
        }
    }

    func testAPhonePairedOnAnEarlierBuildStillGetsTheSecondQuestion() throws {
        // An earlier build never wrote the last host, and the token may be unreadable: the phone compares with the stored address.
        let stored = URL(string: "https://desk-example.tail1111.ts.net")!
        let other = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
        XCTAssertNil(other.secondQuestion(current: nil, lastHost: nil), "nothing to compare with")
        XCTAssertNotNil(other.secondQuestion(current: stored, lastHost: nil))
        XCTAssertEqual(other.steps(current: stored, lastHost: nil), 2)
        XCTAssertEqual(PairingPrompt.lastHost(stored: nil, pairedBase: stored), "desk-example.tail1111.ts.net")
        XCTAssertEqual(PairingPrompt.lastHost(stored: "", pairedBase: stored), "desk-example.tail1111.ts.net")
        XCTAssertEqual(PairingPrompt.lastHost(stored: "old-example.tail0000.ts.net", pairedBase: stored), "old-example.tail0000.ts.net")
        XCTAssertNil(PairingPrompt.lastHost(stored: nil, pairedBase: nil))
        let filled = PairingPrompt.lastHost(stored: nil, pairedBase: stored)
        XCTAssertNotNil(other.secondQuestion(current: nil, lastHost: filled), "after forgetting, the filled-in host still asks")
    }

    func testTailscaleAddressRanges() {
        let yes = ["100.64.0.0", "100.64.0.1", "100.100.1.1", "100.127.255.255", "fd7a:115c:a1e0::1", "FD7A:115C:A1E0:ab12::5",
                   "fd7a:115c:a1e0:ffff:ffff:ffff:ffff:ffff", "::ffff:100.64.0.1", "::ffff:100.127.255.255", "[fd7a:115c:a1e0::1]",
                   "[fd7a:115c:a1e0::1%en0]", "fd7a:115c:a1e0::1%utun3", "[::ffff:100.100.0.1]", " 100.101.102.103 "]
        let no = ["100.63.255.255", "100.128.0.0", "99.64.0.1", "101.64.0.1", "10.0.0.1", "192.0.2.1", "127.0.0.1", "8.8.8.8",
                  "fd7a:115c:a1e1::1", "fd7a:115d:a1e0::1", "fd7b:115c:a1e0::1", "fd7a:115c:a1df:ffff::1", "2001:db8::1", "::1", "::",
                  "::ffff:100.63.0.1", "::ffff:100.128.0.1", "::ffff:192.0.2.1", "::100.64.0.1", "64:ff9b::6440:1",
                  "", " ", "[]", "%en0", "garbage", "100.64.0", "100.64.0.1.5", "100.64.0.256", "100.64.0.1/10", "fd7a:115c:a1e0::/48",
                  "mac-example.tail0000.ts.net", "[100.64.0.1", "100.64.0.1]", "http://100.64.0.1", "100.64.0.1:443"]
        for a in yes { XCTAssertTrue(TailscaleAddress.isTailscale(a), a) }
        for a in no { XCTAssertFalse(TailscaleAddress.isTailscale(a), a) }
        XCTAssertFalse(TailscaleAddress.isTailscale(nil))
    }

    func testPairingSendsTheCodeThenProvesTheServerThenKeepsTheToken() async throws {
        let token = "tok-example-pat-9999"
        let t = pairingServer(token: token, proofToken: token)
        let store = MemoryTokenStore()
        let prompt = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
        let phone = try await PhonePairing.pair(prompt, transport: t, store: store, deviceName: "Example phone", appVersion: "0.1.0")
        XCTAssertEqual(phone.base, base)
        XCTAssertEqual(try store.token(forAccount: PhonePairing.account(for: base)), token)
        XCTAssertEqual(t.requests.map(\.url.path), ["/api/v1/pair", "/api/v1/proof"])
        let body = try JSONSerialization.jsonObject(with: XCTUnwrap(t.requests[0].body)) as? [String: String]
        XCTAssertEqual(body?["platform"], "iphone")
        XCTAssertEqual(body?["code"], code)
        for r in t.requests {
            XCTAssertNil(r.header("Authorization"), "no token is sent before the server has proved itself")
            XCTAssertNil(r.header("Cookie"))
            XCTAssertNil(r.header("Origin"))
        }
    }

    func testAServerThatFailsTheProofGetsNoTokenAndLeavesNoneBehind() async throws {
        let t = pairingServer(token: "tok-example-pat-9999", proofToken: nil)
        let store = MemoryTokenStore()
        let prompt = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
        do {
            _ = try await PhonePairing.pair(prompt, transport: t, store: store, deviceName: "Example phone", appVersion: "0.1.0")
            XCTFail("should not pair")
        } catch let error as APIError {
            XCTAssertEqual(error, .pairingNotProven)
            let words = error.localizedDescription
            XCTAssertFalse(words.contains("no secret was sent"), "the one-time code was sent")
            XCTAssertTrue(words.contains("one-time pairing code was already sent"))
            XCTAssertTrue(words.contains("midstory lookout devices"))
        }
        XCTAssertEqual(store.count, 0)
        XCTAssertNil(t.requests.compactMap { $0.header("Authorization") }.first)
    }

    func testAnyFailureOfTheProofStepGivesTheSameMessage() async throws {
        let token = "tok-example-pat-9999"
        let failures: [@Sendable (HTTPRequest) throws -> HTTPResponse] = [
            { req in
                if req.url.path == "/api/v1/proof" { return reply(404, "{\"error\":\"no\"}") }
                return reply("{\"schema\":\"midstory.api.paired/1\",\"token\":\"\(token)\",\"device_id\":\"\(Proof.deviceId(token: token))\",\"kernel\":\"0.1\",\"api\":1}")
            },
            { req in
                if req.url.path == "/api/v1/proof" { return reply("not json") }
                return reply("{\"schema\":\"midstory.api.paired/1\",\"token\":\"\(token)\",\"device_id\":\"\(Proof.deviceId(token: token))\",\"kernel\":\"0.1\",\"api\":1}")
            },
            { req in
                if req.url.path == "/api/v1/proof" { throw URLError(.networkConnectionLost) }
                return reply("{\"schema\":\"midstory.api.paired/1\",\"token\":\"\(token)\",\"device_id\":\"\(Proof.deviceId(token: token))\",\"kernel\":\"0.1\",\"api\":1}")
            },
        ]
        for handler in failures {
            let store = MemoryTokenStore()
            let prompt = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
            do {
                _ = try await PhonePairing.pair(prompt, transport: StubTransport { var r = try handler($0); r.remoteAddress = "100.64.0.7"; return r }, store: store, deviceName: "Example phone", appVersion: "0.1.0")
                XCTFail("should not pair")
            } catch let error as APIError {
                XCTAssertEqual(error, .pairingNotProven)
            }
            XCTAssertEqual(store.count, 0)
        }
    }

    func testThePromptSaysItReplacesTheCurrentMacAndShowsBothTailnets() throws {
        let prompt = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
        let fresh = prompt.message(replacing: nil)
        XCTAssertFalse(fresh.contains("replaces"))
        XCTAssertTrue(fresh.contains("tail0000.ts" + ".net"))
        let current = URL(string: "https://desk-example.tail1111.ts.net")!
        let replace = prompt.message(replacing: current)
        XCTAssertTrue(replace.contains("This replaces"))
        XCTAssertTrue(replace.contains("desk-example.tail1111.ts.net"))
        XCTAssertTrue(replace.contains("tail1111.ts" + ".net"))
        XCTAssertTrue(replace.contains("mac-example.tail0000.ts.net"))
        XCTAssertFalse(prompt.message(replacing: base).contains("replaces"), "pairing the same Mac again replaces nothing")
        XCTAssertEqual(PairingPrompt.tailnet(of: "mac-example.tail0000.ts.net"), "tail0000.ts" + ".net")
    }

    func testEveryPairingConfirmSaysToPairOnlyWithYourOwnMacsCode() throws {
        let prompt = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
        for current in [nil, base, URL(string: "https://desk-example.tail1111.ts.net")] as [URL?] {
            XCTAssertTrue(prompt.message(replacing: current).contains("Pair only with a code your own Mac is showing right now"))
        }
    }

    func testFirstPairingIsOneStepWithTheWarning() throws {
        let prompt = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
        XCTAssertEqual(prompt.steps(current: nil, lastHost: nil), 1)
        XCTAssertNil(prompt.secondQuestion(current: nil, lastHost: nil))
        XCTAssertTrue(prompt.message(replacing: nil).contains(PairingPrompt.ownMacWarning))
    }

    func testSameTailnetIsOneStep() throws {
        let prompt = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
        let sameTailnet = URL(string: "https://desk-example.tail0000.ts.net")!
        XCTAssertEqual(prompt.steps(current: sameTailnet, lastHost: nil), 1)
        XCTAssertEqual(prompt.steps(current: nil, lastHost: "desk-example.tail0000.ts.net"), 1, "the last pairing counts after Forget")
        XCTAssertEqual(prompt.steps(current: base, lastHost: nil), 1, "the same Mac again")
    }

    func testDifferentTailnetIsTwoStepsAndNamesBoth() throws {
        let prompt = try PairingPrompt.from("https://mac-example.tail0000.ts.net/pair/\(code)")
        let other = URL(string: "https://desk-example.tail1111.ts.net")!
        XCTAssertEqual(prompt.steps(current: other, lastHost: nil), 2)
        XCTAssertEqual(prompt.steps(current: nil, lastHost: "desk-example.tail1111.ts.net"), 2, "a forgotten Mac's tailnet still counts")
        let second = try XCTUnwrap(prompt.secondQuestion(current: other, lastHost: nil))
        XCTAssertTrue(second.contains("tail0000.ts" + ".net"))
        XCTAssertTrue(second.contains("tail1111.ts" + ".net"))
        // The current pairing wins over an older last one.
        XCTAssertEqual(prompt.steps(current: base, lastHost: "desk-example.tail1111.ts.net"), 1)
    }

    func testPairingADifferentMacDeletesTheOldToken() async {
        let effects = RecordingEffects()
        let old = URL(string: "https://desk-example.tail1111.ts.net")!
        await PhoneForgetting.replace(old: old, with: base, effects: effects)
        XCTAssertEqual(effects.calls, ["cancel", "delete https://desk-example.tail1111.ts.net", "clear web view"],
                       "pairing a different Mac clears the web view's data for the old one")
        let same = RecordingEffects()
        await PhoneForgetting.replace(old: base, with: base, effects: same)
        XCTAssertEqual(same.calls, [], "the same Mac again: the new token must not be deleted")
        await PhoneForgetting.replace(old: nil, with: base, effects: same)
        XCTAssertEqual(same.calls, [])
    }

    // MARK: midstory:// links

    func testAppLinks() {
        let id = DemoLookout.questionId
        XCTAssertEqual(AppLink.parse("midstory://asks/\(id)"), .ask(id))
        XCTAssertEqual(AppLink.parse("midstory://"), .waitingList)
        XCTAssertEqual(AppLink.parse("midstory:///"), .waitingList)
        XCTAssertEqual(AppLink.parse("MIDSTORY://asks/\(id)"), .ask(id))
    }

    func testOtherLinksAreRefused() {
        let id = DemoLookout.questionId
        for text in ["midstory://asks/", "midstory://asks/not-an-id", "midstory://asks/\(id)/extra", "midstory://asks/\(id)?x=1",
                     "midstory://asks/\(id)#frag", "midstory://pair/\(id)", "midstory://example.com/asks/\(id)", "midstory://user@asks/\(id)",
                     "midstory://asks:99/\(id)", "https://asks/\(id)", "midstory://settings", "midstory:///asks/\(id)"] {
            XCTAssertNil(AppLink.parse(text), text)
        }
    }
}
