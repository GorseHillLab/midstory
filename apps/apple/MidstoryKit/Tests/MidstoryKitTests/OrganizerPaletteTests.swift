import XCTest
@testable import MidstoryKit

final class OrganizerPaletteTests: XCTestCase {
    private let concrete: [OrganizerTheme] = [.classic, .backlight, .paper, .night, .amber]

    func testHexComponents() {
        let c = OrganizerHex(0xff8000)
        XCTAssertEqual(c.red, 1, accuracy: 0.001)
        XCTAssertEqual(c.green, 128.0 / 255, accuracy: 0.001)
        XCTAssertEqual(c.blue, 0, accuracy: 0.001)
    }

    func testWCAGExtremes() {
        XCTAssertEqual(OrganizerHex(0x000000).contrast(with: OrganizerHex(0xffffff)), 21, accuracy: 0.001)
        XCTAssertEqual(OrganizerHex(0x777777).contrast(with: OrganizerHex(0x777777)), 1, accuracy: 0.001)
    }

    func testValuesMatchLookDotMd() {
        let c = OrganizerPalette.classic, b = OrganizerPalette.backlight, p = OrganizerPalette.paper
        let n = OrganizerPalette.night, a = OrganizerPalette.amber
        XCTAssertEqual([c.ink, b.ink, p.ink, n.ink, a.ink].map(\.value), [0x22281E, 0x0D2B27, 0x1C1C1A, 0xC9D8BE, 0xFFB238])
        XCTAssertEqual([c.ink2, b.ink2, p.ink2, n.ink2, a.ink2].map(\.value), [0x3A4434, 0x1D4A43, 0x4A4A44, 0xA9BB9D, 0xD99A32])
        XCTAssertEqual([c.screen, b.screen, p.screen, n.screen, a.screen].map(\.value), [0xC7CDBE, 0x9EE6D2, 0xF3F0E6, 0x151A14, 0x1A140C])
        XCTAssertEqual([c.strip, b.strip, p.strip, n.strip, a.strip].map(\.value), [0x2C3128, 0x143530, 0x2A2925, 0x2C3629, 0x33281A])
        XCTAssertEqual([c.stripInk, b.stripInk, p.stripInk, n.stripInk, a.stripInk].map(\.value),
                       [0xC9CFBF, 0xA9D8CB, 0xC9C6BB, 0xA6B69D, 0xC99A52])
        XCTAssertEqual([c.stripOn, b.stripOn, p.stripOn, n.stripOn, a.stripOn].map(\.value),
                       [0xE4E9DB, 0xE2F7F0, 0xF3F0E6, 0xDCE8D2, 0xFFD08A])
        XCTAssertEqual([c.grid, b.grid, p.grid, n.grid, a.grid].map(\.alpha), [0.035, 0.04, 0.03, 0.04, 0.04])
        XCTAssertEqual([c.grid, b.grid, p.grid, n.grid, a.grid].map(\.hex.value), [0x22281E, 0x0D2B27, 0x1C1C1A, 0xC9D8BE, 0xFFB238])
        XCTAssertEqual([c.tint, b.tint, p.tint, n.tint, a.tint].map(\.alpha), [0.12, 0.16, 0.5, 0.04, 0.05])
        XCTAssertEqual([c.tint, b.tint, p.tint, n.tint].map(\.hex.value), [0xFFFFFF, 0xFFFFFF, 0xFFFFFF, 0xFFFFFF])
        XCTAssertEqual(a.tint.hex.value, 0xFFB238)
    }

    func testEveryContrastPairIsAtLeastFourPointFiveInEveryTheme() {
        for theme in concrete {
            let pairs = OrganizerPalette.colors(of: theme).contrastPairs
            XCTAssertEqual(pairs.map(\.number), Array(1...9))
            for pair in pairs {
                XCTAssertGreaterThanOrEqual(pair.ratio, 4.5, "\(theme) pair \(pair.number) (\(pair.name)) is \(pair.ratio)")
            }
        }
    }

    func testLowestFigurePerThemeMatchesLookDotMd() {
        let expected: [OrganizerTheme: Double] = [.classic: 6.28, .backlight: 6.96, .paper: 7.82, .night: 5.88, .amber: 5.64]
        for (theme, low) in expected {
            let lowest = OrganizerPalette.colors(of: theme).contrastPairs.map(\.ratio).min() ?? 0
            XCTAssertEqual(lowest, low, accuracy: 0.02, "\(theme)")
        }
    }

