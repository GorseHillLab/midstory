import SwiftUI
import AVFoundation
import MidstoryKit

/// Pairing: scan the QR code the Mac shows, or paste its link. Either way the phone shows the host and asks before it does
/// anything, and only `.ts.net` hosts are accepted. That is not proof of "your tailnet" (anyone can publish a `.ts.net` name), so
/// the confirm says to pair only with a code your own Mac is showing now, and a different tailnet is asked about a second time.
struct PairView: View {
    @ObservedObject var model: AppModel
    @Binding var isPresented: Bool
    @State private var text = ""
    @State private var prompt: PairingPrompt?
    @State private var second: PairingPrompt?
    @State private var wantsSecond: PairingPrompt?
    @State private var problem: String?
    @State private var scanning = false

    var body: some View {
        ZStack {
            Organizer.screen.ignoresSafeArea()
            ScrollView {
                VStack(alignment: .leading, spacing: 14) {
                    HStack {
                        OrganizerTab(text: "Pair", size: 20)
                        Spacer()
                        Button("Cancel") { isPresented = false }.buttonStyle(OrganizerButtonStyle(minHeight: 44)).frame(width: 110)
                    }
                    VStack(alignment: .leading, spacing: 18) {
                        Text("On your Mac, open Midstory and choose “Pair a phone…”. Then scan the code, or send yourself the link and paste it here.")
                            .foregroundStyle(Organizer.ink2)
                        OrganizerCard(title: "Scan") {
                            Button { scanning = true } label: { Label("Scan the QR code", systemImage: "qrcode.viewfinder") }
                                .buttonStyle(OrganizerButtonStyle(filled: true))
                        }
                        OrganizerCard(title: "Or paste the link") {
                            TextField("https://…/pair/…", text: $text, axis: .vertical)
                                .textInputAutocapitalization(.never).autocorrectionDisabled().lineLimit(1...4)
                                .foregroundStyle(Organizer.ink).tint(Organizer.ink)
                                .padding(8).background(Organizer.screen, in: RoundedRectangle(cornerRadius: 8))
                                .overlay(RoundedRectangle(cornerRadius: 8).strokeBorder(Organizer.ink, lineWidth: 1))
                            HStack(spacing: 14) {
                                Button("Paste") { text = UIPasteboard.general.string ?? text }.buttonStyle(OrganizerButtonStyle())
                                Button("Continue") { check(text) }.buttonStyle(OrganizerButtonStyle(filled: true))
                                    .disabled(text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                            }
                        }
                        if let problem = problem { OrganizerNotice(text: problem) }
                    }
                    .font(Organizer.body())
                    .foregroundStyle(Organizer.ink)
                }
                .padding(14)
                .frame(maxWidth: 560)
            }
        }
        .sheet(isPresented: $scanning) { ScanSheet(isPresented: $scanning) { check($0) } }
        .alert("Pair this phone?", isPresented: Binding(get: { prompt != nil }, set: { if !$0 { prompt = nil } }), presenting: prompt) { p in
            Button("Pair with \(p.host)") {
                // A different tailnet than the current or last pairing is asked about a second time; Cancel is the safe default there.
                // The second alert waits for this one to close (see `onChange` below), so it can't be dropped.
                if p.secondQuestion(current: reference, lastHost: Prefs.lastPairedHost) != nil {
                    wantsSecond = p
                } else {
                    pairNow(p)
                }
            }
            Button("Cancel", role: .cancel) {}
        } message: { p in
            Text(p.message(replacing: reference))
        }
        .onChange(of: prompt) { _, now in
            // The first alert has closed (it set `prompt` to nil): only now is the second one shown.
            guard now == nil, let p = wantsSecond else { return }
            wantsSecond = nil
            Task { @MainActor in
                try? await Task.sleep(nanoseconds: 350_000_000) // let the first alert finish leaving the screen
                second = p
            }
        }
        .alert("A different tailnet", isPresented: Binding(get: { second != nil }, set: { if !$0 { second = nil } }), presenting: second) { p in
            Button("Cancel", role: .cancel) {}
            Button("Pair anyway", role: .destructive) { pairNow(p) }
        } message: { p in
            Text(p.secondQuestion(current: reference, lastHost: Prefs.lastPairedHost) ?? "")
        }
    }

    /// The Mac to compare with: the paired one, else the address kept in the preferences (the token may not be readable, and the
    /// last host was never written by earlier builds).
    private var reference: URL? { model.pairedBase ?? Prefs.baseURL }

    private func pairNow(_ p: PairingPrompt) {
        Task { await model.confirm(p); if model.mode != .unpaired { isPresented = false } }
    }

    private func check(_ raw: String) {
        problem = nil
        do { prompt = try model.prompt(for: raw) } catch { problem = error.localizedDescription }
    }
}

struct ScanSheet: View {
    @Binding var isPresented: Bool
    let onCode: (String) -> Void
    @State private var allowed: Bool? = nil

