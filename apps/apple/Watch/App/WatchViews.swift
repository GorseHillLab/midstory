import SwiftUI
import MidstoryKit

enum Route: Hashable {
    case item(String) // the item's reference
    case recording(String, WatchIntent)
    case notes
}

struct WatchRootView: View {
    @ObservedObject var model: WatchModel
    @State private var path: [Route] = []

    private func item(_ ref: String) -> WatchItem? { model.items.first { $0.reference == ref } }

    var body: some View {
        NavigationStack(path: $path) {
            List {
                if let why = model.phoneNote { Text(why).font(.footnote).foregroundStyle(.secondary) }
                if let p = model.outboxProblem { Text(p).font(.footnote).foregroundStyle(.red) }
                if let m = model.message { Text(m).font(.footnote).foregroundStyle(.secondary) }
                if model.demo { Text("Demo: invented items. Nothing is saved or sent.").font(.footnote).foregroundStyle(.secondary) }
                if model.items.isEmpty && !model.demo {
                    // Nothing from the iPhone yet (or a reviewer with no phone paired): the demo shows every screen with invented items.
                    Button("Try the demo") { model.startDemo() }.tint(.blue)
                }
                Section {
                    ForEach(model.items, id: \.reference) { i in
                        NavigationLink(value: Route.item(i.reference)) {
                            VStack(alignment: .leading, spacing: 2) {
                                Text(i.label).lineLimit(2)
                                Text(kindWords(i)).font(.caption2).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
                if model.demo && !LaunchOptions.demo {
                    Section { Button("Leave the demo") { path = []; model.leaveDemo() } }
                }
                #if DIRECT_PATH_EXPERIMENT
                Section { NavigationLink("Direct path (debug)") { DirectPathView() } }
                #endif
                Section {
                    NavigationLink(value: Route.notes) { Label(model.notes.isEmpty ? "Notes" : "Notes (\(model.notes.count))", systemImage: "waveform") }
                }
            }
            .navigationTitle("Midstory")
            .navigationDestination(for: Route.self) { route in
                switch route {
                case .item(let ref):
                    if let i = item(ref) { ItemView(model: model, item: i, path: $path) } else { Text("That item is gone.") }
                case .recording(let ref, let intent):
                    if let i = item(ref) { RecordingView(model: model, item: i, intent: intent, path: $path) } else { Text("That item is gone.") }
                case .notes:
                    NotesListView(model: model)
                }
            }
        }
        .task { await openRequestedScreen() }
    }

    private func kindWords(_ i: WatchItem) -> String {
        switch i.kind {
        case .question: return "Question"
        case .card: return "Card"
        case .line: return "Line"
        }
    }

    /// For the simulator: `--screen item|recording|notes`.
    private func openRequestedScreen() async {
        guard let screen = LaunchOptions.screen, let first = model.items.first(where: { $0.kind == .line && $0.canReword }) ?? model.items.first else { return }
        try? await Task.sleep(nanoseconds: 300_000_000)
        switch screen {
        case "item": path = [.item(first.reference)]
        case "recording":
            path = [.item(first.reference), .recording(first.reference, .detail)]
        case "notes":
            if model.demo { // a note on its way, so the status line has something to show
                await model.record(item: first, intent: .detail)
                try? await Task.sleep(nanoseconds: 1_200_000_000)
                model.stopRecording()
            }
            path = [.notes]
        default: break
        }
    }
}

struct ItemView: View {
    @ObservedObject var model: WatchModel
    let item: WatchItem
    @Binding var path: [Route]

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 8) {
                Text(item.label).font(.footnote)
                Button {
                    path.append(.recording(item.reference, .detail))
                } label: { Label("Add detail", systemImage: "mic.fill").frame(maxWidth: .infinity) }
                    .tint(.blue)
                if item.canReword {
                    Button {
                        path.append(.recording(item.reference, .reword))
                    } label: { Label("Reword", systemImage: "pencil").frame(maxWidth: .infinity) }
                }
            }
        }
        .navigationTitle("Note")
    }
}

struct RecordingView: View {
    @ObservedObject var model: WatchModel
    let item: WatchItem
    let intent: WatchIntent
    @Binding var path: [Route]
    private let countdown = RecordingCountdown()

    var body: some View {
        VStack(spacing: 8) {
            Text(item.label).font(.footnote).lineLimit(2)
            Text(countdown.text(elapsed: model.elapsed)).font(.system(size: 34, weight: .semibold, design: .rounded)).monospacedDigit()
                .foregroundStyle(model.isRecording ? .red : .secondary)
            if let why = model.message, !model.isRecording { Text(why).font(.footnote).foregroundStyle(.secondary) }
            if model.isRecording {
                Button(role: .destructive) { model.stopRecording(); path = [] } label: { Label("Stop and keep", systemImage: "stop.fill") }
            } else {
                Button { Task { await model.record(item: item, intent: intent) } } label: { Label("Record", systemImage: "mic.fill") }
                    .disabled(model.outboxProblem != nil)
            }
        }
        .navigationTitle(intent == .reword ? "Reword" : "Add detail")
        .task {
            // The demo starts at once, so a screen can be photographed without a tap.
            if LaunchOptions.screen == "recording" { await model.record(item: item, intent: intent) }
        }
        .onDisappear { if model.isRecording { model.cancelRecording() } }
    }
}

struct NotesListView: View {
    @ObservedObject var model: WatchModel

    var body: some View {
        List {
            if model.isOverLimit { Text("More than 50 notes are waiting. None are dropped.").font(.footnote) }
            if model.notes.isEmpty { Text("No notes yet.").foregroundStyle(.secondary) }
            ForEach(model.notes.sorted { $0.created > $1.created }, id: \.id) { n in
                VStack(alignment: .leading, spacing: 2) {
                    Text(n.created, style: .time).font(.footnote)
                    Text(statusWords(n)).font(.caption2).foregroundStyle(.secondary)
                }
                .swipeActions { Button(role: .destructive) { model.delete(n.id) } label: { Label("Delete", systemImage: "trash") } }
            }
        }
        .navigationTitle("Notes")
    }

    private func statusWords(_ n: WatchOutboxEntry) -> String {
        if n.transfer == .transferring && n.status == .onWatch { return "Sending to your iPhone…" }
        return n.shownStatus.words
    }
}
