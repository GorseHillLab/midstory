import SwiftUI
import AppKit
import MidstoryKit

// The console look for the Mac app's own screens, matching the Lookout's pages (docs/design/console-mockup.html): grey-green panel,
// black engraved plates, square pushbuttons with deep travel, and a DOS text-mode screen with grey dialogs and green buttons.
// Colours and press states come from MidstoryKit's `ConsolePalette` (tested there). No font files: the system monospaced font
// is the screen's and the bold condensed system font is the engraving. No sound, no glow, nothing at the bottom.
// Menus are not styled: the app menu and the menu bar extra stay ordinary macOS menus.

extension Color {
    init(_ hex: ConsoleHex) { self.init(.sRGB, red: hex.red, green: hex.green, blue: hex.blue, opacity: 1) }

    /// A colour that follows light and dark mode.
    init(_ tone: ConsoleTone) {
        self.init(nsColor: NSColor(name: nil) { appearance in
            let dark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
            let hex = tone.hex(dark: dark)
            return NSColor(srgbRed: hex.red, green: hex.green, blue: hex.blue, alpha: 1)
        })
    }
}

enum Console {
    static let panel = Color(ConsolePalette.panel)
    static let panelDeep = Color(ConsolePalette.panelDeep)
    static let panelEdge = Color(ConsolePalette.panelEdge)
    static let ink = Color(ConsolePalette.ink)
    static let muted = Color(ConsolePalette.muted)
    static let bezel = Color(ConsoleHex(0x1c1e1c))

    /// The monospaced screen font.
    static func screen(_ size: CGFloat = 15, bold: Bool = false) -> Font {
        .system(size: size, weight: bold ? .bold : .regular, design: .monospaced)
    }
    /// The bold legend font for plates and keys; callers add `.fontWidth(.condensed)`.
    static func legend(_ size: CGFloat = 13) -> Font { .system(size: size, weight: .bold) }
}

/// The black engraved plate: small capitals in the condensed font on black.
struct ConsolePlate: View {
    let text: String
    var body: some View {
        Text(text.uppercased())
            .font(Console.legend(13)).fontWidth(.condensed).tracking(1.1)
            .foregroundStyle(Color(ConsolePalette.plateText))
            .padding(.horizontal, 9).padding(.vertical, 5)
            .background(Color(ConsolePalette.plateBackground), in: RoundedRectangle(cornerRadius: 2))
    }
}

/// The square illuminated pushbutton: it moves down when pressed and its shadow shrinks. Reduce Motion turns the movement off
/// (the shadow still changes); Increase Contrast adds a black edge.
struct ConsolePushbuttonStyle: ButtonStyle {
    var lamp: ConsoleLamp = .off
    func makeBody(configuration: Configuration) -> some View { Face(configuration: configuration, lamp: lamp) }

    private struct Face: View {
        let configuration: Configuration
        let lamp: ConsoleLamp
        @Environment(\.accessibilityReduceMotion) private var reduceMotion
        @Environment(\.colorSchemeContrast) private var contrast
        @Environment(\.isEnabled) private var enabled

        var body: some View {
            let press = ConsolePress.pushbutton(pressed: configuration.isPressed, reduceMotion: reduceMotion)
            let fill = lamp == .amber ? ConsolePalette.amber : (lamp == .white ? ConsolePalette.white : ConsolePalette.cap)
            let edge = lamp == .amber ? ConsolePalette.amberEdge : (lamp == .white ? ConsolePalette.whiteEdge : ConsolePalette.capEdge)
            let shape = RoundedRectangle(cornerRadius: 3)
            configuration.label
                .font(Console.legend(15)).fontWidth(.condensed).tracking(0.9)
                .foregroundStyle(Color(ConsolePalette.capText))
                .multilineTextAlignment(.center)
                .padding(.horizontal, 12).padding(.vertical, 6)
                .frame(minWidth: 44, minHeight: 44)
                .background(Color(fill), in: shape)
                .overlay(shape.strokeBorder(contrast == .increased ? Color.black : Color(edge), lineWidth: contrast == .increased ? 2 : 1))
                .background(alignment: .top) {
                    shape.fill(Color.black).offset(y: press.shadow + 1)
                        .overlay(shape.fill(Color(ConsolePalette.capShadow)).offset(y: press.shadow))
                }
                .offset(y: press.travel)
                .padding(.bottom, 9)
                .opacity(enabled ? 1 : 0.55)
                .contentShape(Rectangle())
                .animation(reduceMotion ? nil : .linear(duration: 0.05), value: configuration.isPressed)
        }
    }
}

/// The DOS button: green with a hard black shadow, and it presses into the shadow. `isDefault` shows white text.
struct DOSButtonStyle: ButtonStyle {
    var isDefault = false
    func makeBody(configuration: Configuration) -> some View { Face(configuration: configuration, isDefault: isDefault) }

    private struct Face: View {
        let configuration: Configuration
        let isDefault: Bool
        @Environment(\.accessibilityReduceMotion) private var reduceMotion
        @Environment(\.colorSchemeContrast) private var contrast
        @Environment(\.isEnabled) private var enabled

