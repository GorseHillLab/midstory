import XCTest
@testable import MidstoryKit

final class LookoutPortTests: XCTestCase {
    func testDefaultWhenNothingIsSet() {
        XCTAssertEqual(LookoutPort.read(fromConfig: ""), 8765)
        XCTAssertEqual(LookoutPort.read(fromConfig: "[general]\nport = 1234\n"), 8765, "another table's port is not the Lookout's")
    }

    func testReadsThePortOfTheLookoutTable() {
        XCTAssertEqual(LookoutPort.read(fromConfig: "[general]\nzone = \"UTC\"\n\n[lookout]\nhost = \"127.0.0.1\"\nport = 8791  # my own\n[other]\nport = 5\n"), 8791)
        XCTAssertEqual(LookoutPort.read(fromConfig: "[lookout] # the phone app\nport=9000"), 9000)
    }

    func testBadValuesGiveTheDefault() {
        XCTAssertEqual(LookoutPort.read(fromConfig: "[lookout]\nport = \"x\""), 8765)
        XCTAssertEqual(LookoutPort.read(fromConfig: "[lookout]\nport = 70000"), 8765)
        XCTAssertEqual(LookoutPort.read(fromConfig: "[lookout.more]\nport = 9000"), 8765)
    }
}
