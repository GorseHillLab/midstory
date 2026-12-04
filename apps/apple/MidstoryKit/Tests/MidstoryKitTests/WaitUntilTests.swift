import XCTest
@testable import MidstoryKit

// The Mac app gives the Lookout a moment to start after installing or restarting the services, instead of checking once and
// saying they aren't running. The waits are counted, not slept.
final class WaitUntilTests: XCTestCase {
    func testYesAtOnceNeverWaits() async {
        var sleeps = 0
        let ok = await WaitUntil.ready(timeout: 20, sleep: { _ in sleeps += 1 }) { true }
        XCTAssertTrue(ok)
        XCTAssertEqual(sleeps, 0)
    }

    func testAServiceThatComesUpOnTheFourthTryIsReady() async {
        var tries = 0, sleeps = 0
        let ok = await WaitUntil.ready(timeout: 20, every: 0.5, sleep: { _ in sleeps += 1 }) {
            tries += 1
            return tries >= 4
        }
        XCTAssertTrue(ok)
        XCTAssertEqual(tries, 4)
        XCTAssertEqual(sleeps, 3)
    }

    func testAServiceThatNeverAnswersGivesUpAfterTheTimeout() async {
        var tries = 0, slept: TimeInterval = 0
        let ok = await WaitUntil.ready(timeout: 2, every: 0.5, sleep: { slept += $0 }) {
            tries += 1
            return false
        }
        XCTAssertFalse(ok)
        XCTAssertEqual(slept, 2, accuracy: 0.001)
        XCTAssertEqual(tries, 5)  // at 0, 0.5, 1, 1.5 and 2 seconds
    }
}
