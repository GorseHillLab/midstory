import SwiftUI
import UIKit

/// The console look for the app's native screens (the approved mockup, `docs/design/console-mockup.html`): a grey-green panel, black
/// lamacoid plates, square pushbuttons with deep travel, and a DOS blue screen with a grey double-framed dialog. System fonts only:
/// monospaced for screen text, bold condensed for legends.
enum Console {
    static func dynamic(_ light: UInt32, _ dark: UInt32) -> Color {
        Color(UIColor { $0.userInterfaceStyle == .dark ? UIColor(hex: dark) : UIColor(hex: light) })
    }
    static let steel = dynamic(0xc3c8bf, 0x2c302d)
    static let steel2 = dynamic(0xb2b8ae, 0x232624)
    static let edge = dynamic(0x8a9087, 0x121413)
    static let ink = dynamic(0x151715, 0xd9ddd4)
    static let muted = dynamic(0x4b5049, 0x9aa096)
    static let cap = Color(UIColor(hex: 0xe9e7de))
    static let capEdge = Color(UIColor(hex: 0x9c9a90))
    static let capShadow = Color(UIColor(hex: 0x5e5c55))
    static let amber = Color(UIColor(hex: 0xffb52e))
    // The screen's standard scheme: DOS blue, grey dialogs, green buttons.
    static let screenBG = Color(UIColor(hex: 0x0000aa))
    static let screenFG = Color(UIColor(hex: 0xaaaaaa))
    static let screenHi = Color.white
    static let screenAcc = Color(UIColor(hex: 0xffff55))
    static let screenDim = Color(UIColor(hex: 0x00aaaa))
    static let dialogBG = Color(UIColor(hex: 0xaaaaaa))
    static let dialogFG = Color.black
    static let dialogHi = Color(UIColor(hex: 0x0000aa))
    static let keyGreen = Color(UIColor(hex: 0x00aa00))
    static let alert = Color(UIColor(hex: 0xaa0000))

    /// Screen text: the system monospaced font, scaled with Dynamic Type.
    static func mono(_ style: Font.TextStyle = .body) -> Font { .system(style, design: .monospaced) }
    /// Legends on plates and keys: bold condensed.
    static func legend(_ size: CGFloat = 15) -> Font { .system(size: size, weight: .bold).width(.condensed) }
}

extension UIColor {
    convenience init(hex: UInt32) {
        self.init(red: CGFloat((hex >> 16) & 0xff) / 255, green: CGFloat((hex >> 8) & 0xff) / 255, blue: CGFloat(hex & 0xff) / 255, alpha: 1)
    }
}

/// A black lamacoid plate with an engraved name.
struct Plate: View {
    let text: String
    var size: CGFloat = 15
    var body: some View {
        Text(text.uppercased())
            .font(Console.legend(size)).tracking(1.2)
            .foregroundStyle(Color(UIColor(hex: 0xf2f2ec)))
            .padding(.horizontal, 9).padding(.vertical, 5)
            .background(Color.black, in: RoundedRectangle(cornerRadius: 2))
            .accessibilityAddTraits(.isHeader)
    }
}

/// The grey-green panel: the backdrop of every native screen.
struct ConsolePanel<Content: View>: View {
    var title: String?
    @ViewBuilder var content: Content
    var body: some View {
        ZStack {
            Console.steel2.ignoresSafeArea()
            VStack(alignment: .leading, spacing: 14) {
                if let title = title { Plate(text: title, size: 20) }
                content
            }
            .padding(14)
            .frame(maxWidth: 560, maxHeight: .infinity, alignment: .topLeading)
            .background(Console.steel, in: RoundedRectangle(cornerRadius: 4))
            .overlay(RoundedRectangle(cornerRadius: 4).stroke(Console.edge, lineWidth: 1))
            .padding(12)
        }
    }
}

/// A square pushbutton: a cap that presses into its shadow. Reduce Motion turns the movement off (the cap darkens instead).
struct PushbuttonStyle: ButtonStyle {
    var lit = false
    var minHeight: CGFloat = 58
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    func makeBody(configuration: Configuration) -> some View {
        let down = configuration.isPressed
        let travel: CGFloat = reduceMotion ? 0 : 7
        return configuration.label
            .font(Console.legend(15)).tracking(0.9)
            .multilineTextAlignment(.center)
            .foregroundStyle(Color(UIColor(hex: 0x111111)))
            .frame(maxWidth: .infinity, minHeight: minHeight)
            .padding(.horizontal, 4)
            .background(RoundedRectangle(cornerRadius: 3).fill(lit ? Console.amber : Console.cap).brightness(down && reduceMotion ? -0.18 : 0))
            .overlay(RoundedRectangle(cornerRadius: 3).stroke(Console.capEdge, lineWidth: 1))
            .background(alignment: .bottom) {
                RoundedRectangle(cornerRadius: 3).fill(Console.capShadow)
                    .overlay(RoundedRectangle(cornerRadius: 3).stroke(Color.black, lineWidth: 1))
                    .offset(y: down ? 1 : travel + 1)
            }
            .offset(y: down ? travel : 0)
            .padding(.bottom, travel + 2)
            .animation(reduceMotion ? nil : .easeOut(duration: 0.05), value: down)
            .contentShape(Rectangle())
    }
}