    func testSeeThroughColoursBlendPerChannelOverTheScreen() {
        let over = OrganizerColour(0xFFFFFF, alpha: 0.5).over(OrganizerHex(0x000000))
        XCTAssertEqual(over.red, 0.5, accuracy: 1e-9)
        XCTAssertEqual(over.blue, 0.5, accuracy: 1e-9)
        // Alpha 1 is the colour itself; alpha 0 is the background.
        XCTAssertEqual(OrganizerColour(0x102030, alpha: 1).over(OrganizerHex(0xffffff)), OrganizerHex(0x102030).rgb)
        XCTAssertEqual(OrganizerColour(0x102030, alpha: 0).over(OrganizerHex(0xffffff)), OrganizerHex(0xffffff).rgb)
    }

    func testSystemIsClassicInLightModeAndNightInDarkMode() {
        XCTAssertEqual(OrganizerTheme.system.colors(dark: false), OrganizerPalette.classic)
        XCTAssertEqual(OrganizerTheme.system.colors(dark: true), OrganizerPalette.night)
        XCTAssertEqual(OrganizerTheme.system.resolved(dark: true), .night)
    }

    func testAChosenThemeIgnoresTheDeviceMode() {
        for theme in concrete {
            XCTAssertEqual(theme.colors(dark: false), theme.colors(dark: true))
            XCTAssertEqual(theme.colors(dark: false), OrganizerPalette.colors(of: theme))
        }
    }

    func testThemeNamesMissingOrUnknownMeanSystem() {
        XCTAssertEqual(OrganizerTheme(name: nil), .system)
        XCTAssertEqual(OrganizerTheme(name: "neon"), .system)
        XCTAssertEqual(OrganizerTheme(name: ""), .system)
        XCTAssertEqual(OrganizerTheme(name: "amber"), .amber)
        XCTAssertEqual(OrganizerTheme.allCases.map(\.rawValue), ["system", "classic", "backlight", "paper", "night", "amber"])
        for theme in OrganizerTheme.allCases { XCTAssertEqual(OrganizerTheme(name: theme.rawValue), theme) }
    }

    func testTheSettingStartsAtSystemAndHoldsTheLastValue() {
        let setting = OrganizerThemeSetting()
        XCTAssertEqual(setting.current, .system)
        setting.current = .paper
        XCTAssertEqual(setting.current, .paper)
    }

    func testTypeNeverGoesBelowTheMinimumSizes() {
        XCTAssertEqual(OrganizerType.displaySize(16), 24)
        XCTAssertEqual(OrganizerType.displaySize(32), 32)
        XCTAssertEqual(OrganizerType.labelSize(11), 13)
        XCTAssertEqual(OrganizerType.labelSize(18), 18)
        XCTAssertEqual(OrganizerType.labelFont, "AtkinsonHyperlegible-Bold")
        XCTAssertEqual(OrganizerType.displayFont, "DotGothic16-Regular")
        XCTAssertEqual(OrganizerType.bodySize(11), 13)
        XCTAssertEqual(OrganizerType.bodySize(15), 15)
    }

    func testTheFontFilesNamedHereAreTheOnesInTheFontsFolder() {
        // apps/apple/MidstoryKit/Tests/MidstoryKitTests/<this file> → apps/apple/Fonts
        var fonts = URL(fileURLWithPath: #filePath)
        for _ in 0..<4 { fonts.deleteLastPathComponent() }
        fonts.appendPathComponent("Fonts")
        for name in OrganizerType.fontFiles + OrganizerType.licenceFiles {
            XCTAssertTrue(FileManager.default.fileExists(atPath: fonts.appendingPathComponent(name).path), name)
        }
    }
}

final class SummaryThemeTests: XCTestCase {
    private func summary(_ extra: String) throws -> SummaryResponse {
        let json = "{\"schema\":\"midstory.api.summary/1\",\"waiting\":0,\"blocking\":0,\"status\":\"\",\"all_well\":true,\"newest_change\":null\(extra)}"
        return try APICodec.decode(SummaryResponse.self, from: Data(json.utf8))
    }

    func testTheThemeIsOptionalAndMissingMeansSystem() throws {
        let s = try summary("")
        XCTAssertNil(s.theme)
        XCTAssertEqual(s.organizerTheme, .system)
    }

    func testAKnownThemeIsRead() throws {
        XCTAssertEqual(try summary(",\"theme\":\"night\"").organizerTheme, .night)
        XCTAssertEqual(try summary(",\"theme\":\"amber\"").organizerTheme, .amber)
    }

    func testAnUnknownThemeMeansSystem() throws {
        XCTAssertEqual(try summary(",\"theme\":\"neon\"").organizerTheme, .system)
    }
}
