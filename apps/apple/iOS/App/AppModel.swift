import SwiftUI
import UIKit
import UserNotifications
import WebKit
import MidstoryKit

/// What "Forget this Mac" does with the real parts: the background session and the keychain.
final class PhoneForgetEffects: PhoneEffects {
    private let store: TokenStore
    init(store: TokenStore) { self.store = store }
    func cancelUploads() async { await BackgroundUploader.shared.cancelAll() }
    func deleteToken(forAccount account: String) { try? store.deleteToken(forAccount: account) }
    func clearWebData() async {
        await WKWebsiteDataStore.default().removeData(ofTypes: WKWebsiteDataStore.allWebsiteDataTypes(), modifiedSince: .distantPast)
        await PagesSession.shared.reset()
    }
}

struct ClosureUploader: NoteUploading {
    let run: @Sendable (OutboxItem) async -> UploadOutcome
    func upload(_ item: OutboxItem) async -> UploadOutcome { await run(item) }
}

/// Everything the screens show, and every call to the Lookout. In demo mode the same code talks to `DemoLookout` instead of a Mac.
@MainActor
final class AppModel: ObservableObject {
    static let shared = AppModel()

    enum Mode: Equatable { case unpaired, demo, paired(URL) }

    @Published private(set) var mode: Mode = .unpaired
    @Published private(set) var asks: [Ask] = []
    @Published private(set) var summary: SummaryResponse? {
        // The Lookout's theme colours this app's own screens; with no summary (unpaired, or before the first read) it is `system`.
        didSet { OrganizerThemeSetting.shared.current = summary?.organizerTheme ?? .system }
    }
    @Published private(set) var changes: [Change] = []
    @Published private(set) var targets: TargetsResponse?
    @Published private(set) var outbox: [OutboxItem] = []
    @Published private(set) var records: [String: NoteRecord] = [:]
    @Published private(set) var statuses: [String: VoiceNoteStatus] = [:]
    /// One plain sentence for the person (an error, or what just happened). Cleared by the screens.
    @Published var message: String?
    /// Set when the Mac can't be reached; says why, in a sentence.
    @Published private(set) var offline: String?
    /// Set when the list of waiting notes can't be read: one sentence, shown, and no new note is recorded until it is fixed.
    @Published private(set) var outboxProblem: String?
    /// Recordings from the watch that the phone kept but won't send (a note it couldn't understand or store): one name each.
    @Published private(set) var refusedFromWatch: [String] = []
    @Published var busy = false
    @Published var pendingLink: AppLink?
    /// Bumped by the home-screen "Settings" quick action; the root view opens the Settings sheet (or, unpaired, the first screen).
    @Published private(set) var settingsRequests = 0
    func requestSettings() { settingsRequests += 1 }

    private(set) var demo: DemoLookout?
    private var client: APIClient?
    private var store: TokenStore = PhoneKeychainStore()
    private(set) var files = PhoneFiles.standard(demo: false)
    private(set) var box: Outbox
    /// Notes that came from the watch: their ids only, so statuses can go back to it.
    private(set) var watchNotes: Set<String> = []

    var isDemo: Bool { mode == .demo }
    /// The Mac this phone is paired with (nil in the demo and when unpaired).
    var pairedBase: URL? { if case .paired(let url) = mode { return url } else { return nil } }
    /// Notes made for another Mac: shown, never sent on their own.
    var heldNotes: [OutboxItem] { isDemo ? [] : box.held() }
    var base: URL? { if case .paired(let url) = mode { return url } else if isDemo { return DemoLookout.baseURL } else { return nil } }

