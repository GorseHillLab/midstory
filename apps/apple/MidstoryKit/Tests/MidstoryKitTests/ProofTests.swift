import XCTest
@testable import MidstoryKit

final class ProofTests: XCTestCase {
    let token = "tok-example-pat-0001"

    func testRightHMACAccepted() {
        let c = Proof.makeChallenge()
        XCTAssertTrue(Proof.verify(token: token, challenge: c, answer: Proof.expectedAnswer(token: token, challenge: c)))
    }

    func testWrongHMACRefused() {
        let c = Proof.makeChallenge()
        XCTAssertFalse(Proof.verify(token: token, challenge: c, answer: Proof.expectedAnswer(token: "other-token", challenge: c)))
        XCTAssertFalse(Proof.verify(token: token, challenge: c, answer: Proof.expectedAnswer(token: token, challenge: "different")))
        XCTAssertFalse(Proof.verify(token: token, challenge: c, answer: ""))
        XCTAssertFalse(Proof.verify(token: token, challenge: c, answer: "zz" + String(repeating: "0", count: 62)))
        XCTAssertFalse(Proof.verify(token: token, challenge: c, answer: String(Proof.expectedAnswer(token: token, challenge: c).dropLast())))
    }

    func testChallengesAreRandom() {
        XCTAssertNotEqual(Proof.makeChallenge(), Proof.makeChallenge())
        XCTAssertEqual(Proof.makeChallenge().count, 64)
    }

    /// The server's `api.proof_for` for an invented token, kept in tests/fixtures/proof-vector.json, which
    /// tests/test_lookout_api.py checks against the Python code; so both sides keep computing the same HMAC.
    func testProofMatchesTheServer() throws {
        var url = URL(fileURLWithPath: #filePath)
        var file: URL?
        for _ in 0..<8 {
            url.deleteLastPathComponent()
            let candidate = url.appendingPathComponent("tests/fixtures/proof-vector.json")
            if FileManager.default.fileExists(atPath: candidate.path) { file = candidate; break }
        }
        guard let file else { throw XCTSkip("tests/fixtures/proof-vector.json isn't reachable from this checkout") }
        let vector = try JSONDecoder().decode([String: String].self, from: Data(contentsOf: file))
        let (token, challenge, expected) = (vector["token"] ?? "", vector["challenge"] ?? "", vector["proof"] ?? "")
        XCTAssertEqual(token, self.token)
        XCTAssertEqual(Proof.expectedAnswer(token: token, challenge: challenge), expected)
        XCTAssertTrue(Proof.verify(token: token, challenge: challenge, answer: expected))
        XCTAssertEqual(Proof.deviceId(token: token), String(Proof.tokenHash(token).prefix(8)))
    }

    func testKnownVector() {
        // SHA-256("abc") is a published test value, so the token hash step is pinned.
        XCTAssertTrue(Proof.tokenHash("abc").hasPrefix("ba7816bf8f01cfea"))
        XCTAssertEqual(Proof.tokenHash("abc").count, 64)
    }
}
