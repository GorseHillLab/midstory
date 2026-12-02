import Foundation

/// Header carrying the base64url voice-note metadata on `PUT /api/v1/voice-notes/<id>` (the name the server reads).
public let voiceNoteMetadataHeader = "X-Midstory-Note"

public enum BaseURL {
    static let loopbackHosts: Set<String> = ["127.0.0.1", "::1", "localhost"]

    /// Only `https://` bases, except loopback over `http://` (the Mac app). No userinfo, query or fragment.
    public static func validate(_ url: URL) throws -> URL {
        guard let scheme = url.scheme?.lowercased(), let host = url.host?.lowercased(), !host.isEmpty else {
            throw APIError.insecureBase("That address isn't a web address.")
        }
        if url.user != nil || url.password != nil {
            throw APIError.insecureBase("An address with a user name or password in it isn't accepted.")
        }
        if url.query != nil || url.fragment != nil {
            throw APIError.insecureBase("The base address must not have a query or a fragment.")
        }
        switch scheme {
        case "https": return url
        case "http":
            if loopbackHosts.contains(host) { return url }
            throw APIError.insecureBase("Only https:// addresses are accepted (plain http only for this Mac).")
        default:
            throw APIError.insecureBase("Only https:// addresses are accepted.")
        }
    }
}

