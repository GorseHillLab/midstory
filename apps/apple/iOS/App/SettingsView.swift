import SwiftUI
import MidstoryKit

struct SettingsView: View {
    @ObservedObject var model: AppModel
    @Binding var isPresented: Bool
    @Binding var showPair: Bool
    @State private var confirmUnpair = false

    var body: some View {
        ZStack {
            Console.steel2.ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack {
                        Plate(text: "Settings", size: 20)
                        Spacer()
                        Button("DONE") { isPresented = false }
                            .buttonStyle(PushbuttonStyle(minHeight: 40)).frame(width: 110)
                    }
                    DOSScreen(bar: "SETTINGS") {
                        pairedDialog
                        notesDialog
                        Text("The badge and a notice for a new question that holds up a job come from this app checking in when the system lets it. For prompt pushes, use ntfy as described in the phone guide; tapping one opens this app.")
                            .font(Console.mono(.footnote)).foregroundStyle(Console.screenDim)
                        actions
                        Text("Midstory \(AppModel.version). Open source (MIT). Your notes stay on your Mac.")
                            .font(Console.mono(.footnote))
                    }
                }
                .padding(14)
                .frame(maxWidth: 560)
                .background(Console.steel, in: RoundedRectangle(cornerRadius: 4))
                .overlay(RoundedRectangle(cornerRadius: 4).stroke(Console.edge, lineWidth: 1))
                .padding(12)
            }
        }
        .confirmationDialog("Forget this Mac?", isPresented: $confirmUnpair, titleVisibility: .visible) {
            Button("Forget it", role: .destructive) { Task { await model.unpair(); isPresented = false } }
        } message: { Text("The token on this phone is deleted. Notes waiting to go stay in the outbox.") }
    }

    private var pairedDialog: some View {
        DOSDialog(title: "This phone is paired with") {
            Text(model.isDemo ? "Demo (no Mac)" : (model.base?.host ?? "nothing"))
            if let s = model.summary { Text(s.allWell ? "All is well." : "\(s.waiting) waiting, \(s.blocking) holding up a job.").foregroundStyle(Console.dialogHi) }
            if let why = model.offline { Text(why).font(Console.mono(.footnote)) }
        }
    }

    private var notesDialog: some View {
        let waiting = model.outbox.filter { $0.state != .delivered && model.box.isForActiveMac($0) }
        return DOSDialog(title: "Notes waiting to go") {
            if waiting.isEmpty { Text("None.") }
            ForEach(waiting, id: \.id) { item in
                VStack(alignment: .leading) {
                    Text("\(item.bytes / 1024) KB, \(item.attempts) tries")
                    Text(NoteWords.outbox(item)).font(Console.mono(.footnote))
                }
            }
            if !model.heldNotes.isEmpty {
                Text("\(model.heldNotes.count) made for another Mac are held. Open RECORD to send or delete them.").font(Console.mono(.footnote))
            }
            HStack { Spacer(); Button("Try again now") { Task { await model.retryNow() } }.buttonStyle(DOSButtonStyle()); Spacer() }
        }
    }

    @ViewBuilder private var actions: some View {
        VStack(alignment: .leading, spacing: 18) {
            if model.isDemo {
                Button("Leave the demo") { model.leaveDemo(); isPresented = false }.buttonStyle(DOSButtonStyle(def: true))
            } else {
                Button("Pair again…") { isPresented = false; showPair = true }.buttonStyle(DOSButtonStyle())
                Button("Forget this Mac on this phone") { confirmUnpair = true }.buttonStyle(DOSButtonStyle(def: true))
                Text("To unpair this phone for good, also run `midstory lookout forget` on your Mac.").font(Console.mono(.footnote))
            }
        }
    }
}