    private init() {
        // First launch with empty preferences: a token left in the keychain by a deleted install belongs to nothing here.
        // Before the first unlock after a restart the keychain and the preferences can't be read: a background launch then would take
        // a paired phone for a fresh install and wipe its token. The check waits for a launch with protected data available.
        if !LaunchOptions.demo && UIApplication.shared.isProtectedDataAvailable {
            if FreshInstall.shouldClearKeychain(hasLaunchedBefore: Prefs.hasLaunched, pairedBase: Prefs.baseURL) {
                try? PhoneKeychainStore().deleteAll()
            }
            Prefs.hasLaunched = true
            // Phones paired on an earlier build never wrote the last host: fill it in from the paired address.
            if let filled = PairingPrompt.lastHost(stored: Prefs.lastPairedHost, pairedBase: Prefs.baseURL), filled != Prefs.lastPairedHost {
                Prefs.lastPairedHost = filled
            }
        }
        let opened = Outbox.open(storage: FileOutboxStorage(files: PhoneFiles.standard(demo: false)))
        box = opened.outbox
        outboxProblem = opened.problem
        BackgroundUploader.shared.onFinish = { [weak self] id, outcome in self?.recordUpload(id: id, outcome: outcome) }
        stampLegacy() // before any new pairing changes what "paired" means
        loadRecords() // notes the watch hands over before pairing are kept beside these
        watchNotes = WatchNoteIDs(url: files.root.appendingPathComponent("watch-notes.json")).load()
        if !LaunchOptions.demo { refreshRefused(); WatchBridge.shared.start() }
        if LaunchOptions.demo {
            enterDemo()
        } else if let base = Prefs.baseURL, let token = try? store.token(forAccount: PhonePairing.account(for: base)) {
            connect(base: base, token: token)
        }
    }

    /// Notes and records written before the phone recorded a Mac belong to the Mac paired now (this runs at launch, before a new
    /// pairing can change it). With no Mac paired they stay unmarked, and are held.
    private func stampLegacy() {
        guard NoteOwnership.shouldStampLegacy(alreadyDone: Prefs.legacyStamped) else { return } // once only: later notes without a Mac stay held
        defer { Prefs.legacyStamped = true }
        let known = Prefs.baseURL.map { PhonePairing.account(for: $0) }
        try? box.stampLegacy(mac: known)
        let store = NoteRecordStore(files: files)
        let loaded = store.load()
        if loaded.values.contains(where: { $0.mac == nil }), known != nil { store.save(loaded.stampingLegacy(mac: known)) }
    }

    /// Opens the stored list of waiting notes and the records beside it. A file that is there and can't be read keeps the app from
    /// recording new notes (and from saving over it); a missing file is just an empty list.
    private func openBox() {
        let opened = Outbox.open(storage: FileOutboxStorage(files: files))
        box = opened.outbox
        outboxProblem = opened.problem
        loadRecords()
    }

    private func loadRecords() {
        do {
            records = try NoteRecordStore(files: files).loadChecked()
            if outboxProblem == nil { dropRecords(for: records.keys.filter { id in !box.items.contains { $0.id == id } }) } // pruned notes
        } catch {
            records = [:]
            outboxProblem = OutboxProblem.sentence
        }
    }

    /// Forgets the record and the status of notes that left the outbox (delivered long ago, or their Mac was forgotten).
    private func dropRecords(for ids: [String]) {
        guard !ids.isEmpty else { return }
        for id in ids { records[id] = nil; statuses[id] = nil }
        if outboxProblem == nil { NoteRecordStore(files: files).save(records) }
    }

    /// The app came to the front: if the list couldn't be read before, try once more (a locked phone can read it after unlock).
    func recheckOutbox() {
        guard outboxProblem != nil, !isDemo else { return }
        let activeMac = box.activeMac
        openBox()
        box.activeMac = activeMac
        outbox = box.items
    }

    // MARK: modes

    private func connect(base: URL, token: String) {
        store = PhoneKeychainStore()
        files = PhoneFiles.standard(demo: false)
        openBox()
        client = try? APIClient(base: base, token: token, transport: URLSessionTransport())
        watchNotes = WatchNoteIDs(url: files.root.appendingPathComponent("watch-notes.json")).load()
        box.activeMac = PhonePairing.account(for: base)
        outbox = box.items
        demo = nil
        mode = client == nil ? .unpaired : .paired(base)
        BackgroundUploader.shared.reconnect()
    }

    /// The demo: a Lookout inside the app, with invented data. It holds no token, touches no keychain and writes only to a temporary folder.
    /// Counts the times the demo was started over, so the pages can load Waiting again.
    @Published private(set) var demoResets = 0
    /// Counts the pairings made in this run, so a console already on screen loads the front page again after "Pair again…".
    @Published private(set) var pairings = 0

    /// "Reset the demo" in Settings: a fresh Lookout with its first questions, an empty outbox, and Waiting on screen.
    func resetDemo() {
        guard isDemo else { return }
        enterDemo()
        demoResets += 1
    }

