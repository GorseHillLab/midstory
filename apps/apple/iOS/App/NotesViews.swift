import SwiftUI
import AVFoundation
import MidstoryKit

/// What a note can be tied to, as one list: a line (`Commitments/Open.md` or today's note), or a waiting question or card.
private enum NoteTarget: Hashable {
    case line(TargetLineBox)
    case ask(String, String, String) // id, kind, title

    struct TargetLineBox: Hashable { let item: String; let path: String; let text: String; let canReword: Bool }

    var label: String {
        switch self {
        case .line(let l): return NoteLineLabel.clean(l.text)
        case .ask(_, _, let title): return title
        }
    }

    var voiceTarget: VoiceNoteTarget {
        switch self {
        case .line(let l): return .line(item: l.item)
        case .ask(let id, let kind, _): return kind == "card" ? .card(id: id) : .question(id: id)
        }
    }
}

struct NotesView: View {
    @ObservedObject var model: AppModel
    var onDone: (() -> Void)? = nil
    @State private var chosen: NoteTarget?
    @State private var intent: VoiceNoteIntent = .detail
    @State private var text = ""
    @State private var recording = false

    private var targets: [NoteTarget] {
        let lines = (model.targets?.lines ?? []).map { NoteTarget.line(.init(item: $0.item, path: $0.path, text: $0.text, canReword: $0.canReword)) }
        let asks = (model.targets?.asks ?? []).map { NoteTarget.ask($0.id, $0.kind, $0.title) }
        return lines + asks
    }

    private var current: NoteTarget? { chosen ?? targets.first }

    private var canReword: Bool { if case .line(let l)? = current { return l.canReword } else { return false } }
    private var isLine: Bool { if case .line? = current { return true } else { return false } }

