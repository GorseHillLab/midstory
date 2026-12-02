import XCTest
@testable import MidstoryKit

final class ModelsTests: XCTestCase {
    func d(_ s: String) -> Data { Data(s.utf8) }

    func testPairedAndOptionalFields() throws {
        let p = try APICodec.decode(PairedResponse.self, from: d("{\"schema\":\"midstory.api.paired/1\",\"token\":\"t\",\"device_id\":\"d1\"}"))
        XCTAssertEqual(p.deviceId, "d1")
        XCTAssertNil(p.kernel)
    }

    func testSummaryAndHelloAllOptional() throws {
        let s = try APICodec.decode(SummaryResponse.self, from: d("{\"schema\":\"midstory.api.summary/1\"}"))
        XCTAssertNil(s.waiting)
        let exampleHello = try APICodec.decode(HelloResponse.self, from: d("{\"schema\":\"midstory.api.hello/1\",\"device_id\":\"d\",\"local\":false}"))
        XCTAssertEqual(exampleHello.local, false)
    }

    func testAsksWithBareAndObjectOptions() throws {
        let text = """
        {"schema":"midstory.api.asks/1","asks":[
          {"id":"a1","nonce":"n1","title":"Move the file?","options":["Yes","No"]},
          {"id":"a2","title":"Pick one","options":[{"id":"x","label":"Option X"}],"plan":{"ok":true}}
        ]}
        """
        let r = try APICodec.decode(AsksResponse.self, from: d(text))
        XCTAssertEqual(r.asks.count, 2)
        XCTAssertEqual(r.asks[0].options?.map(\.label), ["Yes", "No"])
        XCTAssertEqual(r.asks[1].options?.first?.id, "x")
        XCTAssertNil(r.asks[1].nonce)
    }

    func testChangesAndTargets() throws {
        let c = try APICodec.decode(ChangesResponse.self, from: d("{\"schema\":\"midstory.api.changes/1\",\"changes\":[{\"run_id\":\"r1\",\"undoable\":true}]}"))
        XCTAssertEqual(c.changes[0].runId, "r1")
        let t = try APICodec.decode(TargetsResponse.self, from: d("{\"schema\":\"midstory.api.targets/1\",\"lines\":[{\"item\":\"Notes/a.md@00ff00ff\",\"text\":\"Call Pat\"}]}"))
        XCTAssertEqual(t.lines?.first?.text, "Call Pat")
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

    /// Decodes every golden file under tests/fixtures/api/ once another brief has written them. Skipped until then.
    func testGoldenFilesDecode() throws {
        var url = URL(fileURLWithPath: #filePath)
        var folder: URL?
        for _ in 0..<8 {
            url.deleteLastPathComponent()
            let candidate = url.appendingPathComponent("tests/fixtures/api", isDirectory: true)
            if FileManager.default.fileExists(atPath: candidate.path) { folder = candidate; break }
        }
        guard let dir = folder else { throw XCTSkip("tests/fixtures/api/ doesn't exist yet") }
        let files = try FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)
            .filter { $0.pathExtension == "json" }.sorted { $0.path < $1.path }
        if files.isEmpty { throw XCTSkip("tests/fixtures/api/ has no .json files yet") }
        for file in files {
            let data = try Data(contentsOf: file)
            // Error bodies are `{"error": ...}` with no schema; they must decode as the server's sentence.
            if APICodec.schemaField(of: data) == nil {
                let obj = try JSONSerialization.jsonObject(with: data) as? [String: Any]
                if let sentence = obj?["error"] as? String {
                    XCTAssertEqual(APIClient.serverError(HTTPResponse(status: 400, body: data)), .server(status: 400, message: sentence), file.lastPathComponent)
                    continue
                }
            }
            XCTAssertNoThrow(try APICodec.decodeAny(data), file.lastPathComponent)
        }
    }
}