    func enterDemo() {
        let lookout = DemoLookout()
        demo = lookout
        store = MemoryTokenStore()
        files = PhoneFiles.standard(demo: true)
        try? FileManager.default.removeItem(at: files.root)
        files = PhoneFiles.standard(demo: true)
        box = (try? Outbox(storage: InMemoryOutboxStorage())) ?? (try! Outbox(storage: InMemoryOutboxStorage()))
        outboxProblem = nil
        client = try? APIClient(base: DemoLookout.baseURL, token: DemoLookout.token, transport: lookout, requireProof: false)
        records = [:]
        statuses = [:]
        outbox = []
        mode = .demo
        Task { await refresh() }
    }

    func leaveDemo() {
        demo = nil
        client = nil
        asks = []; summary = nil; changes = []; targets = nil; outbox = []; records = [:]; statuses = [:]
        // Back to the real files before anything else: with no Mac paired, a watch note handed over now must land in the real outbox,
        // not in the demo's in-memory one (lost at the next launch).
        store = PhoneKeychainStore()
        files = PhoneFiles.standard(demo: false)
        openBox()
        watchNotes = WatchNoteIDs(url: files.root.appendingPathComponent("watch-notes.json")).load()
        outbox = box.items
        mode = .unpaired
        if let base = Prefs.baseURL, let token = try? PhoneKeychainStore().token(forAccount: PhonePairing.account(for: base)) {
            connect(base: base, token: token)
            Task { await refresh() }
        }
    }

    // MARK: pairing

    func prompt(for text: String) throws -> PairingPrompt { try PairingPrompt.from(text) }

    func confirm(_ prompt: PairingPrompt) async {
        busy = true
        defer { busy = false }
        do {
            let previous = pairedBase
            let keychain = PhoneKeychainStore()
            let paired = try await PhonePairing.pair(prompt, transport: URLSessionTransport(), store: keychain,
                                                     deviceName: UIDevice.current.name, appVersion: Self.version)
            Prefs.baseURL = paired.base
            Prefs.lastPairedHost = paired.base.host
            Prefs.pairedAt = Date()
            await PagesSession.shared.reset()  // the pages sign in again, with a code from this pairing's token
            // A different Mac replaces the old one: its uploads stop and its token leaves the keychain.
            await PhoneForgetting.replace(old: previous, with: paired.base, effects: PhoneForgetEffects(store: keychain))
            if let old = previous, old != paired.base, let gone = try? box.removeDelivered(forMac: PhonePairing.account(for: old)) {
                dropRecords(for: gone)
            }
            if let token = try keychain.token(forAccount: PhonePairing.account(for: paired.base)) { connect(base: paired.base, token: token) }
            // The console is already on screen when someone pairs again while paired: sign its pages in with this pairing's token
            // (the reset above left them signed out) and send it back to the front page.
            pairings += 1
            await PagesSession.shared.signIn(model: self)
            try? box.resumeAfterPairing()
            message = "Paired with \(prompt.host)."
            await Self.askForNotificationRights()
            await refresh()
            await syncOutbox()
        } catch {
            message = error.localizedDescription
        }
    }

    func unpair() async {
        var base: URL?
        if case .paired(let current) = mode { base = current }
        await PhoneForgetting.forget(base: base, effects: PhoneForgetEffects(store: store))
        // The delivered notes of a forgotten Mac are only a record of what went there: they go too (undelivered ones stay, held).
        if let base = base, let gone = try? box.removeDelivered(forMac: PhonePairing.account(for: base)) { dropRecords(for: gone) }
        outbox = box.items
        Prefs.baseURL = nil
        await PagesSession.shared.reset()
        client = nil
        asks = []; summary = nil; changes = []; targets = nil; statuses = [:]
        mode = .unpaired
        pushToWatch() // the watch drops the item labels it holds
        try? await UNUserNotificationCenter.current().setBadgeCount(0)
    }

    /// The app came to the front (or woke in the background): the next request that carries the token checks the server again.
    func forgetProof() async { await client?.forgetProof() }