    var body: some View {
        NavigationStack {
            Form {
                if let why = model.offline { Section { Label(why, systemImage: "wifi.exclamationmark").font(.callout) } }
                Section("What is it about?") {
                    if targets.isEmpty {
                        Text("Nothing to tie a note to yet. Pull down to look again.").foregroundStyle(.secondary)
                    }
                    ForEach(targets, id: \.self) { t in
                        Button {
                            chosen = t
                            if !canRewordFor(t) { intent = .detail }
                        } label: {
                            HStack {
                                Text(t.label).lineLimit(2).foregroundStyle(.primary)
                                Spacer()
                                if t == current { Image(systemName: "checkmark").foregroundStyle(.tint) }
                            }
                        }
                    }
                }
                if current != nil {
                    if canReword {
                        Section {
                            Picker("What to do", selection: $intent) {
                                Text("Add a detail").tag(VoiceNoteIntent.detail)
                                Text("Reword it").tag(VoiceNoteIntent.reword)
                            }.pickerStyle(.segmented)
                            if intent == .reword {
                                Text("A reword is kept for the next Commitments run, which proposes the new line for you to approve.")
                                    .font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                    if isLine {
                        Section("Type it") {
                            TextField("Your note", text: $text, axis: .vertical).lineLimit(2...6)
                            Button("Send") { sendTyped() }.disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || model.busy)
                        }
                    }
                    Section("Or say it") {
                        if let problem = model.outboxProblem { Text(problem).font(.callout).foregroundStyle(.red) }
                        Button { recording = true } label: { Label("Record a note", systemImage: "mic") }
                            .disabled(model.outboxProblem != nil)
                        Text("Up to 2 minutes. If your Mac is asleep or Tailscale is off, it waits here and goes when it can.")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
                refusedSection
                heldSection
                outboxSection
                recentSection
            }
            .organizerForm()
            .navigationTitle("Record a note")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { if let onDone = onDone { ToolbarItem(placement: .confirmationAction) { Button("Done", action: onDone) } } }
            .refreshable { await model.refresh(); await model.retryNow() }
            .task { await model.refresh() }
        }
        .sheet(isPresented: $recording) {
            if let t = current {
                RecorderSheet(model: model, target: t.voiceTarget, intent: isLine ? intent : .detail, title: t.label, isPresented: $recording)
            }
        }
    }

    private func canRewordFor(_ t: NoteTarget) -> Bool { if case .line(let l) = t { return l.canReword } else { return false } }

    private func sendTyped() {
        guard case .line(let l)? = current else { return }
        let body = text
        Task { if await model.sendTyped(item: l.item, intent: intent.rawValue, text: body) { text = "" } }
    }

    /// Recordings from the watch that the phone kept but won't send, so the watch's "see your phone" points at something real.
    @ViewBuilder private var refusedSection: some View {
        if !model.refusedFromWatch.isEmpty {
            Section {
                ForEach(model.refusedFromWatch, id: \.self) { name in
                    HStack {
                        Text("A recording from your watch")
                        Spacer()
                        Button("Delete", role: .destructive) { model.deleteRefused(name) }.buttonStyle(.bordered)
                    }
                }
            } header: { Text("From your watch, not sent") } footer: {
                Text("The phone couldn't send these (a newer watch app, or a recording that didn't arrive whole). They are kept here until you delete them.")
            }
        }
    }

    /// Notes made for a Mac other than the one this phone is paired with. Never sent on their own.
    @ViewBuilder private var heldSection: some View {
        let held = model.heldNotes
        if !held.isEmpty {
            Section {
                ForEach(held, id: \.id) { item in
                    VStack(alignment: .leading, spacing: 8) {
                        Text(model.records[item.id].map { $0.seconds.map { "Recording, \(Int($0)) s" } ?? "Recording" } ?? "Recording")
                        Text(NoteWords.held(item)).font(.caption).foregroundStyle(.secondary)
                        HStack {
                            Button("Send to this Mac") { Task { await model.sendHeldToThisMac(item.id) } }
                            Spacer()
                            Button("Delete", role: .destructive) { model.removeFromOutbox(item.id) }
                        }
                        .buttonStyle(.bordered)
                    }
                }
            } header: { Text("Made for another Mac") } footer: {
                Text("These were recorded before you paired with this Mac. They are not sent unless you choose to send them.")
            }
        }
    }

    @ViewBuilder private var outboxSection: some View {
        let waiting = model.outbox.filter { $0.state != .delivered && model.box.isForActiveMac($0) }
        if !waiting.isEmpty {
            Section("Waiting to go") {
                ForEach(waiting, id: \.id) { item in
                    VStack(alignment: .leading, spacing: 4) {
                        Text(model.records[item.id].map { $0.seconds.map { "Recording, \(Int($0)) s" } ?? "Recording" } ?? "Recording")
                        Text(item.stale ? "Not delivered after 7 days. " + NoteWords.outbox(item) : NoteWords.outbox(item))
                            .font(.caption).foregroundStyle(.secondary)
                    }
                    .swipeActions { Button("Delete", role: .destructive) { model.removeFromOutbox(item.id) } }
                }
                if model.outbox.filter({ $0.state != .delivered }).count > 50 {
                    Text("More than 50 notes are waiting. Nothing is dropped; check that your Mac is on and reachable.").font(.caption)
                }
                Button("Try again now") { Task { await model.retryNow(includingVoiceOff: true) } }
            }
        }
    }

    @ViewBuilder private var recentSection: some View {
        let recent = model.records.values.sorted { $0.made > $1.made }.filter { model.statuses[$0.id] != nil }.prefix(5)
        if !recent.isEmpty {
            Section("Recent notes") {
                ForEach(Array(recent), id: \.id) { r in
                    if let s = model.statuses[r.id] {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(NoteWords.status(s)).font(.callout)
                            if let t = s.transcript, !t.isEmpty { Text(t).font(.caption).foregroundStyle(.secondary) }
                            if s.state == "held" {
                                HStack {
                                    Button("Add to today") { Task { await model.noteToToday(r.id) } }
                                    Button("Discard", role: .destructive) { Task { await model.discardNote(r.id) } }
                                }.buttonStyle(.bordered)
                            }
                        }
                    }
                }
            }
        }
    }
}

// MARK: recording

/// A recorder. The real one needs the microphone; the demo's makes a small stand-in file, so demo mode never asks for it.
@MainActor
final class VoiceRecorder: NSObject, ObservableObject, AVAudioRecorderDelegate {
    static let limit: TimeInterval = VoiceNoteBody.maxSeconds

    @Published private(set) var elapsed: TimeInterval = 0
    @Published private(set) var isRecording = false
    @Published var problem: String?
    private var recorder: AVAudioRecorder?
    private var timer: Timer?
    private var file: URL?
    private let demo: Bool

    init(demo: Bool) { self.demo = demo }

    var remaining: Int { max(0, Int(Self.limit - elapsed.rounded(.down))) }

    func start() async {
        problem = nil
        let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString + ".m4a")
        file = url
        if !demo {
            let granted = await AVAudioApplication.requestRecordPermission()
            guard granted else { problem = "Microphone access is off. Turn it on in Settings to record."; return }
            do {
                let session = AVAudioSession.sharedInstance()
                try session.setCategory(.playAndRecord, mode: .default, options: [.allowBluetoothHFP])
                try session.setActive(true)
                // AAC in an .m4a file, mono, 32 kbit/s: two minutes is well under the 4 MB the Mac accepts.
                let settings: [String: Any] = [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: 22_050, AVNumberOfChannelsKey: 1,
                                               AVEncoderBitRateKey: 32_000, AVEncoderAudioQualityKey: AVAudioQuality.medium.rawValue]
                let r = try AVAudioRecorder(url: url, settings: settings)
                r.delegate = self
                guard r.record(forDuration: Self.limit) else { problem = "The recording could not start."; return }
                recorder = r
            } catch {
                problem = error.localizedDescription
                return
            }
        }
        elapsed = 0
        isRecording = true
        timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
            Task { @MainActor in
                guard let self = self, self.isRecording else { return }
                self.elapsed = self.recorder?.currentTime ?? self.elapsed + 0.25
                if self.elapsed >= Self.limit { self.stop() }
            }
        }
    }

    /// Stops and returns the file and its length, or nil if nothing was recorded.
    @discardableResult
    func stop() -> (file: URL, seconds: Double)? {
        timer?.invalidate()
        timer = nil
        guard isRecording, let url = file else { return nil }
        isRecording = false
        file = nil // from here the caller owns the file; a later cancel() must not delete it
        let seconds = min(elapsed, Self.limit)
        recorder?.stop()
        recorder = nil
        if demo { try? Data(repeating: 0x2a, count: 4_000).write(to: url) }
        guard FileManager.default.fileExists(atPath: url.path), seconds > 0.3 else {
            try? FileManager.default.removeItem(at: url)
            return nil
        }
        return (url, seconds)
    }

    func cancel() {
        timer?.invalidate()
        timer = nil
        isRecording = false
        recorder?.stop()
        recorder = nil
        if let f = file { try? FileManager.default.removeItem(at: f) }
    }
}

struct RecorderSheet: View {
    @ObservedObject var model: AppModel
    let target: VoiceNoteTarget
    let intent: VoiceNoteIntent
    let title: String
    @Binding var isPresented: Bool
    @StateObject private var recorder: VoiceRecorder

