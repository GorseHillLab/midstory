import Foundation
import WatchConnectivity
import MidstoryKit

/// The phone's side of WatchConnectivity (design, section 3). The watch holds no token and never calls the Mac: it hands each
/// recording to this app, which puts it in the existing outbox and sends it through the same upload path as a note made on the phone.
///
/// - The item list goes to the watch as the application context (latest state only, at most 20 labels).
/// - A received file is moved into the app's own folder **before** `session(_:didReceive:)` returns (the system deletes it after);
///   the app's outbox takes it from there (`AppModel.drainWatchInbox`).
/// - Statuses go back with `transferUserInfo`.
final class WatchBridge: NSObject, WCSessionDelegate, @unchecked Sendable {
    static let shared = WatchBridge()

    let inbox: WatchInbox
    private let lock = NSLock()
    private var lastContext: WatchContext?
    private var lastStatus: [String: WatchNoteStatus] = [:]

    private override init() {
        let root = PhoneFiles.standard(demo: false).root.appendingPathComponent("watch-inbox", isDirectory: true)
        inbox = WatchInbox(folder: root)
        super.init()
    }

    /// Activates the session. Call it as early as the app starts, so a background launch for a file can deliver it.
    func start() {
        guard WCSession.isSupported() else { return }
        let s = WCSession.default
        s.delegate = self
        s.activate()
    }

    private var ready: WCSession? {
        guard WCSession.isSupported() else { return nil }
        let s = WCSession.default
        return s.activationState == .activated && s.isPaired && s.isWatchAppInstalled ? s : nil
    }

    // MARK: to the watch

    /// The item list, whenever the phone refreshes it. A repeat of the same list is not sent again.
    func push(targets: TargetsResponse) {
        let context = WatchContext(targets: targets)
        lock.lock()
        let same = lastContext == context
        lock.unlock()
        // Remembered only once the system has taken it: a list refused because the session isn't ready is sent on the next try.
        guard !same, let s = ready else { return }
        do {
            try s.updateApplicationContext(context.dictionary)
            lock.lock(); lastContext = context; lock.unlock()
        } catch {}
    }

    /// One status per watch note, only when it changed.
    func push(statuses: [String: WatchNoteStatus]) {
        guard let s = ready else { return }
        lock.lock()
        let changed = statuses.filter { lastStatus[$0.key] != $0.value }
        for (id, st) in changed { lastStatus[id] = st }
        lock.unlock()
        for (id, st) in changed { s.transferUserInfo(WatchStatusUpdate(id: id, status: st).dictionary) }
    }

    // MARK: from the watch

    func session(_ session: WCSession, didReceive file: WCSessionFile) {
        // Step 3: the file is moved into the app's own folder before this method returns.
        let result = inbox.stage(file: file.fileURL, metadata: file.metadata ?? [:])
        switch result {
        case .staged:
            Task { @MainActor in await AppModel.shared.drainWatchInbox() }
        case .refused, .failed:
            // The file and its metadata are already in `refused/` (the inbox moved them before returning): the phone shows them.
            Task { @MainActor in AppModel.shared.refreshRefused() }
            if let id = file.metadata?["id"] as? String, VoiceNoteID.isValid(id) {
                session.transferUserInfo(WatchStatusUpdate(id: id, status: .failed).dictionary)
            }
        }
    }

    func session(_ session: WCSession, activationDidCompleteWith state: WCSessionActivationState, error: Error?) {
        guard state == .activated else { return }
        Task { @MainActor in
            await AppModel.shared.drainWatchInbox() // a file staged before the app was last killed
            AppModel.shared.pushToWatch()
        }
    }

    func sessionDidBecomeInactive(_ session: WCSession) {}
    func sessionDidDeactivate(_ session: WCSession) { session.activate() }
    func sessionWatchStateDidChange(_ session: WCSession) {
        Task { @MainActor in AppModel.shared.pushToWatch() }
    }
}

/// Which notes came from the watch (a small list of ids, no text), so the phone knows whose status to send back.
struct WatchNoteIDs {
    let url: URL

    func load() -> Set<String> {
        guard let data = try? Data(contentsOf: url), let ids = try? JSONDecoder().decode([String].self, from: data) else { return [] }
        return Set(ids)
    }

    func save(_ ids: Set<String>) {
        if let data = try? JSONEncoder().encode(ids.sorted()) {
            try? data.write(to: url, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        }
    }
}
