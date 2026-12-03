import Foundation

/// The organizer look's colours as plain numbers, so they are testable without a screen. The Mac and iPhone apps turn them into
/// SwiftUI colours (`OrganizerStyle.swift` in each). Every value is copied from `docs/design/look.md`, "Colour and themes".

/// A colour as 0xRRGGBB, with the WCAG helpers.
public struct OrganizerHex: Equatable, Sendable {
    public let value: UInt32
    public init(_ value: UInt32) { self.value = value }
    public var red: Double { Double((value >> 16) & 0xff) / 255 }
    public var green: Double { Double((value >> 8) & 0xff) / 255 }
    public var blue: Double { Double(value & 0xff) / 255 }
    public var rgb: OrganizerRGB { OrganizerRGB(red: red, green: green, blue: blue) }

    /// WCAG relative luminance.
    public var luminance: Double { rgb.luminance }

    /// WCAG contrast ratio between two colours (1 to 21).
    public func contrast(with other: OrganizerHex) -> Double { rgb.contrast(with: other.rgb) }
}

/// A colour as three unrounded channels (0 to 1): what a see-through colour becomes once it is blended over the screen.
public struct OrganizerRGB: Equatable, Sendable {
    public let red: Double, green: Double, blue: Double
    public init(red: Double, green: Double, blue: Double) { self.red = red; self.green = green; self.blue = blue }

    public var luminance: Double {
        func lin(_ c: Double) -> Double { c <= 0.03928 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4) }
        return 0.2126 * lin(red) + 0.7152 * lin(green) + 0.0722 * lin(blue)
    }

    public func contrast(with other: OrganizerRGB) -> Double {
        let a = luminance, b = other.luminance
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }
}

/// A colour with an alpha (`--grid`, `--tint`). Blending is `colour × a + background × (1 − a)`, per channel, with no rounding,
/// as the mockup's script does.
public struct OrganizerColour: Equatable, Sendable {
    public let hex: OrganizerHex
    public let alpha: Double
    public init(_ value: UInt32, alpha: Double = 1) { hex = OrganizerHex(value); self.alpha = alpha }

    public func over(_ background: OrganizerHex) -> OrganizerRGB {
        let c = hex.rgb, b = background.rgb, a = alpha
        return OrganizerRGB(red: c.red * a + b.red * (1 - a), green: c.green * a + b.green * (1 - a), blue: c.blue * a + b.blue * (1 - a))
    }
}

/// The eight roles of one theme (`look.md`'s table). Native screens use `grid` only if they draw it at all.
public struct OrganizerColors: Equatable, Sendable {
    public let ink: OrganizerHex
    public let ink2: OrganizerHex
    public let screen: OrganizerHex
    public let strip: OrganizerHex
    public let stripInk: OrganizerHex
    public let stripOn: OrganizerHex
    public let grid: OrganizerColour
    public let tint: OrganizerColour

    /// One row of `look.md`'s contrast table.
    public struct Pair: Equatable, Sendable {
        public let number: Int
        public let name: String
        public let ratio: Double
    }

    /// The nine pairs of `look.md`'s contrast rule, each as its WCAG ratio. Each must be 4.5 or more in every theme.
    public var contrastPairs: [Pair] {
        let card = tint.over(screen)
        let dimmed = OrganizerColour(ink.value, alpha: 0.85).over(screen)
        return [
            Pair(number: 1, name: "ink on screen", ratio: ink.contrast(with: screen)),
            Pair(number: 2, name: "screen on ink", ratio: screen.contrast(with: ink)),
            Pair(number: 3, name: "quiet ink on screen", ratio: ink2.contrast(with: screen)),
            Pair(number: 4, name: "ink on card", ratio: ink.rgb.contrast(with: card)),
            Pair(number: 5, name: "quiet ink on card", ratio: ink2.rgb.contrast(with: card)),
            Pair(number: 6, name: "dimmed second card", ratio: dimmed.contrast(with: screen.rgb)),
            Pair(number: 7, name: "strip labels on strip", ratio: stripInk.contrast(with: strip)),
            Pair(number: 8, name: "current label on strip", ratio: stripOn.contrast(with: strip)),
            Pair(number: 9, name: "strip on count badge", ratio: strip.contrast(with: stripOn)),
        ]
    }
}

/// The five themes plus "Match the system". The Lookout holds one theme for every paired device (the summary's `theme`); `system`
/// differs by device, because each follows its own light or dark mode.
public enum OrganizerTheme: String, CaseIterable, Equatable, Sendable {
    case system, classic, backlight, paper, night, amber

    /// Missing or unknown means `system`.
    public init(name: String?) { self = name.flatMap { OrganizerTheme(rawValue: $0) } ?? .system }

    /// The theme the colours come from: `system` is Classic in light mode and Night in dark mode.
    public func resolved(dark: Bool) -> OrganizerTheme { self == .system ? (dark ? .night : .classic) : self }

