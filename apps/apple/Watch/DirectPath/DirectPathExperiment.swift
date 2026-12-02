#if DIRECT_PATH_EXPERIMENT
// A throwaway debug experiment: can the watch reach the Mac's Lookout on its own, with no phone in between? One screen, one
// `GET /api/v1/hello` with no token. A `401` is the success case: something at that address answered. Compiled only where the
// `DIRECT_PATH_EXPERIMENT` condition is set (the Debug configuration). Release builds hold none of this and no network code.
// Nothing is stored: the list of tries lives in memory. No token and no note data is ever sent.
import SwiftUI
import MidstoryKit

struct DirectPathTry: Identifiable, Equatable {
    let id = UUID()
    let at: Date
    let summary: String
}

enum DirectPathCheck {
    /// The address to try, or the reason it isn't accepted. Only `https://` and `.ts.net` hosts, using MidstoryKit's pairing-link
    /// host check (a throwaway code stands in so the same parser runs).
    static func hello(for text: String) -> Result<URL, PairingLinkError> {
        let t = text.trimmingCharacters(in: .whitespacesAndNewlines)
        let origin = t.hasSuffix("/") ? String(t.dropLast()) : t
        do {
            let link = try PairingLink.parse("\(origin)/pair/directpath-probe")
            guard link.isTailscaleHost, let url = URL(string: "api/v1/hello", relativeTo: link.base)?.absoluteURL else {
                throw PairingLinkError.malformed
            }
            return .success(url)
        } catch let e as PairingLinkError {
            return .failure(e)
        } catch {
            return .failure(.malformed)
        }
    }

    /// Plain words for one result.
    static func words(status: Int?, seconds: Double, error: String?) -> String {
        let took = String(format: "%.1f s", seconds)
        if let status = status {
            let meaning = status == 401 ? "the Lookout answered (401 is the expected answer)" : "something answered"
            return "Reached: \(meaning). Status \(status), \(took)."
        }
        return "Not reached: \(error ?? "no answer"). \(took)."
    }
}

@MainActor
final class DirectPathModel: ObservableObject {
    @Published var address: String
    @Published var trying = false
    @Published var problem: String?
    @Published private(set) var tries: [DirectPathTry] = []

    init() {
        let args = ProcessInfo.processInfo.arguments
        if let i = args.firstIndex(of: "-DirectPathHost"), i + 1 < args.count { address = args[i + 1] } else { address = "https://" }
    }

    func tryOnce() async {
        problem = nil
        let url: URL
        switch DirectPathCheck.hello(for: address) {
        case .success(let u): url = u
        case .failure(let e):
            problem = e.localizedDescription
            return
        }
        trying = true
        defer { trying = false }
        let request = URLRequest(url: url, timeoutInterval: 20)
        let config = URLSessionConfiguration.ephemeral
        config.httpCookieStorage = nil
        config.urlCache = nil
        let started = Date()
        var status: Int?
        var failure: String?
        do {
            let (_, response) = try await URLSession(configuration: config).data(for: request)
            status = (response as? HTTPURLResponse)?.statusCode
            if status == nil { failure = "not an HTTP answer" }
        } catch {
            failure = error.localizedDescription
        }
        let text = DirectPathCheck.words(status: status, seconds: Date().timeIntervalSince(started), error: failure)
        tries.insert(DirectPathTry(at: started, summary: text), at: 0)
        if tries.count > 10 { tries.removeLast(tries.count - 10) }
    }
}

struct DirectPathView: View {
    @StateObject private var model = DirectPathModel()

    var body: some View {
        List {
            Section("Mac address") {
                TextField("https://mac-example.tail0000.ts.net", text: $model.address)
                    .autocorrectionDisabled()
                Button(model.trying ? "Trying…" : "Try") { Task { await model.tryOnce() } }
                    .disabled(model.trying)
                if let p = model.problem { Text(p).font(.footnote).foregroundStyle(.red) }
            }
            if !model.tries.isEmpty {
                Section("Last tries") {
                    ForEach(model.tries) { t in
                        VStack(alignment: .leading, spacing: 2) {
                            Text(t.at, style: .time).font(.caption2).foregroundStyle(.secondary)
                            Text(t.summary).font(.footnote)
                        }
                    }
                }
            }
        }
        .navigationTitle("Direct path")
    }
}
#endif
