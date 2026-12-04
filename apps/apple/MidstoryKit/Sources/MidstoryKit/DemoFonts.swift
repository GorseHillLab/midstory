import Foundation

/// The app's bundled Atkinson Hyperlegible files, handed to the demo's pages so they match the app. The pages carry them inline
/// as `data:` fonts, so the page's policy only ever allows `font-src data:` and nothing from the network or the file system.
public struct DemoFonts: Sendable, Equatable {
    public var regular: Data?
    public var bold: Data?

    public static let none = DemoFonts(regular: nil, bold: nil)

    public init(regular: Data?, bold: Data?) { self.regular = regular; self.bold = bold }

    var isEmpty: Bool { regular == nil && bold == nil }

    /// The `@font-face` rules for the files given (empty when there are none).
    var css: String {
        func face(_ data: Data?, weight: Int) -> String {
            guard let data = data else { return "" }
            return "@font-face{font-family:\"Atkinson Hyperlegible\";font-weight:\(weight);font-style:normal;"
                + "src:url(data:font/ttf;base64,\(data.base64EncodedString())) format(\"truetype\")}"
        }
        return face(regular, weight: 400) + face(bold, weight: 700)
    }
}
