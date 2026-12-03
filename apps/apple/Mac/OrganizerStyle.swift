import SwiftUI
import AppKit
import CoreText
import MidstoryKit

// The organizer look for the Mac app's own screens, matching the Lookout's pages (docs/design/look.md, mockup
// docs/design/organizer-mockup.html): the screen colour behind everything, ink text, outlined cards, rounded outlined buttons
// (the main action filled) and a title tab for each screen. Colours come from MidstoryKit's `OrganizerPalette` (tested there),
// for the theme the Lookout's summary names; "Match the system" follows this Mac's light or dark appearance. Fonts: Atkinson
// Hyperlegible Bold for card titles, buttons and badges, Atkinson Hyperlegible for everything else (13 points or more), DotGothic16
// only for a big title at 24 points or more; if a font fails to load the system font is used. No sound, no glow, no animation.
// Menus are not styled: the app menu and the menu bar extra stay ordinary macOS menus.

extension Color {
    /// A colour that follows light and dark mode, and the current theme, each time it is drawn.
    init(role: @escaping (OrganizerColors) -> OrganizerHex) {
        self.init(nsColor: NSColor(name: nil) { appearance in
            let dark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
            let hex = role(OrganizerThemeSetting.shared.current.colors(dark: dark))
            return NSColor(srgbRed: hex.red, green: hex.green, blue: hex.blue, alpha: 1)
        })
    }
}

enum Organizer {
    // Computed, so a colour made after the theme changes is a new value and SwiftUI redraws with it.
    static var ink: Color { Color(role: \.ink) }
    static var ink2: Color { Color(role: \.ink2) }
    static var screen: Color { Color(role: \.screen) }
    static var strip: Color { Color(role: \.strip) }
    static var stripInk: Color { Color(role: \.stripInk) }
    /// The card fill: `--tint` laid over the screen.
    static var tint: Color {
        Color(nsColor: NSColor(name: nil) { appearance in
            let dark = appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
            let c = OrganizerThemeSetting.shared.current.colors(dark: dark).tint
            return NSColor(srgbRed: c.hex.red, green: c.hex.green, blue: c.hex.blue, alpha: c.alpha)
        })
    }

    /// Card titles, buttons and badges: Atkinson Hyperlegible Bold, never below 13 points. Falls back to the system font if it did not load.
    static func heading(_ size: CGFloat = 16) -> Font { .custom(OrganizerType.labelFont, fixedSize: CGFloat(OrganizerType.labelSize(Double(size)))) }
    /// A screen's single big title: DotGothic16, 24 points or more. Falls back to the system font if it did not load.
    static func display(_ size: CGFloat = 24) -> Font { .custom(OrganizerType.displayFont, fixedSize: CGFloat(OrganizerType.displaySize(Double(size)))) }
    /// Everything else: Atkinson Hyperlegible, never below 13 points.
    static func body(_ size: CGFloat = 15) -> Font { .custom(OrganizerType.bodyFont, fixedSize: CGFloat(OrganizerType.bodySize(Double(size)))) }
    static func bodyBold(_ size: CGFloat = 15) -> Font { .custom(OrganizerType.labelFont, fixedSize: CGFloat(OrganizerType.bodySize(Double(size)))) }

    /// Registers the bundled TTF files for this process. A file that will not load is skipped (the system font is used).
    static func registerFonts() {
        for file in OrganizerType.fontFiles {
            let name = (file as NSString).deletingPathExtension
            guard let url = Bundle.main.url(forResource: name, withExtension: "ttf") else {
                AppLog.log(.ui, "font \(file) is not in the app; the system font is used", error: true)
                continue
            }
            var error: Unmanaged<CFError>?
            if !CTFontManagerRegisterFontsForURL(url as CFURL, .process, &error) {
                // Already registered counts as loaded; anything else falls back to the system font.
                let code = error.map { CFErrorGetCode($0.takeRetainedValue()) }
                if code != CFIndex(CTFontManagerError.alreadyRegistered.rawValue) {
                    AppLog.log(.ui, "font \(file) did not load; the system font is used", error: true)
                }
            }
        }
    }
}

