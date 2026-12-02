import SwiftUI
import MidstoryKit

struct SettingsView: View {
    @ObservedObject var model: AppModel
    @Binding var isPresented: Bool
    @Binding var showPair: Bool
    @State private var confirmUnpair = false

    var body: some View {
        NavigationStack {
            Form {
                Section("This phone is paired with") {
                    Text(model.isDemo ? "Demo (no Mac)" : (model.base?.host ?? "nothing"))
                    if let s = model.summary { Text(s.allWell ? "All is well." : "\(s.waiting) waiting, \(s.blocking) holding up a job.").foregroundStyle(.secondary) }
                    if let why = model.offline { Text(why).font(.callout) }
                }
                Section("Notes waiting to go") {
                    let waiting = model.outbox.filter { $0.state != .delivered && model.box.isForActiveMac($0) }
                    if waiting.isEmpty { Text("None.").foregroundStyle(.secondary) }
                    ForEach(waiting, id: \.id) { item in
                        VStack(alignment: .leading) {
                            Text("\(item.bytes / 1024) KB, \(item.attempts) tries")
                            Text(NoteWords.outbox(item)).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    if !model.heldNotes.isEmpty {
                        Text("\(model.heldNotes.count) made for another Mac are held. Open the Note tab to send or delete them.")
                            .font(.callout)
                    }
                    Button("Try again now") { Task { await model.retryNow() } }
                }
                Section("Notifications") {
                    Text("The badge and a notice for a new question that holds up a job come from this app checking in when the system lets it. For prompt pushes, use ntfy as described in the phone guide; tapping one opens this app.")
                        .font(.callout).foregroundStyle(.secondary)
                }
                Section {
                    if model.isDemo {
                        Button("Leave the demo") { model.leaveDemo(); isPresented = false }
                    } else {
                        Button("Pair again…") { isPresented = false; showPair = true }
                        Button("Forget this Mac on this phone", role: .destructive) { confirmUnpair = true }
                    }
                } footer: {
                    Text("To unpair this phone for good, also run `midstory lookout forget` on your Mac.")
                }
                Section("About") { Text("Midstory \(AppModel.version). Open source (MIT). Your notes stay on your Mac.") }
            }
            .navigationTitle("Settings")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .confirmationAction) { Button("Done") { isPresented = false } } }
            .confirmationDialog("Forget this Mac?", isPresented: $confirmUnpair, titleVisibility: .visible) {
                Button("Forget it", role: .destructive) { Task { await model.unpair(); isPresented = false } }
            } message: { Text("The token on this phone is deleted. Notes waiting to go stay in the outbox.") }
        }
    }
}
