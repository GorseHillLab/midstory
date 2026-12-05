import Foundation
import WatchConnectivity
import MidstoryKit

/// Everything the watch screens show. The watch never calls the Mac and holds no token: it records, keeps the recording in its own
/// outbox, hands it to the iPhone with `WCSession.transferFile`, and shows the statuses the iPhone sends back (design, section 3).
@MainActor
final class WatchModel: NSObject, ObservableObject {
    static let shared = WatchModel()

    @Published private(set) var items: [WatchItem] = []
    @Published private(set) var notes: [WatchOutboxEntry] = []
    @Published private(set) var phoneNote: String?
    @Published var message: String?
    /// Set when the list of waiting notes can't be read: one sentence, and no new note is recorded until it is fixed.
    @Published private(set) var outboxProblem: String?
    let recorder = Recorder()

    /// True in the demo: the `--demo` launch option, or "Try the demo" on the empty screen. Nothing in it touches the phone or the real outbox.
    @Published private(set) var demo = LaunchOptions.demo
    private var files: WatchFiles
    private var outbox: WatchOutbox
    private var transferrer: FileTransferring?
    private var currentId: String?
    private var current: (item: WatchItem, intent: WatchIntent)?
    private var demoTimer: Timer?
    private var demoElapsed: Double = 0

    private override init() {
        files = WatchFiles.standard(demo: LaunchOptions.demo)
        let opened = WatchOutbox.open(storage: LaunchOptions.demo ? InMemoryWatchOutboxStorage() : FileWatchOutboxStorage(files: files))
        outbox = opened.outbox
        outboxProblem = opened.problem
        super.init()
        notes = outbox.entries
        if demo {
            items = DemoItems.items
            transferrer = DemoTransferrer(model: self)
        } else {
            items = ContextStore.load(from: files.context)?.items ?? []
            if items.isEmpty { phoneNote = "Open Midstory on your iPhone to get your list." }
            if WCSession.isSupported() {
                let s = WCSession.default
                s.delegate = self
                s.activate()
            }
        }
    }


    /// "Try the demo" on the empty screen: invented items, a recording that is a fake (no microphone), a stand-in for the phone that
    /// answers on a timer, and an outbox in memory. Nothing is saved and nothing is sent; the real outbox is untouched.
    func startDemo() {
        guard !demo, !recorder.isRecording else { return }
        demo = true
        files = WatchFiles.standard(demo: true)
        outbox = WatchOutbox.open(storage: InMemoryWatchOutboxStorage()).outbox
        outboxProblem = nil
        notes = outbox.entries
        items = DemoItems.items
        phoneNote = nil
        message = nil
        transferrer = DemoTransferrer(model: self)
    }

    /// Back to the real list: the watch's own outbox and the last list the phone sent. What the system reported while the demo ran
    /// was set aside, so the outstanding transfers are read again now.
    func leaveDemo() {
        guard demo, !LaunchOptions.demo else { return }
        demoTimer?.invalidate()
        demoRecording = false
        currentId = nil // a stand-in recording left over from the demo must never reach the real folder or the phone
        current = nil
        demo = false
        files = WatchFiles.standard(demo: false)
        let opened = WatchOutbox.open(storage: FileWatchOutboxStorage(files: files))
        outbox = opened.outbox
        outboxProblem = opened.problem
        message = nil
        items = ContextStore.load(from: files.context)?.items ?? []
        phoneNote = items.isEmpty ? "Open Midstory on your iPhone to get your list." : nil
        transferrer = nil
        if WCSession.isSupported(), WCSession.default.activationState == .activated {
            let s = WCSession.default
            activated(outstanding: Set(s.outstandingFileTransfers.compactMap { $0.file.metadata?["id"] as? String }),
                      context: WatchContext(dictionary: s.receivedApplicationContext))
        } else {
            notes = outbox.entries
        }
    }

    /// The system's own reports (the phone's list and statuses, a finished transfer) are ignored while the demo runs.
    fileprivate func fromSystem(_ work: () -> Void) { if !demo { work() } }

    var canRecord: Bool { !recorder.isRecording && outboxProblem == nil }

    // MARK: recording