/// The JSON API client. Never sends a cookie or an `Origin` header; sends `Authorization: Bearer <token>` on routes that need
/// a token; turns any error response into the server's own sentence.
public actor APIClient {
    public let base: URL
    private let transport: HTTPTransport
    private var token: String?
    private let requireProof: Bool
    private var serverProven = false

    /// - Parameter requireProof: when true (the default) and a token is set, the first token-bearing request is preceded by the
    ///   `proof` check, and the token is sent only if the answer matches.
    public init(base: URL, token: String? = nil, transport: HTTPTransport, requireProof: Bool = true) throws {
        self.base = try BaseURL.validate(base)
        self.token = token
        self.transport = transport
        self.requireProof = requireProof
    }

    public func setToken(_ token: String?) {
        self.token = token
        serverProven = false
    }

    /// Drops the memory of a passed proof, so the next request that carries the token checks the server again. The app calls it
    /// whenever it comes back to the foreground: a proof from days ago says nothing about who answers now.
    public func forgetProof() { serverProven = false }

    // MARK: routes

    /// `platform` is one of `mac`, `iphone`, `linux`, `other` (the server files anything else under `other`).
    public func pair(code: String, name: String, platform: String, appVersion: String, kind: String? = nil) async throws -> PairedResponse {
        var body: [String: String] = ["code": code, "name": name, "platform": platform, "app_version": appVersion]
        if let kind = kind { body["kind"] = kind }
        return try await call(PairedResponse.self, "POST", "pair", json: body, auth: false)
    }

    /// Fetches the proof and compares it. Throws `serverNotProven` on a wrong answer.
    public func proveServer() async throws {
        guard let token = token else { throw APIError.invalidArgument("There is no token to check the server with.") }
        let challenge = Proof.makeChallenge()
        let response = try await call(ProofResponse.self, "GET", "proof", query: [("c", challenge), ("d", Proof.deviceId(token: token))], auth: false)
        guard Proof.verify(token: token, challenge: challenge, answer: response.proof) else { throw APIError.serverNotProven }
        serverProven = true
    }

    /// Asks the Mac for a page code (60 seconds, once, tied to this app's token) to sign the app's web view in. Carries the bearer
    /// token, so it follows the proof check like every other token request.
    public func pageCode() async throws -> PageCodeResponse {
        try await call(PageCodeResponse.self, "POST", "page-code", json: [String: String]())
    }

    public func hello() async throws -> HelloResponse { try await call(HelloResponse.self, "GET", "hello") }
    public func summary() async throws -> SummaryResponse { try await call(SummaryResponse.self, "GET", "summary") }
    public func asks() async throws -> AsksResponse { try await call(AsksResponse.self, "GET", "asks") }

    public func answer(askId: String, option: String?, text: String?, nonce: String) async throws -> AnsweredResponse {
        var body: [String: String] = ["nonce": nonce]
        if let option = option { body["option"] = option }
        if let text = text { body["text"] = text }
        return try await call(AnsweredResponse.self, "POST", "asks/\(try component(askId))/answer", json: body)
    }

    public func dismiss(askId: String) async throws -> DismissedResponse {
        try await call(DismissedResponse.self, "POST", "asks/\(try component(askId))/dismiss", json: [String: String]())
    }

    public func changes() async throws -> ChangesResponse { try await call(ChangesResponse.self, "GET", "changes") }

    public func undo(runId: String) async throws -> UndoneResponse {
        try await call(UndoneResponse.self, "POST", "changes/\(try component(runId))/undo", json: [String: String]())
    }

    public func targets() async throws -> TargetsResponse { try await call(TargetsResponse.self, "GET", "targets") }

    /// Typed text tied to an item (`item`, `intent`, `text`).
    public func note(item: String, intent: String, text: String) async throws -> NoteResponse {
        try await call(NoteResponse.self, "POST", "note", json: ["item": item, "intent": intent, "text": text])
    }

    public func voiceNoteStatus(id: String) async throws -> VoiceNoteStatus {
        try await call(VoiceNoteStatus.self, "GET", "voice-notes/\(try voiceId(id))")
    }

    /// Delivers a voice note: audio only (`audio/mp4`; typed text goes through `note`). Idempotent by id: 201 the first time,
    /// 200 for the same bytes again.
    @discardableResult
    public func putVoiceNote(_ meta: VoiceNoteMetadata, body: Data, contentType: String) async throws -> Int {
        try await putVoiceNoteReply(meta, body: body, contentType: contentType).status
    }

    /// The same upload, with the Mac's whole reply (its record of the note and the `receipt` that proves it holds the bytes).
    public func putVoiceNoteReply(_ meta: VoiceNoteMetadata, body: Data, contentType: String) async throws -> (status: Int, body: Data) {
        let response = try await send("PUT", "voice-notes/\(try voiceId(meta.id))", query: [],
                                      headers: [voiceNoteMetadataHeader: try meta.headerValue(), "Content-Type": contentType],
                                      body: body, auth: true)
        return (response.status, response.body)
    }

    public func noteToToday(id: String) async throws -> ActionResponse {
        try await call(ActionResponse.self, "POST", "voice-notes/\(try voiceId(id))/to-today", json: [String: String]())
    }

    /// Sends a draft reply (the transcript of a voice note on a question) as the answer, with the question's own `nonce` and,
    /// if the person picked one, an option. Only after the person has read the draft; never from the watch.
    public func sendReply(id: String, nonce: String, option: String? = nil) async throws -> ActionResponse {
        var body = ["nonce": nonce]
        if let option = option { body["option"] = option }
        return try await call(ActionResponse.self, "POST", "voice-notes/\(try voiceId(id))/send", json: body)
    }

    public func discardNote(id: String) async throws -> ActionResponse {
        try await call(ActionResponse.self, "POST", "voice-notes/\(try voiceId(id))/discard", json: [String: String]())
    }

    // MARK: plumbing

    private func voiceId(_ id: String) throws -> String {
        guard VoiceNoteID.isValid(id) else { throw APIError.invalidArgument("That isn't a note id.") }
        return id
    }

    /// One path component: percent-encoded so an id can never add a slash or a query.
    private func component(_ s: String) throws -> String {
        guard !s.isEmpty else { throw APIError.invalidArgument("An id is empty.") }
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~@")
        guard let encoded = s.addingPercentEncoding(withAllowedCharacters: allowed) else {
            throw APIError.invalidArgument("That id can't be put in an address.")
        }
        return encoded
    }

    private func call<T: APIModel>(_ type: T.Type, _ method: String, _ path: String, query: [(String, String)] = [],
                                   json: [String: String]? = nil, auth: Bool = true) async throws -> T {
        var headers = ["Accept": "application/json"]
        var data: Data?
        if let json = json {
            headers["Content-Type"] = "application/json"
            data = try JSONSerialization.data(withJSONObject: json, options: [.sortedKeys])
        }
        let response = try await send(method, path, query: query, headers: headers, body: data, auth: auth)
        return try APICodec.decode(T.self, from: response.body)
    }

    private func send(_ method: String, _ path: String, query: [(String, String)], headers: [String: String],
                      body: Data?, auth: Bool) async throws -> HTTPResponse {
        var headers = headers
        if auth {
            guard let token = token else { throw APIError.invalidArgument("This device isn't paired yet.") }
            if requireProof && !serverProven { try await proveServer() }
            headers["Authorization"] = "Bearer \(token)"
        }
        let request = HTTPRequest(url: try url(path, query), method: method, headers: headers, body: body)
        let response: HTTPResponse
        do {
            response = try await transport.send(request)
        } catch let error as APIError {
            throw error
        } catch {
            throw APIError.transport("The Mac couldn't be reached: \(error.localizedDescription)")
        }
        guard (200..<300).contains(response.status) else { throw Self.serverError(response) }
        return response
    }

    private func url(_ path: String, _ query: [(String, String)]) throws -> URL {
        var text = base.absoluteString
        while text.hasSuffix("/") { text.removeLast() }
        text += "/api/v1/" + path
        guard var comps = URLComponents(string: text) else { throw APIError.invalidArgument("Bad address.") }
        if !query.isEmpty { comps.queryItems = query.map { URLQueryItem(name: $0.0, value: $0.1) } }
        guard let url = comps.url else { throw APIError.invalidArgument("Bad address.") }
        return url
    }

    private struct ErrorBody: Decodable { let error: String }

    static func serverError(_ response: HTTPResponse) -> APIError {
        if let e = try? JSONDecoder().decode(ErrorBody.self, from: response.body), !e.error.isEmpty {
            return .server(status: response.status, message: e.error)
        }
        return .server(status: response.status, message: "The Mac answered with status \(response.status).")
    }
}
