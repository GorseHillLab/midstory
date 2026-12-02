import SwiftUI
import MidstoryKit

struct WaitingView: View {
    @ObservedObject var model: AppModel
    @Binding var path: [String]
    @Binding var showSettings: Bool

    var body: some View {
        NavigationStack(path: $path) {
            List {
                if let why = model.offline {
                    Section { Label(why, systemImage: "wifi.exclamationmark").font(.callout) }
                }
                if model.isDemo {
                    Section { Label("Demo: invented questions, no Mac.", systemImage: "play.rectangle").font(.callout).foregroundStyle(.secondary) }
                }
                if model.asks.isEmpty && model.offline == nil {
                    Section { Text("Nothing is waiting for you.").foregroundStyle(.secondary) }
                }
                ForEach(groups, id: \.title) { group in
                    Section(group.title) {
                        ForEach(group.asks, id: \.id) { ask in
                            NavigationLink(value: ask.id) { AskRow(ask: ask) }
                        }
                    }
                }
            }
            .navigationTitle("Waiting")
            .navigationDestination(for: String.self) { id in
                if let ask = model.ask(id) { AskDetail(model: model, ask: ask) } else { Text("That question has been answered.").padding() }
            }
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button { showSettings = true } label: { Image(systemName: "gearshape") }.accessibilityLabel("Settings")
                }
            }
            .refreshable { await model.refresh() }
        }
    }

    private var groups: [(title: String, asks: [Ask])] {
        let blocking = model.asks.filter { $0.blocks }
        let questions = model.asks.filter { !$0.blocks && $0.kind == "question" }
        let cards = model.asks.filter { $0.kind == "card" }
        return [("Holding up a job", blocking), ("Questions", questions), ("For your information", cards)].filter { !$0.1.isEmpty }
    }
}

struct AskRow: View {
    let ask: Ask
    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(ask.title).font(.headline)
            Text(ask.body).font(.subheadline).foregroundStyle(.secondary).lineLimit(2)
        }
    }
}

struct AskDetail: View {
    @ObservedObject var model: AppModel
    let ask: Ask
    @Environment(\.dismiss) private var dismiss
    @State private var reply = ""
    @State private var recording = false

    /// Exactly the options the Mac would apply a change for, when it can't show the change (the Mac says which: `applies`).
    private var blocked: Set<String> { ask.blockedOptionIds }

    var body: some View {
        List {
            Section { Text(ask.body) }
            if let plan = ask.plan {
                Section("The change") {
                    if plan.ok {
                        ForEach(plan.diffs, id: \.path) { d in
                            VStack(alignment: .leading, spacing: 6) {
                                Text(d.path).font(.caption.bold())
                                DiffText(diff: d.diff)
                            }
                        }
                    } else {
                        Label("This change can't be shown right now, so it can't be approved from here. Look at it on your Mac.", systemImage: "exclamationmark.triangle")
                            .font(.callout)
                    }
                }
            }
            if let draft = model.draft(for: ask.id) {
                Section("Your draft reply") {
                    Text(draft.status.transcript ?? "").textSelection(.enabled)
                    Text("Nothing is answered until you press Send.").font(.caption).foregroundStyle(.secondary)
                    ForEach(ask.options, id: \.id) { o in
                        Button("Send with “\(o.label)”") {
                            Task { await model.sendDraft(draft.record.id, ask: ask, option: o.id); dismiss() }
                        }
                        .disabled(blocked.contains(o.id))
                    }
                    Button("Send the draft only") { Task { await model.sendDraft(draft.record.id, ask: ask, option: nil); dismiss() } }
                    Button("Discard the draft", role: .destructive) { Task { await model.discardNote(draft.record.id) } }
                }
            }
            if ask.kind == "question" {
                Section("Answer") {
                    TextField("Add a few words (optional)", text: $reply, axis: .vertical).lineLimit(1...4)
                    ForEach(ask.options, id: \.id) { o in
                        Button {
                            Task { if await model.answer(ask, option: o.id, text: reply.isEmpty ? nil : reply) { dismiss() } }
                        } label: {
                            HStack { Text(o.label); if o.recommended { Spacer(); Text("Suggested").font(.caption).foregroundStyle(.secondary) } }
                        }
                        .disabled(model.busy || blocked.contains(o.id))
                    }
                }
                Section("Reply by voice") {
                    Button { recording = true } label: { Label("Record a reply", systemImage: "mic") }
                    Text("Your Mac turns it into a draft. You read it and press Send.").font(.caption).foregroundStyle(.secondary)
                }
            } else {
                Section {
                    Button("Dismiss this card") { Task { if await model.dismiss(ask) { dismiss() } } }
                    Button { recording = true } label: { Label("Record a note about this", systemImage: "mic") }
                }
            }
        }
        .navigationTitle(ask.title)
        .navigationBarTitleDisplayMode(.inline)
        .sheet(isPresented: $recording) {
            RecorderSheet(model: model, target: ask.kind == "card" ? .card(id: ask.id) : .question(id: ask.id),
                          intent: .detail, title: ask.title, isPresented: $recording)
        }
    }
}

/// A unified diff, with added and removed lines coloured. It is plain text: nothing in it is run or opened.
struct DiffText: View {
    let diff: String
    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(diff.split(separator: "\n", omittingEmptySubsequences: false).enumerated()), id: \.offset) { _, line in
                Text(String(line))
                    .font(.system(.caption, design: .monospaced))
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .padding(.horizontal, 4)
                    .background(background(for: line))
            }
        }
    }

    private func background(for line: Substring) -> Color {
        if line.hasPrefix("+++") || line.hasPrefix("---") { return .clear }
        if line.hasPrefix("+") { return .green.opacity(0.25) }
        if line.hasPrefix("-") { return .red.opacity(0.25) }
        if line.hasPrefix("@@") { return .blue.opacity(0.15) }
        return .clear
    }
}