    init(model: AppModel, target: VoiceNoteTarget, intent: VoiceNoteIntent, title: String, isPresented: Binding<Bool>) {
        self.model = model
        self.target = target
        self.intent = intent
        self.title = title
        self._isPresented = isPresented
        self._recorder = StateObject(wrappedValue: VoiceRecorder(demo: AppModel.shared.isDemo))
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 20) {
                Text(title).font(.headline).multilineTextAlignment(.center).lineLimit(3)
                Text(intent == .reword ? "Say how the line should change." : "Say what you want to add.").foregroundStyle(.secondary)
                Text(recorder.isRecording ? "\(recorder.remaining / 60):" + String(format: "%02d", recorder.remaining % 60) + " left" : "Up to 2 minutes")
                    .font(.system(.title, design: .monospaced))
                Button {
                    if recorder.isRecording {
                        if let r = recorder.stop() { finish(r.file, r.seconds) }
                    } else {
                        Task { await recorder.start() }
                    }
                } label: {
                    Image(systemName: recorder.isRecording ? "stop.circle.fill" : "record.circle")
                        .font(.system(size: 84)).foregroundStyle(.red)
                }
                .accessibilityLabel(recorder.isRecording ? "Stop and send" : "Record")
                if let p = recorder.problem { Text(p).foregroundStyle(.red).font(.callout) }
                if model.isDemo { Text("Demo: no microphone is used.").font(.caption).foregroundStyle(.secondary) }
                Spacer()
            }
            .padding()
            .navigationTitle("Record a note")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { recorder.cancel(); isPresented = false } } }
        }
        .interactiveDismissDisabled(recorder.isRecording)
        .onDisappear { recorder.cancel() }
    }

    private func finish(_ file: URL, _ seconds: Double) {
        isPresented = false
        Task { await model.enqueueRecording(file: file, seconds: seconds, target: target, intent: intent) }
    }
}
