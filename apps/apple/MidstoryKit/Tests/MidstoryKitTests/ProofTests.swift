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

    func testKnownVector() {
        // SHA-256("abc") is a published test value, so the token hash step is pinned.
        XCTAssertTrue(Proof.tokenHash("abc").hasPrefix("ba7816bf8f01cfea"))
        XCTAssertEqual(Proof.tokenHash("abc").count, 64)
    }
}
