import XCTest
@testable import MidstoryKit

final class ConsolePaletteTests: XCTestCase {
    func testPanelColoursMatchTheMockup() {
        XCTAssertEqual(ConsolePalette.panel.light.value, 0xc3c8bf)
        XCTAssertEqual(ConsolePalette.panel.dark.value, 0x2c302d)
        XCTAssertEqual(ConsolePalette.screenBackground.value, 0x0000aa)
        XCTAssertEqual(ConsolePalette.panel.hex(dark: true), ConsolePalette.panel.dark)
        XCTAssertEqual(ConsolePalette.panel.hex(dark: false), ConsolePalette.panel.light)
    }

    func testHexComponents() {
        let c = ConsoleHex(0xff8000)
        XCTAssertEqual(c.red, 1, accuracy: 0.001)
        XCTAssertEqual(c.green, 128.0 / 255, accuracy: 0.001)
        XCTAssertEqual(c.blue, 0, accuracy: 0.001)
    }

    func testTextStaysReadable() {
        let p = ConsolePalette.self
        XCTAssertGreaterThan(p.ink.light.contrast(with: p.panel.light), 7)
        XCTAssertGreaterThan(p.ink.dark.contrast(with: p.panel.dark), 7)
        XCTAssertGreaterThan(p.muted.light.contrast(with: p.panel.light), 4.5)
        XCTAssertGreaterThan(p.muted.dark.contrast(with: p.panel.dark), 4.5)
        XCTAssertGreaterThan(p.plateText.contrast(with: p.plateBackground), 7)
        XCTAssertGreaterThan(p.capText.contrast(with: p.cap), 7)
        XCTAssertGreaterThan(p.capText.contrast(with: p.amber), 7)
        XCTAssertGreaterThan(p.screenText.contrast(with: p.screenBackground), 4.5)
        XCTAssertGreaterThan(p.screenHighlight.contrast(with: p.screenBackground), 7)
        XCTAssertGreaterThan(p.titleBarText.contrast(with: p.titleBarBackground), 7)
        XCTAssertGreaterThan(p.dialogText.contrast(with: p.dialogBackground), 7)
        XCTAssertGreaterThan(p.listText.contrast(with: p.listBackground), 7)
        XCTAssertGreaterThan(p.buttonText.contrast(with: p.buttonBackground), 4.5)
    }

    func testPushbuttonPressMovesDownAndShrinksItsShadow() {
        let up = ConsolePress.pushbutton(pressed: false), down = ConsolePress.pushbutton(pressed: true)
        XCTAssertEqual(up.travel, 0)
        XCTAssertGreaterThan(down.travel, 0)
        XCTAssertLessThan(down.shadow, up.shadow)
    }

    func testReduceMotionRemovesTheMovementButKeepsTheShadowChange() {
        let down = ConsolePress.pushbutton(pressed: true, reduceMotion: true)
        XCTAssertEqual(down.travel, 0)
        XCTAssertLessThan(down.shadow, ConsolePress.pushbutton(pressed: false).shadow)
        let dos = ConsolePress.dosButton(pressed: true, reduceMotion: true)
        XCTAssertEqual(dos.travel, 0)
        XCTAssertEqual(dos.shadow, 0)
    }

    func testDosButtonPressesIntoItsShadow() {
        let up = ConsolePress.dosButton(pressed: false), down = ConsolePress.dosButton(pressed: true)
        XCTAssertEqual(down.travel, up.shadow)
        XCTAssertEqual(down.shadow, 0)
    }
}
