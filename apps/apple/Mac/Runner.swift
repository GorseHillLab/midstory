import Foundation
import MidstoryKit

/// Runs the bundled kernel (or a login shell) as an argument list through `Process`: never `sh -c`, never a string to parse.
struct ProcessResult {
    var status: Int32
    var stdout: String
    var stderr: String
    var timedOut: Bool

    /// Both streams, for a message to show the person.
    var text: String { [stdout, stderr].map { $0.trimmingCharacters(in: .whitespacesAndNewlines) }.filter { !$0.isEmpty }.joined(separator: "\n") }
}

enum Runner {
    /// Blocks until the program ends or `timeout` seconds pass (then it is terminated). Standard input is empty.
    static func runBlocking(executable: String, arguments: [String], environment: [String: String]?, timeout: TimeInterval) -> ProcessResult {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: executable)
        p.arguments = arguments
        if let environment = environment { p.environment = environment }
        p.standardInput = FileHandle.nullDevice
        let out = Pipe(), err = Pipe()
        p.standardOutput = out
        p.standardError = err
        do { try p.run() } catch {
            return ProcessResult(status: -1, stdout: "", stderr: "Could not start \(executable): \(error.localizedDescription)", timedOut: false)
        }
        let timedOut = Flag()
        let killer = DispatchWorkItem { if p.isRunning { timedOut.set(); p.terminate() } }
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout, execute: killer)
        var errData = Data()
        let group = DispatchGroup()
        group.enter()
        DispatchQueue.global().async {
            errData = err.fileHandleForReading.readDataToEndOfFile()
            group.leave()
        }
        let outData = out.fileHandleForReading.readDataToEndOfFile()
        group.wait()
        p.waitUntilExit()
        killer.cancel()
        return ProcessResult(status: p.terminationStatus, stdout: String(decoding: outData, as: UTF8.self),
                             stderr: String(decoding: errData, as: UTF8.self), timedOut: timedOut.value)
    }

    static func run(_ c: RuntimeCommand, timeout: TimeInterval = 60) async -> ProcessResult {
        await Task.detached { runBlocking(executable: c.executable, arguments: c.arguments, environment: c.environment, timeout: timeout) }.value
    }
}

final class Flag: @unchecked Sendable {
    private let lock = NSLock()
    private var v = false
    func set() { lock.lock(); v = true; lock.unlock() }
    var value: Bool { lock.lock(); defer { lock.unlock() }; return v }
}

/// The login-shell runner for `LoginPath` (`$SHELL -l -c <script>`, 5 seconds).
struct LoginShellRunner: ShellRunning {
    func run(shell: String, arguments: [String], timeout: TimeInterval) async throws -> ShellOutput {
        let r = await Task.detached { Runner.runBlocking(executable: shell, arguments: arguments, environment: nil, timeout: timeout) }.value
        return ShellOutput(stdout: r.stdout, timedOut: r.timedOut)
    }
}

/// `midstory setup --app`: a child that prints one JSON line and then keeps serving until the app stops it (it is the app's child
/// only until handover; the services take over after that).
final class SetupChild: @unchecked Sendable {
    private let process = Process()
    private let out = Pipe()
    private let lock = NSLock()
    private var buffer = Data()
    private var finished = false
    private var continuation: CheckedContinuation<SetupLink?, Never>?

    var isRunning: Bool { process.isRunning }

    /// Starts the child and waits for its first line (or for it to end, or 20 seconds).
    func start(_ c: RuntimeCommand) async -> SetupLink? {
        process.executableURL = URL(fileURLWithPath: c.executable)
        process.arguments = c.arguments
        process.environment = c.environment
        process.standardInput = FileHandle.nullDevice
        process.standardOutput = out
        process.standardError = FileHandle.nullDevice
        return await withCheckedContinuation { (cont: CheckedContinuation<SetupLink?, Never>) in
            lock.lock(); continuation = cont; lock.unlock()
            out.fileHandleForReading.readabilityHandler = { [weak self] handle in
                let data = handle.availableData
                guard let self = self else { return }
                if data.isEmpty { handle.readabilityHandler = nil; self.finish(nil); return }
                self.lock.lock(); self.buffer.append(data); let text = String(decoding: self.buffer, as: UTF8.self); self.lock.unlock()
                if text.contains("\n"), let link = try? CLIOutput.setupLink(text) { self.finish(link) }
            }
            do { try process.run() } catch { finish(nil); return }
            DispatchQueue.global().asyncAfter(deadline: .now() + 20) { [weak self] in self?.finish(nil) }
        }
    }

    private func finish(_ link: SetupLink?) {
        lock.lock()
        guard !finished, let cont = continuation else { lock.unlock(); return }
        finished = true
        continuation = nil
        lock.unlock()
        cont.resume(returning: link)
    }

    func stop() {
        out.fileHandleForReading.readabilityHandler = nil
        if process.isRunning { process.terminate() }
    }
}
