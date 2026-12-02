import Foundation

public enum PagesSignInError: Error, Equatable, LocalizedError {
    case notThePairedMac

    public var errorDescription: String? { "A page code only goes to the Mac this phone is paired with." }
}

/// Signing the app's web view in to its pages (Today, Changes, Status). The app asks the Mac for a page code with its bearer token
/// (`APIClient.pageCode`), then the web view itself sends the code to the Mac's `/pair/<code>` route as a body-less `POST`, which
/// answers with a session cookie the app never reads. The code is spent once, within 60 seconds, and goes only to the paired host.
public enum PagesSignIn {
    /// The web view's request that redeems `code`: a `POST` of nothing to `<paired base>/pair/<code>`. A `POST`, not a link the
    /// view merely opens, so the Mac changes nothing on a plain visit; no `Origin` or `Referer` is added (the Mac treats a request
    /// from another site as refused, and only this app's view sends none). The code goes to `pairedBase` and nowhere else.
    /// - Throws: `PagesSignInError.notThePairedMac` when `target` is not the exact origin of `pairedBase`, or the code is not the
    ///   plain letters, digits, `-` and `_` the Mac makes.
    public static func redemption(code: String, pairedBase: URL, target: URL? = nil) throws -> URLRequest {
        guard let paired = Origin(pairedBase), code.range(of: "^[A-Za-z0-9_-]{16,128}$", options: .regularExpression) != nil else {
            throw PagesSignInError.notThePairedMac
        }
        if let target = target {
            guard let origin = Origin(target), origin == paired else { throw PagesSignInError.notThePairedMac }
        }
        var text = pairedBase.absoluteString
        while text.hasSuffix("/") { text.removeLast() }
        guard let url = URL(string: text + "/pair/" + code), Origin(url) == paired else { throw PagesSignInError.notThePairedMac }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("text/plain", forHTTPHeaderField: "Content-Type")
        return request
    }
}
