import Foundation
import AVFoundation
import MidstoryKit

/// One recording with `AVAudioRecorder`: AAC in `.m4a`, mono, 16 kHz, about 32 kbit/s, and it stops by itself at 2 minutes.
@MainActor
final class Recorder: NSObject, ObservableObject, AVAudioRecorderDelegate {
    @Published private(set) var elapsed: Double = 0
    @Published private(set) var isRecording = false
    @Published private(set) var failure: String?

    let countdown = RecordingCountdown()
    private var recorder: AVAudioRecorder?
    private var timer: Timer?
    private var onFinish: ((URL, Double) -> Void)?
    private var file: URL?

    /// Asks for the microphone if needed, then starts. `onFinish` gets the file and its length once recording has stopped (by the
    /// person or by the countdown).
    func start(to file: URL, onFinish: @escaping (URL, Double) -> Void) async {
        failure = nil
        guard await AVAudioApplication.requestRecordPermission() else {
            failure = "Midstory needs the microphone. Allow it in the Watch app on your iPhone."
            return
        }
        do {
            let session = AVAudioSession.sharedInstance()
            try session.setCategory(.record, mode: .default)
            try session.setActive(true)
            let settings: [String: Any] = [
                AVFormatIDKey: kAudioFormatMPEG4AAC,
                AVSampleRateKey: WatchRecording.sampleRate,
                AVNumberOfChannelsKey: WatchRecording.channels,
                AVEncoderBitRateKey: WatchRecording.bitRate,
            ]
            let r = try AVAudioRecorder(url: file, settings: settings)
            r.delegate = self
            guard r.record(forDuration: WatchRecording.maxSeconds) else { failure = "The recording could not start."; return }
            recorder = r
            self.file = file
            self.onFinish = onFinish
            elapsed = 0
            isRecording = true
            timer = Timer.scheduledTimer(withTimeInterval: 0.25, repeats: true) { [weak self] _ in
                Task { @MainActor in self?.tick() }
            }
        } catch {
            failure = error.localizedDescription
        }
    }

    private func tick() {
        guard let r = recorder, isRecording else { return }
        elapsed = r.currentTime
        if countdown.isDone(elapsed: elapsed) { stop() }
    }

    func stop() {
        guard isRecording, let r = recorder else { return }
        let seconds = max(elapsed, r.currentTime)
        r.stop()
        finish(seconds: seconds)
    }

    /// The person leaves without keeping it.
    func cancel() {
        guard isRecording else { return }
        recorder?.stop()
        timer?.invalidate()
        isRecording = false
        if let f = file { try? FileManager.default.removeItem(at: f) }
        recorder = nil
        onFinish = nil
    }

    nonisolated func audioRecorderDidFinishRecording(_ r: AVAudioRecorder, successfully flag: Bool) {
        let seconds = r.currentTime
        Task { @MainActor in
            guard self.isRecording else { return } // already finished by `stop()`
            if flag { self.finish(seconds: max(self.elapsed, seconds)) } else { self.failed("The recording stopped.") }
        }
    }

    private func finish(seconds: Double) {
        timer?.invalidate()
        isRecording = false
        elapsed = min(seconds, WatchRecording.maxSeconds)
        try? AVAudioSession.sharedInstance().setActive(false)
        let done = onFinish, file = file
        recorder = nil
        onFinish = nil
        if let done = done, let file = file { done(file, min(seconds, WatchRecording.maxSeconds)) }
    }

    private func failed(_ why: String) {
        timer?.invalidate()
        isRecording = false
        failure = why
        recorder = nil
        onFinish = nil
    }
}
