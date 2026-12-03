import SwiftUI
import UIKit
import MidstoryKit

/// The organizer look for the app's own native screens (`docs/design/look.md`, mockup `docs/design/organizer-mockup.html`): the
/// screen colour behind everything, ink text, outlined cards, rounded outlined buttons (the main action filled), a title tab for
/// each screen, and a dark strip of round icons. Colours come from MidstoryKit's `OrganizerPalette` (tested there) for the theme
/// the Lookout's summary names; "Match the system" follows this phone's light or dark mode. Fonts: DotGothic16 for headings,
/// numbers and buttons at 16 points or more, Atkinson Hyperlegible for everything else at 13 points or more, both scaling with
/// Dynamic Type; the system font stands in if a font did not load (they are listed in `UIAppFonts`). No sound, glow or animation.
enum Organizer {
    /// A colour that follows light and dark mode, and the current theme, each time it is drawn.
    static func role(_ pick: @escaping (OrganizerColors) -> OrganizerHex, alpha: ((OrganizerColors) -> Double)? = nil) -> Color {
        Color(UIColor { traits in
            let colors = OrganizerThemeSetting.shared.current.colors(dark: traits.userInterfaceStyle == .dark)
            let hex = pick(colors)
            return UIColor(red: CGFloat(hex.red), green: CGFloat(hex.green), blue: CGFloat(hex.blue), alpha: CGFloat(alpha?(colors) ?? 1))
        })
    }

    // Computed, so a colour made after the theme changes is a new value and SwiftUI redraws with it.
    static var ink: Color { role(\.ink) }
    static var ink2: Color { role(\.ink2) }
    static var screen: Color { role(\.screen) }
    static var strip: Color { role(\.strip) }
    static var stripInk: Color { role(\.stripInk) }
    static var stripOn: Color { role(\.stripOn) }
    /// The card fill: `--tint` laid over the screen.
    static var tint: Color { role({ $0.tint.hex }, alpha: { $0.tint.alpha }) }

    /// Headings, numbers and buttons: DotGothic16, never below 16 points, scaled with Dynamic Type.
    static func heading(_ size: CGFloat = 16, relativeTo style: Font.TextStyle = .headline) -> Font {
        .custom(OrganizerType.headingFont, size: CGFloat(OrganizerType.headingSize(Double(size))), relativeTo: style)
    }
    /// Everything else: Atkinson Hyperlegible, never below 13 points, scaled with Dynamic Type.
    static func body(_ size: CGFloat = 15, relativeTo style: Font.TextStyle = .body) -> Font {
        .custom(OrganizerType.bodyFont, size: CGFloat(OrganizerType.bodySize(Double(size))), relativeTo: style)
    }
    static func bodyBold(_ size: CGFloat = 15, relativeTo style: Font.TextStyle = .body) -> Font {
        .custom(OrganizerType.bodyBoldFont, size: CGFloat(OrganizerType.bodySize(Double(size))), relativeTo: style)
    }
    /// Small print (a footnote): 13 points.
    static var small: Font { body(13, relativeTo: .footnote) }
}

/// The title tab: ink with screen-coloured text, square at the bottom left, like a folder tab.
struct OrganizerTab: View {
    let text: String
    var size: CGFloat = 18
    var body: some View {
        Text(text)
            .font(Organizer.heading(size, relativeTo: .title3)).lineLimit(1).minimumScaleFactor(0.8)
            .foregroundStyle(Organizer.screen)
            .padding(.horizontal, 14).padding(.vertical, 6)
            .background(Organizer.ink, in: UnevenRoundedRectangle(topLeadingRadius: 10, bottomLeadingRadius: 0,
                                                                  bottomTrailingRadius: 10, topTrailingRadius: 10))
            .accessibilityAddTraits(.isHeader)
    }
}

/// An outlined card: the tint over the screen, an ink outline and an optional heading.
struct OrganizerCard<Content: View>: View {
    var title: String?
    @ViewBuilder var content: Content
    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12)
        VStack(alignment: .leading, spacing: 10) {
            if let title = title {
                Text(title).font(Organizer.heading(16, relativeTo: .headline)).accessibilityAddTraits(.isHeader)
            }
            content
        }
        .font(Organizer.body())
        .foregroundStyle(Organizer.ink)
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(14)
        .background(Organizer.tint, in: shape)
        .overlay(shape.strokeBorder(Organizer.ink, lineWidth: 2))
    }
}

