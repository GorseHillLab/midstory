import XCTest
@testable import MidstoryKit

final class ModelsTests: XCTestCase {
    func d(_ s: String) -> Data { Data(s.utf8) }

    func fixtures() throws -> URL {
        var url = URL(fileURLWithPath: #filePath)
        for _ in 0..<8 {
            url.deleteLastPathComponent()
            let candidate = url.appendingPathComponent("tests/fixtures/api", isDirectory: true)
            if FileManager.default.fileExists(atPath: candidate.path) { return candidate }
        }
        throw XCTSkip("tests/fixtures/api/ isn't reachable from this checkout")
    }

    func testPairedHelloSummary() throws {
        let p = try APICodec.decode(PairedResponse.self, from: d("{\"schema\":\"midstory.api.paired/1\",\"token\":\"t\",\"device_id\":\"d1\",\"kernel\":\"0.1\",\"api\":1}"))
        XCTAssertEqual(p.deviceId, "d1")
        XCTAssertEqual(p.api, 1)
        XCTAssertThrowsError(try APICodec.decode(PairedResponse.self, from: d("{\"schema\":\"midstory.api.paired/1\",\"token\":\"t\"}")), "a pairing answer without a device id is refused")
        let hello = try APICodec.decode(HelloResponse.self, from: d("{\"schema\":\"midstory.api.hello/1\",\"kernel\":\"0.1\",\"api\":1,\"device_id\":\"d\",\"name\":\"n\",\"local\":false}"))
        XCTAssertEqual(hello.isLocal, false)
        let s = try APICodec.decode(SummaryResponse.self, from: d("{\"schema\":\"midstory.api.summary/1\",\"waiting\":2,\"blocking\":1,\"status\":\"x\",\"all_well\":false,\"newest_change\":null}"))
        XCTAssertEqual(s.waiting, 2)
        XCTAssertFalse(s.allWell)
        XCTAssertNil(s.newestChange)
    }

    func testAsksChangesAndActions() throws {
        let text = """
        {"schema":"midstory.api.asks/1","asks":[
          {"id":"a1","nonce":"n1","kind":"question","title":"Move the file?","body":"b","options":[{"id":"yes","label":"Do it","recommended":true}],
           "blocks":false,"created":"2026-12-02T12:00:00+00:00","expires":"2026-12-09T12:00:00+00:00",
           "plan":{"ok":true,"diffs":[{"path":"Daily/a.md","diff":"+beta\\n"}]},
           "draft":{"note_id":"v1","text":"Yes, Friday."}}
        ]}
        """
        let r = try APICodec.decode(AsksResponse.self, from: d(text))
        XCTAssertEqual(r.asks[0].options.map(\.id), ["yes"])
        XCTAssertEqual(r.asks[0].plan?.diffs.first?.path, "Daily/a.md")
        XCTAssertEqual(r.asks[0].draft, AskDraft(noteId: "v1", text: "Yes, Friday."))
        let c = try APICodec.decode(ChangesResponse.self, from: d("{\"schema\":\"midstory.api.changes/1\",\"changes\":[{\"run_id\":\"r1\",\"kind\":\"apply\",\"summary\":\"s\",\"module\":\"m\",\"at\":\"t\",\"files\":1,\"person\":false,\"can_undo\":true}]}"))
        XCTAssertEqual(c.changes[0].runId, "r1")
        XCTAssertTrue(c.changes[0].canUndo)
        XCTAssertEqual(try APICodec.decode(UndoneResponse.self, from: d("{\"schema\":\"midstory.api.undone/1\",\"run_id\":\"r1\"}")).runId, "r1")
    }

    func askJSON(options: [String], plan: String, applies: String) -> Data {
        let opts = options.map { "{\"id\":\"\($0)\",\"label\":\"\($0)\",\"recommended\":false}" }.joined(separator: ",")
        return d("""
        {"schema":"midstory.api.asks/1","asks":[{"id":"a1","nonce":"n1","kind":"question","title":"t","body":"b","options":[\(opts)],\(applies)
        "blocks":false,"created":"c","expires":"e","plan":\(plan)}]}
        """)
    }

    func testOnlyTheOptionsTheMacWouldApplyAreBlockedWhenTheChangeCantBeShown() throws {
        let bad = "{\"ok\":false,\"diffs\":[]}", good = "{\"ok\":true,\"diffs\":[]}"
        // "go" and "also" apply; "yes" is only a name. The block follows the Mac's list, not the option's name.
        let one = try APICodec.decode(AsksResponse.self, from: askJSON(options: ["yes", "go", "also", "no"], plan: bad, applies: "\"applies\":[\"go\",\"also\"],")).asks[0]
        XCTAssertEqual(one.blockedOptionIds, ["go", "also"])
        // The plan can be shown: nothing is blocked.
        let fine = try APICodec.decode(AsksResponse.self, from: askJSON(options: ["go", "no"], plan: good, applies: "\"applies\":[\"go\"],")).asks[0]
        XCTAssertEqual(fine.blockedOptionIds, [])
        // A Mac that doesn't say which options apply: every option is blocked, not guessed at.
        let silent = try APICodec.decode(AsksResponse.self, from: askJSON(options: ["go", "no"], plan: bad, applies: "")).asks[0]
        XCTAssertEqual(silent.blockedOptionIds, ["go", "no"])
        // No plan at all (an ordinary question): nothing is blocked.
        let plain = try APICodec.decode(AsksResponse.self, from: askJSON(options: ["yes", "no"], plan: "null", applies: "\"applies\":[],")).asks[0]
        XCTAssertEqual(plain.blockedOptionIds, [])
    }

    func testTargets() throws {
        let t = try APICodec.decode(TargetsResponse.self, from: d("{\"schema\":\"midstory.api.targets/1\",\"asks\":[],\"lines\":[{\"item\":\"Notes/a.md@00ff00ff\",\"path\":\"Notes/a.md\",\"text\":\"Call Pat\",\"can_reword\":false}]}"))
        XCTAssertEqual(t.lines.first?.text, "Call Pat")
        XCTAssertEqual(t.lines.first?.canReword, false)
        let n = try APICodec.decode(NoteResponse.self, from: d("{\"schema\":\"midstory.api.note/1\",\"intent\":\"reword\",\"run_id\":null,\"kept\":true}"))
        XCTAssertTrue(n.kept)
        XCTAssertNil(n.runId)
    }

    func testSchemaIsChecked() {
        XCTAssertThrowsError(try APICodec.decode(SummaryResponse.self, from: d("{}")))
        XCTAssertThrowsError(try APICodec.decode(SummaryResponse.self, from: d("{\"schema\":\"midstory.api.hello/1\"}")))
        XCTAssertThrowsError(try APICodec.decode(SummaryResponse.self, from: d("{\"schema\":\"midstory.api.summary/9\"}")))
        XCTAssertThrowsError(try APICodec.decodeAny(d("{\"schema\":\"midstory.api.unknown/1\"}")))
    }

    func testVoiceNoteStatus() throws {
        let id = VoiceNoteID.make()
        let v = try APICodec.decode(VoiceNoteStatus.self, from: d("{\"schema\":\"midstory.voice-note/1\",\"id\":\"\(id)\",\"state\":\"transcribed\",\"transcript\":\"Call Pat\"}"))
        XCTAssertEqual(v.transcript, "Call Pat")
    }

    /// Which model reads each golden file in tests/fixtures/api/. A file with no entry here fails the test below, so a new
    /// golden file can't be skipped without someone choosing its model.
    static let goldenModels: [String: (Data) throws -> Void] = [
        "pair.json": { _ = try APICodec.decode(PairedResponse.self, from: $0) },
        "page-code.json": { _ = try APICodec.decode(PageCodeResponse.self, from: $0) },
        "proof.json": { _ = try APICodec.decode(ProofResponse.self, from: $0) },
        "hello.json": { _ = try APICodec.decode(HelloResponse.self, from: $0) },
        "summary.json": { _ = try APICodec.decode(SummaryResponse.self, from: $0) },
        "asks.json": { _ = try APICodec.decode(AsksResponse.self, from: $0) },
        "answer.json": { _ = try APICodec.decode(AnsweredResponse.self, from: $0) },
        "dismiss.json": { _ = try APICodec.decode(DismissedResponse.self, from: $0) },
        "changes.json": { _ = try APICodec.decode(ChangesResponse.self, from: $0) },
        "undo.json": { _ = try APICodec.decode(UndoneResponse.self, from: $0) },
        "note.json": { _ = try APICodec.decode(NoteResponse.self, from: $0) },
        "targets.json": { _ = try APICodec.decode(TargetsResponse.self, from: $0) },
        "voice-note-received.json": { XCTAssertNotNil(try APICodec.decode(VoiceNoteStatus.self, from: $0).receipt, "the upload's reply carries a receipt") },
        "voice-note-added.json": { _ = try APICodec.decode(VoiceNoteStatus.self, from: $0) },
        "voice-note-held.json": { _ = try APICodec.decode(VoiceNoteStatus.self, from: $0) },
        "voice-note-draft-reply.json": { _ = try APICodec.decode(VoiceNoteStatus.self, from: $0) },
        "voice-result.json": { _ = try APICodec.decode(ActionResponse.self, from: $0) },
        "voice-discarded.json": { _ = try APICodec.decode(ActionResponse.self, from: $0) },
        // An error body has no schema: it must read as the server's own sentence.
        "error.json": { data in
            let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any]
            guard let sentence = obj?["error"] as? String else { throw APIError.decoding("no error sentence") }
            guard case .server(status: 401, message: sentence) = APIClient.serverError(HTTPResponse(status: 401, body: data)) else {
                throw APIError.decoding("the client did not keep the sentence")
            }
        },
    ]

    func testEveryGoldenFileDecodesIntoItsModel() throws {
        let dir = try fixtures()
        let names = try FileManager.default.contentsOfDirectory(atPath: dir.path).filter { $0.hasSuffix(".json") }.sorted()
        XCTAssertFalse(names.isEmpty)
        for name in names {
            guard let decode = Self.goldenModels[name] else {
                XCTFail("\(name) has no model in goldenModels; add it (and a Swift model if it is a new route)")
                continue
            }
            let data = try Data(contentsOf: dir.appendingPathComponent(name))
            XCTAssertNoThrow(try decode(data), name)
            if APICodec.schemaField(of: data) != nil {
                XCTAssertNoThrow(try APICodec.decodeAny(data), "\(name) through decodeAny")
            }
        }
        for name in Self.goldenModels.keys {
            XCTAssertTrue(names.contains(name), "goldenModels lists \(name), but the file is gone")
        }
    }
}