    /// Starts a note about `item`. The id is minted now (128 random bits), and the audio is written straight into the watch's own folder.
    func record(item: WatchItem, intent: WatchIntent) async {
        guard !recorder.isRecording else { return }
        if let problem = outboxProblem { message = problem; return }
        let id = VoiceNoteID.make()
        currentId = id
        current = (item, intent)
        message = nil
        if demo {
            demoElapsed = 0
            demoRecording = true
            demoTimer?.invalidate()
            demoTimer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
                Task { @MainActor in self?.demoTick() }
            }
            return
        }
        await recorder.start(to: files.audioFile(id)) { [weak self] file, seconds in self?.finished(file: file, seconds: seconds) }
        if let why = recorder.failure { message = why }
    }

    func stopRecording() {
        if demo { finishDemo() } else { recorder.stop() }
    }

    func cancelRecording() {
        if demo { demoTimer?.invalidate(); demoRecording = false } else { recorder.cancel() }
    }

    private func finished(file: URL, seconds: Double) {
        guard let id = currentId, let chosen = current else { return }
        currentId = nil
        current = nil
        if seconds < WatchRecording.minSeconds {
            try? FileManager.default.removeItem(at: file)
            message = "That was too short to keep."
            return
        }
        do {
            let digest = try FileDigest.sha256(of: file)
            let meta = try VoiceNoteMetadata(id: id, made: Date(), target: chosen.item.target, intent: chosen.intent.voiceIntent,
                                             body: VoiceNoteBody(type: VoiceNoteBody.audioType, bytes: digest.bytes, sha256: digest.hex,
                                                                 seconds: (seconds * 10).rounded() / 10))
            try outbox.add(meta)
            notes = outbox.entries
            message = "Saved. It goes to your iPhone."
            sendPending()
        } catch {
            try? FileManager.default.removeItem(at: file)
            message = error.localizedDescription
        }
    }

    // MARK: demo recording (a fake: no microphone, a few bytes of invented "audio")

    @Published private(set) var demoRecording = false
    var elapsed: Double { demo ? demoElapsed : recorder.elapsed }
    var isRecording: Bool { demo ? demoRecording : recorder.isRecording }

    private func demoTick() {
        guard demo else { demoTimer?.invalidate(); return } // a tick that outlived the demo does nothing
        demoElapsed += 0.25
        objectWillChange.send()
        if RecordingCountdown().isDone(elapsed: demoElapsed) { finishDemo() }
    }

    private func finishDemo() {
        demoTimer?.invalidate()
        demoRecording = false
        guard demo else { return } // only the demo makes a stand-in recording
        guard current != nil, let id = currentId else { return }
        let file = files.audioFile(id)
        try? Data("invented audio for the demo".utf8).write(to: file)
        finished(file: file, seconds: max(demoElapsed, 1))
    }

    // MARK: sending

    func sendPending() {
        guard let t = transferrer else { return }
        _ = try? outbox.sendPending(via: t, audio: { [files] in files.audioFile($0) })
        notes = outbox.entries
    }

    func delete(_ id: String) {
        try? outbox.remove(id: id)
        notes = outbox.entries
    }

    var isOverLimit: Bool { outbox.isOverLimit }

    /// The app came to the front: anything that failed or never went is handed to the system again, and old notes are marked.
    /// (Not called from the failure callback itself, so a failure that repeats at once can't spin.)
    func foreground() {
        if outboxProblem != nil, !demo { // a locked watch can read the list after unlock: try once more
            let opened = WatchOutbox.open(storage: FileWatchOutboxStorage(files: files))
            outbox = opened.outbox
            outboxProblem = opened.problem
        }
        try? outbox.refreshStale()
        notes = outbox.entries
        sendPending()
    }

    fileprivate func transferDone(id: String, error: String?) {
        try? outbox.transferFinished(id: id, error: error)
        notes = outbox.entries
    }

    fileprivate func apply(_ update: WatchStatusUpdate) {
        try? outbox.apply(update)
        notes = outbox.entries
    }

    fileprivate func apply(_ context: WatchContext) {
        items = context.items
        ContextStore.save(context, to: files.context)
        phoneNote = context.items.isEmpty ? "Nothing waiting right now." : nil
    }

    fileprivate func activated(outstanding: Set<String>, context: WatchContext?) {
        transferrer = SessionTransferrer()
        try? outbox.reconcile(outstandingIDs: outstanding)
        try? outbox.refreshStale()
        if let c = context { apply(c) }
        notes = outbox.entries
        sendPending()
    }

    // MARK: demo statuses

    /// In the demo the "phone" answers on a timer: sent, on the Mac, added.
    fileprivate func demoJourney(id: String) {
        let steps: [(Double, WatchNoteStatus)] = [(1, .onPhone), (3, .onMac), (5, .added)]
        for (delay, status) in steps {
            DispatchQueue.main.asyncAfter(deadline: .now() + delay) { [weak self] in
                self?.apply(WatchStatusUpdate(id: id, status: status))
            }
        }
    }
}

/// `WCSession.transferFile`: the system queues it, keeps going when the app isn't running, and delivers it when the phone is in reach.
struct SessionTransferrer: FileTransferring {
    func transfer(file: URL, metadata: [String: Any], id: String) {
        _ = WCSession.default.transferFile(file, metadata: metadata)
    }
}

/// The demo's stand-in for the system's queue: "transfers" at once.
struct DemoTransferrer: FileTransferring {
    weak var model: WatchModel?
    init(model: WatchModel) { self.model = model }
    func transfer(file: URL, metadata: [String: Any], id: String) {
        Task { @MainActor [weak model] in
            try? await Task.sleep(nanoseconds: 500_000_000)
            model?.transferDone(id: id, error: nil)
            model?.demoJourney(id: id)
        }
    }
}

extension WatchModel: WCSessionDelegate {
    nonisolated func session(_ session: WCSession, activationDidCompleteWith state: WCSessionActivationState, error: Error?) {
        guard state == .activated else { return }
        let outstanding = Set(session.outstandingFileTransfers.compactMap { $0.file.metadata?["id"] as? String })
        let context = WatchContext(dictionary: session.receivedApplicationContext)
        Task { @MainActor in self.fromSystem { self.activated(outstanding: outstanding, context: context) } }
    }

    nonisolated func session(_ session: WCSession, didReceiveApplicationContext applicationContext: [String: Any]) {
        guard let context = WatchContext(dictionary: applicationContext) else { return }
        Task { @MainActor in self.fromSystem { self.apply(context) } }
    }

    nonisolated func session(_ session: WCSession, didReceiveUserInfo userInfo: [String: Any] = [:]) {
        guard let update = WatchStatusUpdate(dictionary: userInfo) else { return }
        Task { @MainActor in self.fromSystem { self.apply(update) } }
    }

    /// The system finished a transfer: only now does the watch's copy go.
    nonisolated func session(_ session: WCSession, didFinish fileTransfer: WCSessionFileTransfer, error: Error?) {
        guard let id = fileTransfer.file.metadata?["id"] as? String else { return }
        let why = error?.localizedDescription
        Task { @MainActor in self.fromSystem { self.transferDone(id: id, error: why) } }
    }
}