    public func colors(dark: Bool) -> OrganizerColors { OrganizerPalette.colors(of: resolved(dark: dark)) }
}

public enum OrganizerPalette {
    private static func theme(_ ink: UInt32, _ ink2: UInt32, _ screen: UInt32, _ strip: UInt32, _ stripInk: UInt32, _ stripOn: UInt32,
                              grid: OrganizerColour, tint: OrganizerColour) -> OrganizerColors {
        OrganizerColors(ink: OrganizerHex(ink), ink2: OrganizerHex(ink2), screen: OrganizerHex(screen), strip: OrganizerHex(strip),
                        stripInk: OrganizerHex(stripInk), stripOn: OrganizerHex(stripOn), grid: grid, tint: tint)
    }

    public static let classic = theme(0x22281E, 0x3A4434, 0xC7CDBE, 0x2C3128, 0xC9CFBF, 0xE4E9DB,
                                      grid: OrganizerColour(0x22281E, alpha: 0.035), tint: OrganizerColour(0xFFFFFF, alpha: 0.12))
    public static let backlight = theme(0x0D2B27, 0x1D4A43, 0x9EE6D2, 0x143530, 0xA9D8CB, 0xE2F7F0,
                                        grid: OrganizerColour(0x0D2B27, alpha: 0.04), tint: OrganizerColour(0xFFFFFF, alpha: 0.16))
    public static let paper = theme(0x1C1C1A, 0x4A4A44, 0xF3F0E6, 0x2A2925, 0xC9C6BB, 0xF3F0E6,
                                    grid: OrganizerColour(0x1C1C1A, alpha: 0.03), tint: OrganizerColour(0xFFFFFF, alpha: 0.5))
    public static let night = theme(0xC9D8BE, 0xA9BB9D, 0x151A14, 0x2C3629, 0xA6B69D, 0xDCE8D2,
                                    grid: OrganizerColour(0xC9D8BE, alpha: 0.04), tint: OrganizerColour(0xFFFFFF, alpha: 0.04))
    public static let amber = theme(0xFFB238, 0xD99A32, 0x1A140C, 0x33281A, 0xC99A52, 0xFFD08A,
                                    grid: OrganizerColour(0xFFB238, alpha: 0.04), tint: OrganizerColour(0xFFB238, alpha: 0.05))

    /// The colours of a concrete theme. `system` has none of its own: ask `OrganizerTheme.colors(dark:)`, which resolves it.
    public static func colors(of theme: OrganizerTheme) -> OrganizerColors {
        switch theme {
        case .classic, .system: return classic
        case .backlight: return backlight
        case .paper: return paper
        case .night: return night
        case .amber: return amber
        }
    }
}

/// The theme the apps' own screens are drawn in right now. The summary sets it; before the app has a summary it is `system`.
/// A colour that resolves late (a dynamic `UIColor` or `NSColor`) reads it, so it may be read from any thread.
public final class OrganizerThemeSetting: @unchecked Sendable {
    public static let shared = OrganizerThemeSetting()
    private let lock = NSLock()
    private var theme = OrganizerTheme.system
    public var current: OrganizerTheme {
        get { lock.lock(); defer { lock.unlock() }; return theme }
        set { lock.lock(); theme = newValue; lock.unlock() }
    }
}

/// The fonts and the smallest sizes the look allows (`look.md`, "Type"). Sizes are in points; the iPhone scales them with Dynamic
/// Type on top, and a font that fails to load falls back to the system font.
public enum OrganizerType {
    /// DotGothic16, the pixel font: only for a screen's big title, at 24 points or more.
    public static let displayFont = "DotGothic16-Regular"
    public static let bodyFont = "AtkinsonHyperlegible-Regular"
    /// Atkinson Hyperlegible Bold: tabs, card titles, buttons, badges and other bold text.
    public static let labelFont = "AtkinsonHyperlegible-Bold"
    /// The TrueType files bundled in both apps (`apps/apple/Fonts/`), with the licence files that must ship beside them.
    public static let fontFiles = ["DotGothic16-Regular.ttf", "AtkinsonHyperlegible-Regular.ttf", "AtkinsonHyperlegible-Bold.ttf"]
    public static let licenceFiles = ["OFL-DotGothic16.txt", "OFL-AtkinsonHyperlegible.txt"]

    /// DotGothic16 is drawn on a 16-unit grid of square dots; below 24 points the dots fall between pixels and blur.
    public static let displayFloor = 24.0
    public static func displaySize(_ size: Double) -> Double { max(displayFloor, size) }
    /// Atkinson Hyperlegible Bold (tabs, card titles, buttons, badges) is never smaller than 13 points.
    public static func labelSize(_ size: Double) -> Double { max(13, size) }
    /// Atkinson Hyperlegible (everything else) is never smaller than 13 points.
    public static func bodySize(_ size: Double) -> Double { max(13, size) }
}