        var body: some View {
            let press = ConsolePress.dosButton(pressed: configuration.isPressed, reduceMotion: reduceMotion)
            configuration.label
                .font(Console.screen(15))
                .foregroundStyle(Color(isDefault ? ConsolePalette.buttonDefaultText : ConsolePalette.buttonText))
                .padding(.horizontal, 16).padding(.vertical, 6)
                .frame(minHeight: 44)
                .background(Color(ConsolePalette.buttonBackground))
                .overlay(Rectangle().strokeBorder(Color.black, lineWidth: contrast == .increased ? 2 : 0))
                .background(alignment: .topLeading) { Rectangle().fill(Color.black).offset(x: press.shadow, y: press.shadow * 0.8) }
                .offset(x: press.travel, y: press.travel * 0.8)
                .padding(.trailing, 6).padding(.bottom, 5)
                .opacity(enabled ? 1 : 0.5)
                .contentShape(Rectangle())
                .animation(reduceMotion ? nil : .linear(duration: 0.04), value: configuration.isPressed)
        }
    }
}

/// The DOS screen: a dark bezel, a grey title bar and DOS blue below. Fills the space it is given.
struct ConsoleScreen<Content: View>: View {
    let title: String
    @ViewBuilder var content: Content

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 8) {
                Text("MIDSTORY").font(Console.screen(14))
                Text("│").font(Console.screen(14)).foregroundStyle(Color(ConsolePalette.dialogAccent)).accessibilityHidden(true)
                Text(title.uppercased()).font(Console.screen(14)).lineLimit(1)
                Spacer(minLength: 0)
            }
            .foregroundStyle(Color(ConsolePalette.titleBarText))
            .padding(.horizontal, 10).padding(.vertical, 3)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(ConsolePalette.titleBarBackground))
            .accessibilityElement(children: .combine)
            .accessibilityAddTraits(.isHeader)
            content
                .font(Console.screen(15))
                .foregroundStyle(Color(ConsolePalette.screenText))
                .frame(maxWidth: .infinity, maxHeight: .infinity)
                .background(Color(ConsolePalette.screenBackground))
        }
        .padding(10)
        .background(Console.bezel, in: RoundedRectangle(cornerRadius: 6))
        .padding(14)
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Console.panel)
    }
}

/// A DOS dialog: grey, a double white frame, a hard black offset shadow, and its title cut into the top of the frame.
struct ConsoleDialog<Content: View>: View {
    var title: String?
    var maxWidth: CGFloat = 520
    @ViewBuilder var content: Content

    var body: some View {
        let frame = Rectangle()
        VStack(spacing: 10) { content }
            .font(Console.screen(15))
            .foregroundStyle(Color(ConsolePalette.dialogText))
            .padding(.horizontal, 22).padding(.top, title == nil ? 18 : 24).padding(.bottom, 18)
            .frame(maxWidth: maxWidth)
            .background(Color(ConsolePalette.dialogBackground))
            .overlay(frame.strokeBorder(Color(ConsolePalette.dialogFrame), lineWidth: 1))
            .overlay(frame.inset(by: 3).strokeBorder(Color(ConsolePalette.dialogFrame), lineWidth: 1))
            .overlay(alignment: .top) {
                if let title = title {
                    Text(title)
                        .font(Console.screen(15, bold: true))
                        .padding(.horizontal, 6)
                        .background(Color(ConsolePalette.dialogBackground))
                        .offset(y: -10)
                        .accessibilityAddTraits(.isHeader)
                }
            }
            .background(alignment: .topLeading) { frame.fill(Color.black).offset(x: 14, y: 9) }
            .padding(.trailing, 14).padding(.bottom, 9).padding(.top, 10)
            .accessibilityElement(children: .contain)
    }
}

/// A DOS message box for the top of the window: a compact dialog with one line of text and an optional button.
struct ConsoleBanner: View {
    let text: String
    var buttonTitle: String?
    var action: (() -> Void)?

    var body: some View {
        HStack(spacing: 16) {
            Text(text).font(Console.screen(14)).lineLimit(3).fixedSize(horizontal: false, vertical: true)
                .foregroundStyle(Color(ConsolePalette.dialogText))
            Spacer(minLength: 0)
            if let buttonTitle = buttonTitle, let action = action {
                Button(buttonTitle, action: action).buttonStyle(DOSButtonStyle())
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 8)
        .background(Color(ConsolePalette.dialogBackground))
        .overlay(Rectangle().strokeBorder(Color(ConsolePalette.dialogFrame), lineWidth: 1))
        .overlay(Rectangle().inset(by: 3).strokeBorder(Color(ConsolePalette.dialogFrame), lineWidth: 1))
        .background(alignment: .topLeading) { Rectangle().fill(Color.black).offset(x: 6, y: 5) }
        .padding(.top, 8).padding(.leading, 14).padding(.trailing, 20).padding(.bottom, 10)
        .frame(maxWidth: .infinity)
        .background(Console.panel)
        .accessibilityElement(children: .contain)
    }
}

/// The black list area inside a DOS screen.
struct ConsoleList<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 8) { content }
            .font(Console.screen(14))
            .foregroundStyle(Color(ConsolePalette.listText))
            .padding(.horizontal, 10).padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color(ConsolePalette.listBackground))
            .overlay(Rectangle().strokeBorder(Color(ConsolePalette.listText).opacity(0.35), lineWidth: 1))
    }
}
