import XCTest
@testable import MidstoryKit

final class NoteLineLabelTests: XCTestCase {
    func testListMarkersGoAndNumberedToo() {
        for marker in ["-", "*", "+", "1.", "12)"] {
            XCTAssertEqual(NoteLineLabel.clean("\(marker) Send the agenda to Sam Sample"), "Send the agenda to Sam Sample", marker)
        }
        XCTAssertEqual(NoteLineLabel.clean("  - indented"), "indented")
    }

    func testBoxesAndDoneLines() {
        XCTAssertEqual(NoteLineLabel.clean("- [ ] Call Pat Example"), "Call Pat Example")
        XCTAssertEqual(NoteLineLabel.clean("- [x] Call Pat Example"), "Done: Call Pat Example")
        XCTAssertEqual(NoteLineLabel.clean("* [X] Call Pat Example"), "Done: Call Pat Example")
        XCTAssertEqual(NoteLineLabel.clean("[ ] no marker"), "no marker")
    }

    func testWikiLinks() {
        XCTAssertEqual(NoteLineLabel.clean("- [ ] [[Pat Example]]: send the Q3 numbers (due 2026-12-04)"),
                       "Pat Example: send the Q3 numbers (due 2026-12-04)")
        XCTAssertEqual(NoteLineLabel.clean("Ask [[People/Sam Sample|Sam]] and [[Example Corp]]"), "Ask Sam and Example Corp")
    }

    func testOtherTextIsLeftAlone() {
        XCTAssertEqual(NoteLineLabel.clean("Read [the guide](https://example.com) [draft]"), "Read [the guide](https://example.com) [draft]")
        XCTAssertEqual(NoteLineLabel.clean("Unclosed [[Pat"), "Unclosed [[Pat")
        XCTAssertEqual(NoteLineLabel.clean("Empty [[]] link"), "Empty [[]] link")
        XCTAssertEqual(NoteLineLabel.clean("**Bold** start"), "**Bold** start")
        XCTAssertEqual(NoteLineLabel.clean("-5 degrees"), "-5 degrees")
        XCTAssertEqual(NoteLineLabel.clean("2026 plan"), "2026 plan")
        XCTAssertEqual(NoteLineLabel.clean("[x]y not a box"), "[x]y not a box")
        XCTAssertEqual(NoteLineLabel.clean("- "), "-")
    }
}
