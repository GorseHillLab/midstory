import Foundation

/// The console look's colours and press states as plain numbers, so they are testable without a screen. The Mac app's
/// `ConsoleStyle.swift` turns them into SwiftUI colours. Values come from `docs/design/console-mockup.html`.
public struct ConsoleHex: Equatable, Sendable {
    public let value: UInt32
    public init(_ value: UInt32) { self.value = value }
    public var red: Double { Double((value >> 16) & 0xff) / 255 }
    public var green: Double { Double((value >> 8) & 0xff) / 255 }
    public var blue: Double { Double(value & 0xff) / 255 }

    /// WCAG relative luminance.
    public var luminance: Double {
        func lin(_ c: Double) -> Double { c <= 0.03928 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4) }
        return 0.2126 * lin(red) + 0.7152 * lin(green) + 0.0722 * lin(blue)
    }

    /// WCAG contrast ratio between two colours (1 to 21).
    public func contrast(with other: ConsoleHex) -> Double {
        let a = luminance, b = other.luminance
        return (max(a, b) + 0.05) / (min(a, b) + 0.05)
    }
}

/// A colour that differs between light and dark mode.
public struct ConsoleTone: Equatable, Sendable {
    public let light: ConsoleHex
    public let dark: ConsoleHex
    public init(light: UInt32, dark: UInt32) { self.light = ConsoleHex(light); self.dark = ConsoleHex(dark) }
    public func hex(dark isDark: Bool) -> ConsoleHex { isDark ? dark : light }
}

public enum ConsolePalette {
    // The panel (light, dark): the mockup's --steel, --steel2, --edge, --ink, --muted.
    public static let panel = ConsoleTone(light: 0xc3c8bf, dark: 0x2c302d)
    public static let panelDeep = ConsoleTone(light: 0xb2b8ae, dark: 0x232624)
    public static let panelEdge = ConsoleTone(light: 0x8a9087, dark: 0x121413)
    public static let ink = ConsoleTone(light: 0x151715, dark: 0xd9ddd4)
    public static let muted = ConsoleTone(light: 0x4b5049, dark: 0x9aa096)

    // The engraved plate and the pushbutton caps (same in both modes).
    public static let plateBackground = ConsoleHex(0x111111)
    public static let plateText = ConsoleHex(0xf2f2ec)
    public static let cap = ConsoleHex(0xe9e7de)
    public static let capEdge = ConsoleHex(0x9c9a90)
    public static let capShadow = ConsoleHex(0x5e5c55)
    public static let capText = ConsoleHex(0x111111)
    public static let amber = ConsoleHex(0xffb52e)
    public static let amberEdge = ConsoleHex(0xb77c10)
    public static let white = ConsoleHex(0xfbfaf2)
    public static let whiteEdge = ConsoleHex(0xbdbbb0)
    public static let black = ConsoleHex(0x000000)

    // The DOS screen's standard scheme.
    public static let screenBackground = ConsoleHex(0x0000aa)
    public static let screenText = ConsoleHex(0xaaaaaa)
    public static let screenHighlight = ConsoleHex(0xffffff)
    public static let screenAccent = ConsoleHex(0xffff55)
    public static let titleBarBackground = ConsoleHex(0xaaaaaa)
    public static let titleBarText = ConsoleHex(0x000000)
    public static let dialogBackground = ConsoleHex(0xaaaaaa)
    public static let dialogText = ConsoleHex(0x000000)
    public static let dialogFrame = ConsoleHex(0xffffff)
    public static let dialogAccent = ConsoleHex(0x0000aa)
    public static let listBackground = ConsoleHex(0x000000)
    public static let listText = ConsoleHex(0xaaaaaa)
    public static let buttonBackground = ConsoleHex(0x00aa00)
    public static let buttonText = ConsoleHex(0x000000)
    public static let buttonDefaultText = ConsoleHex(0xffffff)
    public static let buttonHot = ConsoleHex(0xffff55)
}

/// How a pushbutton or a DOS button looks in one state: how far it has moved down (its travel) and how big its shadow is.
public struct ConsolePress: Equatable, Sendable {
    public let travel: Double
    public let shadow: Double

    /// `reduceMotion`: no movement, but the shadow still shrinks so the press stays visible.
    public static func pushbutton(pressed: Bool, reduceMotion: Bool = false) -> ConsolePress {
        guard pressed else { return ConsolePress(travel: 0, shadow: 7) }
        return ConsolePress(travel: reduceMotion ? 0 : 6, shadow: 1)
    }

    /// The DOS button's shadow is a hard black offset; pressing moves the button onto it.
    public static func dosButton(pressed: Bool, reduceMotion: Bool = false, shadowOffset: Double = 6) -> ConsolePress {
        guard pressed else { return ConsolePress(travel: 0, shadow: shadowOffset) }
        return ConsolePress(travel: reduceMotion ? 0 : shadowOffset, shadow: 0)
    }
}

/// Which lamp a pushbutton shows.
public enum ConsoleLamp: Equatable, Sendable { case off, amber, white }
