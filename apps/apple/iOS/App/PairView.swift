import SwiftUI
import AVFoundation
import MidstoryKit

/// Pairing: scan the QR code the Mac shows, or paste its link. Either way the phone shows the host and asks before it does
/// anything, and only `.ts.net` hosts are accepted (an attacker's code would send your voice notes to the attacker).
struct PairView: View {
    @ObservedObject var model: AppModel
    @Binding var isPresented: Bool
    @State private var text = ""
    @State private var prompt: PairingPrompt?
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
                Task { await model.confirm(p); if model.mode != .unpaired { isPresented = false } }
            }
            Button("Cancel", role: .cancel) {}
        } message: { p in
            Text(p.message(replacing: model.pairedBase))
        }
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
        guard !done, let code = (objects.first as? AVMetadataMachineReadableCodeObject)?.stringValue else { return }
        done = true
        onCode?(code)
    }
}
