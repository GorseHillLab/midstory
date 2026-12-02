import Foundation
import MidstoryKit

/// Voice uploads through a background `URLSession` (`uploadTask(with:fromFile:)`): iOS finishes them while the app is suspended and
/// retries when the network changes (design, section 3). The request comes from `UploadRequest.make` (tested in MidstoryKit); the audio
/// file is the body. The session never stores cookies and keeps no cache.
///
/// The app checks the server's proof before it asks for an upload (`AppModel.syncOutbox`), because a background task can't. So the
/// session gives up on a task after 15 minutes (`UploadPolicy.resourceTimeout`; the system's own default is 7 days of retries): the
/// note goes back to the outbox, and its next run checks the proof first. "Forget this Mac" cancels every task.
///
/// Redirects: the SDK says a background session follows redirects by itself and never calls the redirect delegate, so the method
/// below does not run here. It stays for the day this class is used with a foreground session.
final class BackgroundUploader: NSObject, URLSessionDataDelegate, URLSessionTaskDelegate, @unchecked Sendable {
    static let identifier = "org.midstory.Midstory.iphone.uploads"
    static let shared = BackgroundUploader()

    /// Called on the main actor with the outcome of a finished upload.
    var onFinish: (@MainActor (String, UploadOutcome) -> Void)?

    private let lock = NSLock()
    private var bodies: [Int: Data] = [:]
    private var _session: URLSession?

    private var session: URLSession {
        lock.lock(); defer { lock.unlock() }
        if let s = _session { return s }
        let config = URLSessionConfiguration.background(withIdentifier: Self.identifier)
        config.sessionSendsLaunchEvents = true
        config.isDiscretionary = false
        config.timeoutIntervalForResource = UploadPolicy.resourceTimeout
        config.waitsForConnectivity = true
        config.httpShouldSetCookies = false
        config.httpCookieStorage = nil
        config.httpCookieAcceptPolicy = .never
        config.urlCache = nil
        let s = URLSession(configuration: config, delegate: self, delegateQueue: nil)
        _session = s
        return s
    }

    /// Makes sure the session exists, so iOS can hand it the results of uploads that finished while the app was not running.
    func reconnect() { _ = session }

    /// Cancels every upload task (each one carries the token in a header): "Forget this Mac" and pairing a different Mac.
    func cancelAll() async {
        for task in await session.allTasks { task.cancel() }
    }

    /// Starts one upload unless one for this note is already running.
    func start(item: OutboxItem, request: HTTPRequest, file: URL) async {
        let s = session
        let running = await s.allTasks
        if running.contains(where: { $0.taskDescription == item.id }) { return }
        var r = URLRequest(url: request.url)
        r.httpMethod = request.method
        r.httpShouldHandleCookies = false
        for (k, v) in request.headers where k.caseInsensitiveCompare("Content-Length") != .orderedSame { r.setValue(v, forHTTPHeaderField: k) }
        let task = s.uploadTask(with: r, fromFile: file)
        task.taskDescription = item.id
        task.resume()
    }

    // MARK: delegate

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        lock.lock(); defer { lock.unlock() }
        var body = bodies[dataTask.taskIdentifier] ?? Data()
        if body.count < 64 * 1024 { body.append(data) }
        bodies[dataTask.taskIdentifier] = body
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        lock.lock()
        let body = bodies.removeValue(forKey: task.taskIdentifier) ?? Data()
        lock.unlock()
        guard let id = task.taskDescription else { return }
        let status = (task.response as? HTTPURLResponse)?.statusCode
        let callback = onFinish
        Task { @MainActor in
            let item = AppModel.shared.outboxItem(id)
            guard let item = item else { return }
            let outcome: UploadOutcome
            if let status = status, error == nil || status != 0 {
                outcome = AppModel.shared.uploadOutcome(status: status, body: body, item: item)
            } else {
                outcome = .unreachable(error?.localizedDescription ?? "The Mac couldn't be reached.")
            }
            callback?(id, outcome)
        }
    }

    func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {}
}