/// A button on the DOS screen: green, with a black shadow it presses into.
struct DOSButtonStyle: ButtonStyle {
    var def = false
    var quiet = false // the teal navigation look
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    func makeBody(configuration: Configuration) -> some View {
        let down = configuration.isPressed
        let dx: CGFloat = reduceMotion ? 0 : 8
        return configuration.label
            .font(Console.mono())
            .foregroundStyle(quiet ? Color.white : (def ? Color.white : Color.black))
            .padding(.horizontal, 14).padding(.vertical, 8)
            .frame(minHeight: 44)
            .background(quiet ? Color(UIColor(hex: 0x007a7a)) : Console.keyGreen)
            .brightness(down && reduceMotion ? -0.2 : 0)
            .background(Color.black.offset(x: down ? 0 : dx, y: down ? 0 : dx / 2))
            .offset(x: down ? dx : 0, y: down ? dx / 2 : 0)
            .padding(.trailing, dx).padding(.bottom, dx / 2)
            .contentShape(Rectangle())
    }
}

/// The DOS screen: blue, with a grey bar across the top.
struct DOSScreen<Content: View>: View {
    var bar: String
    @ViewBuilder var content: Content
    var body: some View {
        VStack(spacing: 0) {
            Text(bar)
                .font(Console.mono(.callout)).foregroundStyle(.black)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 8).padding(.vertical, 3)
                .background(Console.dialogBG)
                .lineLimit(1)
                .accessibilityAddTraits(.isHeader)
            VStack(alignment: .leading, spacing: 18) { content }
                .font(Console.mono())
                .foregroundStyle(Console.screenFG)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 12).padding(.vertical, 18)
        }
        .background(Console.screenBG)
        .padding(10)
        .background(Color(UIColor(hex: 0x1c1e1c)), in: RoundedRectangle(cornerRadius: 6))
    }
}

/// A grey dialog with a double frame and a black shadow, its title cut into the top edge.
struct DOSDialog<Content: View>: View {
    var title: String
    @ViewBuilder var content: Content
    var body: some View {
        VStack(alignment: .leading, spacing: 10) { content }
            .font(Console.mono())
            .foregroundStyle(Console.dialogFG)
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(.horizontal, 12).padding(.top, 16).padding(.bottom, 12)
            .background(Console.dialogBG)
            .overlay(Rectangle().stroke(Color.white, lineWidth: 3).padding(1))
            .overlay(alignment: .top) {
                Text(title).font(Console.mono(.callout)).foregroundStyle(Color.black).lineLimit(1).minimumScaleFactor(0.7)
                    .padding(.horizontal, 6).background(Console.dialogBG).offset(y: -12)
                    .accessibilityAddTraits(.isHeader)
            }
            .background(Color.black.offset(x: 8, y: 8))
            .padding(.trailing, 8).padding(.bottom, 8).padding(.top, 8)
    }
}

/// An annunciator-style strip for a message (an error, "waiting for your Mac"): lit amber on the panel.
struct Annunciator: View {
    let text: String
    var warn = true
    var body: some View {
        Text(text)
            .font(Console.legend(14)).tracking(0.6)
            .foregroundStyle(warn ? Color(UIColor(hex: 0x2a1a00)) : Color(UIColor(hex: 0x06210f)))
            .frame(maxWidth: .infinity)
            .padding(8)
            .background(warn ? Color(UIColor(hex: 0xffc04d)) : Color(UIColor(hex: 0x7fd99a)))
            .border(Color.black)
    }
}

extension View {
    /// Forms inside native sheets (the note sheet's rows, for one) take the screen's look: blue rows, monospaced text, panel behind.
    func consoleForm() -> some View {
        self.scrollContentBackground(.hidden)
            .background(Console.steel2)
            .listRowBackground(Console.screenBG)
            .font(Console.mono())
            .tint(Console.screenAcc)
            .foregroundStyle(Console.screenFG)
    }
}
