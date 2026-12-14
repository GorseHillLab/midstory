import SwiftUI
import MidstoryKit

struct SettingsView: View {
    @ObservedObject var model: AppModel
    @Binding var isPresented: Bool
    @Binding var showPair: Bool
    @State private var confirmUnpair = false

    /// The project's privacy policy. It opens in the system browser through `Link`, never in the app's web view,
    /// which loads only the paired Mac. The one place this address is written in the app.
    static let privacyPolicyURL = URL(string: "https://gorsehilllab.com/midstory/privacy")!

    var body: some View {
        ZStack {
            Organizer.screen.ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack {
                        OrganizerTab(text: "Settings", size: 20)
                        Spacer()
                        Button("Done") { isPresented = false }
                            .buttonStyle(OrganizerButtonStyle(minHeight: 44)).frame(width: 110)
                    }
                    VStack(alignment: .leading, spacing: 18) {
                        pairedDialog
                        notesDialog
                        Text("The badge and a notice for a new question that holds up a job come from this app checking in when the system lets it. For prompt pushes, use ntfy as described in the phone guide; tapping one opens this app.")
                            .font(Organizer.small).foregroundStyle(Organizer.ink2)
                        actions
                        Link("Privacy policy", destination: Self.privacyPolicyURL)
                            .underline()
                            .frame(minHeight: 44, alignment: .leading)
                            .accessibilityHint("Opens in your browser")
                        Text("Midstory \(AppModel.version). Open source (MIT). Your notes stay on your Mac.")
                            .font(Organizer.small)
                    }
                    .font(Organizer.body())
                    .foregroundStyle(Organizer.ink)
                }
                .padding(14)
                .frame(maxWidth: 560)
            }
        }
        .confirmationDialog("Forget this Mac?", isPresented: $confirmUnpair, titleVisibility: .visible) {
            Button("Forget it", role: .destructive) { Task { await model.unpair(); isPresented = false } }
        } message: { Text("The token on this phone is deleted. Notes waiting to go stay in the outbox.") }
    }

    private var pairedDialog: some View {
        OrganizerCard(title: "This phone is paired with") {
            Text(model.isDemo ? "Demo (no Mac)" : (model.base?.host ?? "nothing"))
            if let s = model.summary { Text(s.allWell ? "All is well." : "\(s.waiting) waiting, \(s.blocking) holding up a job.").font(Organizer.bodyBold()) }
            if let why = model.offline { Text(why).font(Organizer.small) }
        }
    }

    private var notesDialog: some View {
        let waiting = model.outbox.filter { $0.state != .delivered && model.box.isForActiveMac($0) }
        return OrganizerCard(title: "Notes waiting to go") {
            if waiting.isEmpty { Text("None.") }
            ForEach(waiting, id: \.id) { item in
                VStack(alignment: .leading) {
                    Text("\(item.bytes / 1024) KB, \(item.attempts) tries")
                    Text(NoteWords.outbox(item)).font(Organizer.small)
                }
            }
            if !model.heldNotes.isEmpty {
                Text("\(model.heldNotes.count) made for another Mac are held. Open Record, on More, to send or delete them.").font(Organizer.small)
            }
            if !waiting.isEmpty {
                HStack { Spacer(); Button("Try again now") { Task { await model.retryNow(includingVoiceOff: true) } }.buttonStyle(OrganizerButtonStyle()); Spacer() }
            }
        }
    }

    @ViewBuilder private var actions: some View {
        VStack(alignment: .leading, spacing: 18) {
            if model.isDemo {
                Button("Reset the demo") { model.resetDemo(); isPresented = false }.buttonStyle(OrganizerButtonStyle())
                Text("Puts the invented questions back, as on a fresh launch.").font(Organizer.small)
                Button("Leave the demo") { model.leaveDemo(); isPresented = false }.buttonStyle(OrganizerButtonStyle(filled: true))
            } else {
                Button("Pair again…") { isPresented = false; showPair = true }.buttonStyle(OrganizerButtonStyle())
                Button("Forget this Mac on this phone") { confirmUnpair = true }.buttonStyle(OrganizerButtonStyle(filled: true))
                Text("To unpair this phone for good, also run `midstory lookout forget` on your Mac.").font(Organizer.small)
            }
        }
    }
}