/// A rounded button with an ink outline; `filled` (the main action) is ink with screen-coloured text. Keeps a 44-point target.
/// Pressing dims it; Increase Contrast thickens the outline.
struct OrganizerButtonStyle: ButtonStyle {
    var filled = false
    func makeBody(configuration: Configuration) -> some View { Face(configuration: configuration, filled: filled) }

    private struct Face: View {
        let configuration: Configuration
        let filled: Bool
        @Environment(\.colorSchemeContrast) private var contrast
        @Environment(\.isEnabled) private var enabled

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: 12)
            configuration.label
                .font(Organizer.heading(16))
                .foregroundStyle(filled ? Organizer.screen : Organizer.ink)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 16).padding(.vertical, 6)
                .frame(minWidth: 44, minHeight: 44)
                .background(filled ? Organizer.ink : Color.clear, in: shape)
                .overlay(shape.strokeBorder(Organizer.ink, lineWidth: contrast == .increased ? 3 : 2))
                .opacity(enabled ? (configuration.isPressed ? 0.7 : 1) : 0.5)
                .contentShape(shape)
        }
    }
}

/// A window's whole content: the screen colour, a title tab at the top left (ink, with screen-coloured text) and the content below.
struct OrganizerScreen<Content: View>: View {
    let title: String
    @ViewBuilder var content: Content

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            Text(title)
                .font(Organizer.heading(16)).lineLimit(1)
                .foregroundStyle(Organizer.screen)
                .padding(.horizontal, 14).padding(.vertical, 6)
                .background(Organizer.ink, in: UnevenRoundedRectangle(topLeadingRadius: 10, bottomLeadingRadius: 0,
                                                                      bottomTrailingRadius: 10, topTrailingRadius: 10))
                .padding(.leading, 18).padding(.top, 14)
                .accessibilityAddTraits(.isHeader)
            content
                .font(Organizer.body(15))
                .foregroundStyle(Organizer.ink)
                .tint(Organizer.ink)
                .frame(maxWidth: .infinity, maxHeight: .infinity)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .background(Organizer.screen)
    }
}

/// An outlined card: the tint over the screen, an ink outline, and an optional heading in the heading font.
struct OrganizerCard<Content: View>: View {
    var title: String?
    var maxWidth: CGFloat = 520
    @ViewBuilder var content: Content

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12)
        VStack(spacing: 10) {
            if let title = title {
                Text(title).font(Organizer.heading(16)).multilineTextAlignment(.center)
                    .accessibilityAddTraits(.isHeader)
            }
            content
        }
        .font(Organizer.body(15))
        .foregroundStyle(Organizer.ink)
        .padding(18)
        .frame(maxWidth: maxWidth)
        .background(Organizer.tint, in: shape)
        .overlay(shape.strokeBorder(Organizer.ink, lineWidth: 2))
        .padding(20)
        .accessibilityElement(children: .contain)
    }
}

/// A message for the top of the window: a compact card with one line of text and an optional button.
struct OrganizerBanner: View {
    let text: String
    var buttonTitle: String?
    var action: (() -> Void)?

    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12)
        HStack(spacing: 16) {
            Text(text).font(Organizer.body(14)).lineLimit(3).fixedSize(horizontal: false, vertical: true)
                .foregroundStyle(Organizer.ink)
            Spacer(minLength: 0)
            if let buttonTitle = buttonTitle, let action = action {
                Button(buttonTitle, action: action).buttonStyle(OrganizerButtonStyle())
            }
        }
        .padding(.horizontal, 16).padding(.vertical, 8)
        .background(Organizer.tint, in: shape)
        .overlay(shape.strokeBorder(Organizer.ink, lineWidth: 2))
        .padding(.horizontal, 14).padding(.vertical, 8)
        .frame(maxWidth: .infinity)
        .background(Organizer.screen)
        .accessibilityElement(children: .contain)
    }
}

/// A list inside a screen: one outlined card holding rows.
struct OrganizerList<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12)
        VStack(alignment: .leading, spacing: 8) { content }
            .font(Organizer.body(14))
            .foregroundStyle(Organizer.ink)
            .padding(.horizontal, 12).padding(.vertical, 8)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Organizer.tint, in: shape)
            .overlay(shape.strokeBorder(Organizer.ink, lineWidth: 2))
    }
}