    /// What `PagesSession` needs to sign the pages in: the paired Mac's address, and a page code asked for with the app's token
    /// (after the server's proof; the code is spent by the web view's own request, and this app never sees a cookie).
    func pagesSignInRequest() async throws -> URLRequest {
        guard let client = client, case .paired(let base) = mode else { throw APIError.invalidArgument("This phone isn't paired yet.") }
        await client.forgetProof()  // a fresh check of the server before the token is sent
        let answer = try await client.pageCode()
        return try PagesSignIn.redemption(code: answer.code, pairedBase: base)
    }

    static var version: String { Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "0" }

    // MARK: reading

    func refresh() async {
        guard let client = client else { return }
        do {
            async let s = client.summary()
            async let a = client.asks()
            async let c = client.changes()
            async let t = client.targets()
            let (summary, asks, changes, targets) = try await (s, a, c, t)
            self.summary = summary
            self.asks = asks.asks
            self.changes = changes.changes
            self.targets = targets
            offline = nil
            await refreshNoteStatuses()
            pushToWatch()
            await updateBadge(summary)
        } catch let error as APIError {
            switch error {
            case .server(let status, _) where status == 401 || status == 403:
                offline = "This phone isn't paired with your Mac any more. Pair it again in Settings."
            case .transport:
                offline = "Waiting for your Mac (is Tailscale on? is your Mac awake?)"
            default:
                offline = error.localizedDescription
            }
        } catch {
            offline = error.localizedDescription
        }
    }

    func ask(_ id: String) -> Ask? { asks.first { $0.id == id } }

    private func refreshNoteStatuses() async {
        guard let client = client else { return }
        for (id, _) in records.sorted(by: { $0.value.made > $1.value.made }).prefix(20) {
            if let s = statuses[id], ["added", "kept", "answered", "discarded", "declined", "failed"].contains(s.state) { continue }
            guard outbox.first(where: { $0.id == id })?.state == .delivered else { continue }
            if let s = try? await client.voiceNoteStatus(id: id) { statuses[id] = s }
        }
    }

    // MARK: notes

    func sendTyped(item: String, intent: String, text: String) async -> Bool {
        guard let client = client else { return false }
        busy = true
        defer { busy = false }
        do {
            let r = try await client.note(item: item, intent: intent, text: text)
            message = r.kept ? "Kept for the next Commitments run." : "Added. You can undo it under Changes."
            await refresh()
            return true
        } catch {
            message = error.localizedDescription
            return false
        }
    }

    func discardNote(_ noteId: String) async {
        guard let client = client else { return }
        _ = try? await client.discardNote(id: noteId)
        statuses[noteId] = try? await client.voiceNoteStatus(id: noteId)
    }

    func noteToToday(_ noteId: String) async {
        guard let client = client else { return }
        do { _ = try await client.noteToToday(id: noteId); message = "Added to today's note." } catch { message = error.localizedDescription }
        statuses[noteId] = try? await client.voiceNoteStatus(id: noteId)
    }

    // MARK: the outbox

    func outboxItem(_ id: String) -> OutboxItem? { box.items.first { $0.id == id } }

    /// A recording is finished: keep it, put it in the outbox and send it.
    func enqueueRecording(file: URL, seconds: Double, target: VoiceNoteTarget, intent: VoiceNoteIntent) async {
        if let problem = outboxProblem { message = problem; return }
        do {
            let id = VoiceNoteID.make()
            try FileManager.default.createDirectory(at: files.audio, withIntermediateDirectories: true)
            let kept = files.audioFile(id)
            try FileManager.default.moveItem(at: file, to: kept)
            let digest = try FileDigest.sha256(of: kept)
            try box.enqueue(id: id, sha256: digest.hex, bytes: digest.bytes, seconds: seconds)
            records[id] = NoteRecord(id: id, target: target, intent: intent, made: Date(), seconds: seconds, mac: box.activeMac)
            NoteRecordStore(files: files).save(records)
            outbox = box.items
            message = "Saved. It will go to your Mac."
            await syncOutbox()
        } catch {
            message = error.localizedDescription
        }
    }

    /// Foreground, a network change or a background refresh: everything waiting is tried now, except notes the Mac refused because
    /// voice notes are off there (each try would upload the whole recording again). The person's "Try again now" sends those too.
    func retryNow(includingVoiceOff: Bool = false) async {
        try? box.retryNow(includingVoiceOff: includingVoiceOff)
        if let gone = try? box.pruneDelivered() { dropRecords(for: gone) } // delivered more than 7 days ago
        outbox = box.items
        await syncOutbox()
    }