/// A screen: the screen colour behind everything and the title tab above the content.
struct OrganizerScreen<Content: View>: View {
    var title: String?
    @ViewBuilder var content: Content
    var body: some View {
        ZStack {
            Organizer.screen.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 14) {
                if let title = title { OrganizerTab(text: title, size: 20) }
                content
            }
            .font(Organizer.body())
            .foregroundStyle(Organizer.ink)
            .padding(14)
            .frame(maxWidth: 560, maxHeight: .infinity, alignment: .topLeading)
        }
    }
}

/// A rounded button with an ink outline; `filled` (the main action) is ink with screen-coloured text. At least 44 points tall.
/// Pressing dims it; Increase Contrast thickens the outline.
struct OrganizerButtonStyle: ButtonStyle {
    var filled = false
    var minHeight: CGFloat = 46
    var fillsWidth = false
    func makeBody(configuration: Configuration) -> some View { Face(configuration: configuration, filled: filled, minHeight: minHeight, fillsWidth: fillsWidth) }

    private struct Face: View {
        let configuration: Configuration
        let filled: Bool
        let minHeight: CGFloat
        let fillsWidth: Bool
        @Environment(\.colorSchemeContrast) private var contrast
        @Environment(\.isEnabled) private var enabled

        var body: some View {
            let shape = RoundedRectangle(cornerRadius: 12)
            configuration.label
                .font(Organizer.heading(16, relativeTo: .headline))
                .foregroundStyle(filled ? Organizer.screen : Organizer.ink)
                .multilineTextAlignment(.center)
                .padding(.horizontal, 14).padding(.vertical, 6)
                .frame(maxWidth: fillsWidth ? .infinity : nil, minHeight: max(44, minHeight))
                .background(filled ? Organizer.ink : Color.clear, in: shape)
                .overlay(shape.strokeBorder(Organizer.ink, lineWidth: contrast == .increased ? 3 : 2))
                .opacity(enabled ? (configuration.isPressed ? 0.7 : 1) : 0.5)
                .contentShape(shape)
        }
    }
}

/// A message (an error, "waiting for your Mac"): an outlined card with the quiet ink for its text.
struct OrganizerNotice: View {
    let text: String
    var body: some View {
        let shape = RoundedRectangle(cornerRadius: 12)
        Text(text)
            .font(Organizer.small).foregroundStyle(Organizer.ink)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(10)
            .background(Organizer.tint, in: shape)
            .overlay(shape.strokeBorder(Organizer.ink, lineWidth: 2))
    }
}

/// The dark strip of four round icons with labels, for a page that has none of its own: Waiting and Changes load those pages,
/// Record and Settings open the app's own screens. Each is a 44-point-or-larger target, and Waiting carries the count.
struct OrganizerStrip: View {
    let waiting: Int
    var current: Item? = .waiting
    var openPage: (String) -> Void = { _ in }
    let openNative: (ConsoleNavigation.Native) -> Void

    enum Item: CaseIterable { case waiting, changes, record, settings }

