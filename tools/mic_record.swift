// mic_record: record the Mac's sound input to a WAV file (48 kHz, mono, 24-bit) until "q" or the end of input arrives on
// stdin. It prints "recording" once the microphone has started. Used by tools/record_narration.py, which builds it with
// swiftc the first time. It uses macOS's own recorder (AVFoundation) because ffmpeg's Mac capture keeps one chunk of sound
// at a time and loses chunks whenever it falls behind, which sounds like pops.
import AVFoundation
import Foundation

func fail(_ message: String, _ code: Int32) -> Never {
    FileHandle.standardError.write("mic_record: \(message)\n".data(using: .utf8)!)
    exit(code)
}

let args = CommandLine.arguments
guard args.count == 2 else { fail("usage: mic_record OUT.wav", 2) }
let settings: [String: Any] = [
    AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: 48000.0, AVNumberOfChannelsKey: 1,
    AVLinearPCMBitDepthKey: 24, AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false,
]
let recorder: AVAudioRecorder
do {
    recorder = try AVAudioRecorder(url: URL(fileURLWithPath: args[1]), settings: settings)
} catch {
    fail(error.localizedDescription, 1)
}
guard recorder.record() else { fail("the microphone did not start", 1) }
print("recording")
fflush(stdout)
while let line = readLine(strippingNewline: true) {
    if line.contains("q") { break }
}
recorder.stop()