    func syncOutbox() async {
        guard let client = client, !box.due().isEmpty else { outbox = box.items; return }
        if isDemo {
            let runner = OutboxRunner(outbox: box, uploader: ClosureUploader { [weak self] item in await self?.demoUpload(item) ?? .unreachable("gone") })
            _ = try? await runner.runDue()
            outbox = box.items
            await refreshNoteStatuses()
            return
        }
        guard case .paired(let base) = mode, let token = try? store.token(forAccount: PhonePairing.account(for: base)) else { return }
        do {
            // The server proves it is the Lookout before any upload task carries the token; a background task can't do that itself.
            try await client.proveServer()
            // Forget or a new pairing may have run during the wait: start nothing for a Mac that is no longer the paired one.
            guard case .paired(let now) = mode, now == base else { return }
        } catch {
            for item in box.due() { try? box.record(id: item.id, outcome: .unreachable(error.localizedDescription)) }
            outbox = box.items
            offline = error.localizedDescription
            return
        }
        for item in box.due() {
            guard let record = records[item.id], let meta = try? VoiceNoteMetadata(
                id: item.id, made: record.made, target: record.target, intent: record.intent,
                body: VoiceNoteBody(type: VoiceNoteBody.audioType, bytes: item.bytes, sha256: item.sha256, seconds: record.seconds)),
                  let request = try? UploadRequest.make(base: base, token: token, metadata: meta,
                                                                 fromWatch: watchNotes.contains(item.id)) else { continue }
            try? box.markSending(id: item.id)
            await BackgroundUploader.shared.start(item: item, request: request, file: files.audioFile(item.id))
        }
        outbox = box.items
    }

    private func demoUpload(_ item: OutboxItem) async -> UploadOutcome {
        guard let client = client, let record = records[item.id],
              let meta = try? VoiceNoteMetadata(id: item.id, made: record.made, target: record.target, intent: record.intent,
                                                body: VoiceNoteBody(type: VoiceNoteBody.audioType, bytes: item.bytes, sha256: item.sha256, seconds: record.seconds)),
              let data = try? Data(contentsOf: files.audioFile(item.id)) else { return .unreachable("The recording is missing.") }
        do {
            let reply = try await client.putVoiceNoteReply(meta, body: data, contentType: VoiceNoteBody.audioType)
            return UploadRequest.outcome(status: reply.status, body: reply.body, for: item, token: DemoLookout.token) // the demo's Mac gives a receipt too
        } catch {
            return .unreachable(error.localizedDescription)
        }
    }

    /// What a finished upload means: delivered only when the Mac's receipt verifies against the token of the Mac the note was sent to
    /// and the note's own digest. A missing token or receipt is a retry, never a delivery.
    func uploadOutcome(status: Int, body: Data, item: OutboxItem) -> UploadOutcome {
        let account = item.mac ?? pairedBase.map { PhonePairing.account(for: $0) }
        let token = account.flatMap { try? store.token(forAccount: $0) } ?? ""
        return UploadRequest.outcome(status: status, body: body, for: item, token: token)
    }

    func recordUpload(id: String, outcome: UploadOutcome) {
        try? box.record(id: id, outcome: outcome)
        outbox = box.items
        pushToWatch()
        Task { await refresh() }
    }

    /// "Send to this Mac" on a held note: it now belongs to the paired Mac, and goes.
    func sendHeldToThisMac(_ id: String) async {
        try? box.adoptHeld(id: id)
        records[id]?.mac = box.activeMac
        if outboxProblem == nil { NoteRecordStore(files: files).save(records) }
        outbox = box.items
        await syncOutbox()
    }

    func refreshRefused() { refusedFromWatch = isDemo ? [] : WatchBridge.shared.inbox.refusedNotes() }

    func deleteRefused(_ name: String) {
        WatchBridge.shared.inbox.deleteRefused(name)
        refreshRefused()
    }

    func removeFromOutbox(_ id: String) {
        try? box.remove(id: id)
        records[id] = nil
        if outboxProblem == nil { NoteRecordStore(files: files).save(records) }
        outbox = box.items
    }