    var body: some View {
        HStack(alignment: .top, spacing: 0) {
            ForEach(Item.allCases, id: \.self) { item in
                Button { tap(item) } label: {
                    VStack(spacing: 4) {
                        icon(item).frame(width: 34, height: 30)
                            .overlay(alignment: .topTrailing) { if item == .waiting, waiting > 0 { badge } }
                        Text(label(item)).font(Organizer.body(13, relativeTo: .footnote)).fontWeight(item == current ? .bold : .regular)
                    }
                    .foregroundStyle(item == current ? Organizer.stripOn : Organizer.stripInk)
                    .frame(maxWidth: .infinity, minHeight: 48)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(item == .waiting && waiting > 0 ? "Waiting, \(waiting)" : label(item))
                .accessibilityAddTraits(item == current ? .isSelected : [])
            }
        }
        .padding(.horizontal, 10).padding(.top, 12).padding(.bottom, 8)
        .background(Organizer.strip.ignoresSafeArea(edges: .bottom))
    }

    private func label(_ item: Item) -> String {
        switch item {
        case .waiting: return "Waiting"
        case .changes: return "Changes"
        case .record: return "Record"
        case .settings: return "Settings"
        }
    }

    private func tap(_ item: Item) {
        switch item {
        case .waiting: openPage("/")
        case .changes: openPage("/changes")
        case .record: openNative(.record)
        case .settings: openNative(.settings)
        }
    }

    private var badge: some View {
        Text("\(waiting)")
            .font(Organizer.heading(16, relativeTo: .headline)).foregroundStyle(Organizer.strip)
            .padding(.horizontal, 5).frame(minWidth: 20, minHeight: 20)
            .background(Organizer.stripOn, in: Capsule())
            .offset(x: 10, y: -6)
    }

    /// A round icon: a circle with a small drawing inside, as in the mockup.
    @ViewBuilder private func icon(_ item: Item) -> some View {
        ZStack {
            Circle().stroke(lineWidth: 2).frame(width: 28, height: 28)
            switch item {
            case .waiting: Image(systemName: "tray").font(.system(size: 13, weight: .semibold))
            case .changes: Image(systemName: "arrow.left.arrow.right").font(.system(size: 12, weight: .semibold))
            case .record: Image(systemName: "mic").font(.system(size: 13, weight: .semibold))
            case .settings: HStack(spacing: 3) { ForEach(0..<3, id: \.self) { _ in Circle().frame(width: 3.5, height: 3.5) } }
            }
        }
        .accessibilityHidden(true)
    }
}

extension View {
    /// Forms inside native sheets (the note sheet's rows, for one) take the screen's look: the screen colour behind, tinted rows
    /// with ink text.
    func organizerForm() -> some View {
        self.scrollContentBackground(.hidden)
            .background(Organizer.screen)
            .listRowBackground(Organizer.tint)
            .font(Organizer.body())
            .tint(Organizer.ink)
            .foregroundStyle(Organizer.ink)
    }
}

// MARK: - Old names

// `WebScreens.swift` (the Lookout's web view, rewritten by another change) still uses the console look's names. They stay, drawn in
// the organizer look, until that file moves to the `Organizer*` names; then this section goes.

enum Console {
    /// The screen colour (was the panel's backdrop).
    static var steel2: Color { Organizer.screen }
    /// The strip's old background: now the screen colour too.
    static var steel: Color { Organizer.screen }
    /// The old panel edge: now ink.
    static var edge: Color { Organizer.ink }
    /// Screen text.
    static func mono(_ style: Font.TextStyle = .body) -> Font { Organizer.body(style == .footnote ? 13 : 15, relativeTo: style) }
}

/// The old title plate: now the title tab.
struct Plate: View {
    let text: String
    var size: CGFloat = 15
    var body: some View { OrganizerTab(text: text, size: size) }
}

/// The old panel: now a screen with its title tab.
struct ConsolePanel<Content: View>: View {
    var title: String?
    @ViewBuilder var content: Content
    var body: some View { OrganizerScreen(title: title) { content } }
}

/// The old square pushbutton: now a rounded button; `lit` is the filled one.
struct PushbuttonStyle: ButtonStyle {
    var lit = false
    var minHeight: CGFloat = 58
    func makeBody(configuration: Configuration) -> some View {
        OrganizerButtonStyle(filled: lit, minHeight: minHeight, fillsWidth: true).makeBody(configuration: configuration)
    }
}

/// The old DOS button: now a rounded button; `def` is the filled one.
struct DOSButtonStyle: ButtonStyle {
    var def = false
    var quiet = false
    func makeBody(configuration: Configuration) -> some View {
        OrganizerButtonStyle(filled: def).makeBody(configuration: configuration)
    }
}

/// The old DOS screen: now plain content on the screen colour (the bar's text is not drawn; the title tab above it names the screen).
struct DOSScreen<Content: View>: View {
    var bar: String
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 18) { content }
            .font(Organizer.body())
            .foregroundStyle(Organizer.ink)
            .frame(maxWidth: .infinity, alignment: .leading)
    }
}

/// The old DOS dialog: now an outlined card.
struct DOSDialog<Content: View>: View {
    var title: String
    @ViewBuilder var content: Content
    var body: some View { OrganizerCard(title: title) { content } }
}
