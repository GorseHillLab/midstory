import SwiftUI
import UIKit
import MidstoryKit

/// The organizer look for the app's own native screens (`docs/design/look.md`, mockup `docs/design/organizer-mockup.html`): the
/// screen colour behind everything, ink text, outlined cards, rounded outlined buttons (the main action filled), a title tab for
/// each screen, and a dark strip of round icons. Colours come from MidstoryKit's `OrganizerPalette` (tested there) for the theme
/// the Lookout's summary names; "Match the system" follows this phone's light or dark mode. Fonts: Atkinson Hyperlegible
/// Bold for tabs, card titles, buttons and badges, Atkinson Hyperlegible for everything else (both 13 points or more), DotGothic16
/// only for a big title at 24 points or more, all scaling with Dynamic Type; the system font stands in if a font did not load (they are listed in `UIAppFonts`). No sound, glow or animation.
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

    /// Tabs, card titles, buttons and badges: Atkinson Hyperlegible Bold, scaled with Dynamic Type but never below 13 points.
    static func heading(_ size: CGFloat = 16, relativeTo style: Font.TextStyle = .headline) -> Font {
        scaled(OrganizerType.labelFont, base: CGFloat(OrganizerType.labelSize(Double(size))), floor: 13, style: style)
    }
    /// A screen's single big title: DotGothic16, 24 points or more even after Dynamic Type.
    static func display(_ size: CGFloat = 24, relativeTo style: Font.TextStyle = .largeTitle) -> Font {
        scaled(OrganizerType.displayFont, base: CGFloat(OrganizerType.displaySize(Double(size))), floor: 24, style: style)
    }
    /// Everything else: Atkinson Hyperlegible, scaled with Dynamic Type but never below 13 points.
    static func body(_ size: CGFloat = 15, relativeTo style: Font.TextStyle = .body) -> Font {
        scaled(OrganizerType.bodyFont, base: CGFloat(OrganizerType.bodySize(Double(size))), floor: 13, style: style)
    }
    static func bodyBold(_ size: CGFloat = 15, relativeTo style: Font.TextStyle = .body) -> Font {
        scaled(OrganizerType.labelFont, base: CGFloat(OrganizerType.bodySize(Double(size))), floor: 13, style: style)
    }
    /// Small print (a footnote): 13 points.
    static var small: Font { body(13, relativeTo: .footnote) }

    /// Scales `base` with the phone's current Dynamic Type setting for `style`, then holds the result at `floor` or more (a smaller
    /// text size would otherwise shrink 13-point text below the look's legibility rule). The system font stands in if the font
    /// did not load.
    static func scaled(_ name: String, base: CGFloat, floor: CGFloat, style: Font.TextStyle) -> Font {
        let size = max(floor, UIFontMetrics(forTextStyle: uiStyle(style)).scaledValue(for: base))
        return UIFont(name: name, size: size) != nil ? .custom(name, fixedSize: size) : .system(size: size)
    }

    private static func uiStyle(_ style: Font.TextStyle) -> UIFont.TextStyle {
        switch style {
        case .largeTitle: return .largeTitle
        case .title: return .title1
        case .title2: return .title2
        case .title3: return .title3
        case .headline: return .headline
        case .subheadline: return .subheadline
        case .callout: return .callout
        case .footnote: return .footnote
        case .caption: return .caption1
        case .caption2: return .caption2
        default: return .body
        }
    }
}

/// The title tab: ink with screen-coloured text, square at the bottom left, like a folder tab.
struct OrganizerTab: View {
    let text: String
    var size: CGFloat = 18
    @Environment(\.dynamicTypeSize) private var typeSize // read so the text size is looked up again when it changes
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

/// The app's own Settings button, drawn in every state of the console. It sits in a thin bar of its own above the page (not on top
/// of it), so no page can hide it, cover it or draw over it, and it never overlaps the page's title or its strip's buttons. Settings
/// holds "Forget this Mac", which must stay reachable even when a page offers no way to it. At least 44 points.
struct OrganizerSettingsBar: View {
    let openSettings: () -> Void
    @Environment(\.colorSchemeContrast) private var contrast

    var body: some View {
        HStack {
            Spacer(minLength: 0)
            Button(action: openSettings) {
                ZStack {
                    Circle().strokeBorder(Organizer.ink, lineWidth: contrast == .increased ? 3 : 2)
                    Image(systemName: "gearshape").font(.system(size: 18, weight: .semibold)).foregroundStyle(Organizer.ink)
                }
                .frame(width: 44, height: 44)
                .contentShape(Circle())
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Settings")
        }
        .padding(.horizontal, 14).padding(.vertical, 2)
        .background(Organizer.screen)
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