    // MARK: badge and notifications

    static func askForNotificationRights() async {
        _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.badge, .alert, .sound])
    }

    private func updateBadge(_ summary: SummaryResponse) async {
        guard !isDemo else { return }
        try? await UNUserNotificationCenter.current().setBadgeCount(summary.waiting)
    }

    /// `BGAppRefreshTask`: update the badge, post a local notification for a new blocking question, and try the outbox again.
    /// The notification says a number and nothing else (no question text), as private mode does.
    func backgroundRefresh() async {
        guard !isDemo, let client = client else { return }
        await client.forgetProof()
        if let s = try? await client.summary() {
            summary = s
            await updateBadge(s)
            if s.blocking > Prefs.lastBlocking {
                let content = UNMutableNotificationContent()
                content.title = "Midstory"
                content.body = s.blocking == 1 ? "1 question waiting" : "\(s.blocking) questions waiting"
                content.sound = .default
                let request = UNNotificationRequest(identifier: "blocking-ask", content: content, trigger: nil)
                try? await UNUserNotificationCenter.current().add(request)
            }
            Prefs.lastBlocking = s.blocking
        }
        await retryNow()
    }

    // MARK: links

    func open(_ url: URL) {
        if let link = AppLink.parse(url) { pendingLink = link }
    }

    // MARK: the watch

    /// Moves what the watch handed over (already safe in the app's own folder) into the outbox, then sends it.
    func drainWatchInbox() async {
        guard !isDemo else { return }
        let report = WatchBridge.shared.inbox.drain(into: self)
        refreshRefused()
        if !report.queued.isEmpty || !report.refused.isEmpty { pushToWatch() }
        outbox = box.items
        if !report.queued.isEmpty { await syncOutbox() }
    }

    /// The item list and each watch note's status, for the watch. Nothing is sent in demo mode.
    func pushToWatch() {
        guard !isDemo else { return }
        // Unpaired means an empty list, as a state: a push the session refused is sent again on the next try.
        if let context = WatchContext.forPhone(paired: pairedBase != nil, targets: targets) { WatchBridge.shared.push(context: context) }
        var out: [String: WatchNoteStatus] = [:]
        for id in watchNotes { out[id] = WatchNoteStatus.from(outbox: outboxItem(id)?.state, server: statuses[id]?.state) }
        WatchBridge.shared.push(statuses: out)
    }
}

/// A note from the watch joins the existing outbox, so the existing upload path sends it: proof first, then a background `PUT`, resent
/// by note id until the Mac confirms the digest. The phone's list of targets isn't consulted: a note made against a stale list is sent
/// all the same, and the Mac decides.
extension AppModel: @preconcurrency WatchNoteSink {
    func accept(_ m: VoiceNoteMetadata, stagedFile: URL) throws {
        guard outboxProblem == nil else { throw OutboxError.storageUnreadable } // the file stays staged for the next drain
        if let existing = box.items.first(where: { $0.id == m.id }) {
            guard existing.sha256 == m.body.sha256 else { throw OutboxError.conflict }
            try? FileManager.default.removeItem(at: stagedFile) // a second delivery of the same note
            return
        }
        try FileManager.default.createDirectory(at: files.audio, withIntermediateDirectories: true)
        let kept = files.audioFile(m.id)
        if !FileManager.default.fileExists(atPath: kept.path) { try FileManager.default.moveItem(at: stagedFile, to: kept) }
        // A note made before the current pairing was not made for this Mac: it is kept without a Mac, so it is held, never stamped.
        let forThisMac = NoteOwnership.madeForCurrentMac(made: m.made, pairedAt: Prefs.pairedAt)
        try box.enqueue(id: m.id, sha256: m.body.sha256, bytes: m.body.bytes, seconds: m.body.seconds, forActiveMac: forThisMac)
        records[m.id] = NoteRecord(id: m.id, target: m.target, intent: m.intent, made: m.made, seconds: m.body.seconds,
                                   mac: forThisMac ? box.activeMac : nil)
        NoteRecordStore(files: files).save(records)
        watchNotes.insert(m.id)
        WatchNoteIDs(url: files.root.appendingPathComponent("watch-notes.json")).save(watchNotes)
    }
}