    var body: some View {
        NavigationStack {
            Group {
                if AVCaptureDevice.default(for: .video) == nil {
                    Text("This device has no camera. Paste the link instead.").multilineTextAlignment(.center).padding()
                } else if allowed == false {
                    Text("Camera access is off. Turn it on in Settings, or paste the link instead.").multilineTextAlignment(.center).padding()
                } else {
                    Scanner { code in
                        guard code.hasPrefix("midstory-pair:") || code.hasPrefix("https://") else { return }
                        isPresented = false
                        onCode(code)
                    }
                }
            }
            .navigationTitle("Scan")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Cancel") { isPresented = false } } }
            .task {
                switch AVCaptureDevice.authorizationStatus(for: .video) {
                case .authorized: allowed = true
                case .notDetermined: allowed = await AVCaptureDevice.requestAccess(for: .video)
                default: allowed = false
                }
            }
        }
    }
}

/// A camera view that reads QR codes. It can only be checked on a real phone: the Simulator has no camera.
struct Scanner: UIViewControllerRepresentable {
    let onCode: (String) -> Void

    func makeUIViewController(context: Context) -> ScannerController {
        let c = ScannerController()
        c.onCode = onCode
        return c
    }

    func updateUIViewController(_ controller: ScannerController, context: Context) {}
}

final class ScannerController: UIViewController, AVCaptureMetadataOutputObjectsDelegate {
    var onCode: ((String) -> Void)?
    private let session = AVCaptureSession()
    private var preview: AVCaptureVideoPreviewLayer?
    private var done = false

    override func viewDidLoad() {
        super.viewDidLoad()
        guard let device = AVCaptureDevice.default(for: .video), let input = try? AVCaptureDeviceInput(device: device),
              session.canAddInput(input) else { return }
        session.addInput(input)
        let output = AVCaptureMetadataOutput()
        guard session.canAddOutput(output) else { return }
        session.addOutput(output)
        output.setMetadataObjectsDelegate(self, queue: .main)
        output.metadataObjectTypes = [.qr]
        let layer = AVCaptureVideoPreviewLayer(session: session)
        layer.videoGravity = .resizeAspectFill
        view.layer.addSublayer(layer)
        preview = layer
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        preview?.frame = view.bounds
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        DispatchQueue.global(qos: .userInitiated).async { [session] in session.startRunning() }
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        session.stopRunning()
    }

    func metadataOutput(_ output: AVCaptureMetadataOutput, didOutput objects: [AVMetadataObject], from connection: AVCaptureConnection) {
        // Another kind of QR code (a shop's, a menu's) is ignored and scanning goes on; only a pairing code ends it.
        guard !done, let code = objects.lazy.compactMap({ ($0 as? AVMetadataMachineReadableCodeObject)?.stringValue })
            .first(where: { $0.hasPrefix("midstory-pair:") || $0.hasPrefix("https://") }) else { return }
        done = true
        onCode?(code)
    }
}
