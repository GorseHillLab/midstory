import XCTest
@testable import MidstoryKit

final class VoiceNoteTests: XCTestCase {
    let sha = String(repeating: "ab", count: 32)
    let zone = TimeZone(identifier: "UTC")!

    func meta(id: String = VoiceNoteID.make(), target: VoiceNoteTarget = .line(item: "Notes/Pat.md@1a2b3c4d"),
              intent: VoiceNoteIntent = .detail, body: VoiceNoteBody? = nil) throws -> VoiceNoteMetadata {
        try VoiceNoteMetadata(id: id, made: Date(timeIntervalSince1970: 1_800_000_000), target: target, intent: intent,
                              body: body ?? VoiceNoteBody(type: "audio/mp4", bytes: 5000, sha256: sha, seconds: 12.5))
    }

    func testIDsAreTwentySixLowercaseBase32() {
        for _ in 0..<200 {
            let id = VoiceNoteID.make()
            XCTAssertEqual(id.count, 26)
            XCTAssertTrue(VoiceNoteID.isValid(id), id)
            XCTAssertTrue(id.allSatisfy { "abcdefghijklmnopqrstuvwxyz234567".contains($0) })
        }
        XCTAssertNotEqual(VoiceNoteID.make(), VoiceNoteID.make())
    }

    func testEncodingMatchesRFC4648() {
        XCTAssertEqual(VoiceNoteID.encode([UInt8](repeating: 0, count: 16)), String(repeating: "a", count: 26))
        XCTAssertEqual(VoiceNoteID.encode([UInt8](repeating: 255, count: 16)), String(repeating: "7", count: 25) + "4")
    }

    func testBadIDsRefused() {
        let good = VoiceNoteID.make()
        for bad in ["", "short", good + "a", String(good.dropLast()), good.uppercased(), String(repeating: "1", count: 26),
                    String(repeating: "a", count: 25) + "b", "../" + String(repeating: "a", count: 23), String(repeating: "a", count: 25) + "/"] {
            XCTAssertFalse(VoiceNoteID.isValid(bad), bad)
            XCTAssertThrowsError(try meta(id: bad), bad) { XCTAssertEqual($0 as? VoiceNoteError, .badID) }
        }
    }

    func testRoundTripAllTargets() throws {
        for target in [VoiceNoteTarget.line(item: "Notes/Pat.md@1a2b3c4d"), .card(id: "ask-example-1"), .question(id: "ask-example-2")] {
            let m = try meta(target: target)
            let back = try VoiceNoteMetadata.decode(m.encoded(timeZone: zone))
            XCTAssertEqual(back, m)
            let viaHeader = try VoiceNoteMetadata.decode(headerValue: m.headerValue(timeZone: zone))
            XCTAssertEqual(viaHeader, m)
        }
    }

    func testWireShape() throws {
        let m = try meta(target: .line(item: "Notes/Pat.md@1a2b3c4d"), intent: .reword)
        let obj = try JSONSerialization.jsonObject(with: m.encoded(timeZone: zone)) as! [String: Any]
        XCTAssertEqual(obj["schema"] as? String, "midstory.voice-note/1")
        XCTAssertEqual(obj["intent"] as? String, "reword")
        XCTAssertEqual((obj["target"] as? [String: String])?["item"], "Notes/Pat.md@1a2b3c4d")
        XCTAssertEqual((obj["target"] as? [String: String])?["kind"], "line")
        XCTAssertNotNil(obj["made"] as? String)
        XCTAssertNil(obj["device"], "a device never sends server fields")
    }

    func testHeaderValueIsBase64URL() throws {
        let h = try meta().headerValue(timeZone: zone)
        XCTAssertFalse(h.contains("=") || h.contains("+") || h.contains("/"))
        XCTAssertThrowsError(try VoiceNoteMetadata.decode(headerValue: "not base64!"))
        XCTAssertThrowsError(try VoiceNoteMetadata.decode(headerValue: ""))
    }

    func testRefusesBadMetadata() throws {
        XCTAssertThrowsError(try meta(body: VoiceNoteBody(type: "video/mp4", bytes: 5, sha256: sha)))
        XCTAssertThrowsError(try meta(body: VoiceNoteBody(type: "audio/mp4", bytes: 0, sha256: sha)))
        XCTAssertThrowsError(try meta(body: VoiceNoteBody(type: "audio/mp4", bytes: VoiceNoteBody.maxBytes + 1, sha256: sha)))
        XCTAssertThrowsError(try meta(body: VoiceNoteBody(type: "audio/mp4", bytes: 5, sha256: "XYZ")))
        XCTAssertThrowsError(try meta(body: VoiceNoteBody(type: "audio/mp4", bytes: 5, sha256: sha.uppercased())))
        XCTAssertThrowsError(try meta(body: VoiceNoteBody(type: "audio/mp4", bytes: 5, sha256: sha, seconds: 121)))
        XCTAssertThrowsError(try meta(target: .card(id: "x"), intent: .reword))
        XCTAssertThrowsError(try meta(target: .line(item: "")))
        XCTAssertNoThrow(try meta(body: VoiceNoteBody(type: "text/plain", bytes: 40, sha256: sha)))
    }

    func testDecodeRefusesBadWire() throws {
        let good = String(data: try meta().encoded(timeZone: zone), encoding: .utf8)!
        XCTAssertThrowsError(try VoiceNoteMetadata.decode(Data(good.replacingOccurrences(of: "voice-note/1", with: "voice-note/2").utf8)))
        XCTAssertThrowsError(try VoiceNoteMetadata.decode(Data("{}".utf8)))
        XCTAssertThrowsError(try VoiceNoteMetadata.decode(Data("[".utf8)))
        XCTAssertThrowsError(try VoiceNoteMetadata.decode(Data(good.replacingOccurrences(of: "\"detail\"", with: "\"delete\"").utf8)))
        XCTAssertThrowsError(try VoiceNoteMetadata.decode(Data(repeating: 0x20, count: 5000))) { XCTAssertEqual($0 as? VoiceNoteError, .tooLarge) }
    }

    func testOversizedMetadataRefused() throws {
        let long = String(repeating: "x", count: 4000)
        let m = try meta(target: .question(id: String(long.prefix(300))), body: VoiceNoteBody(type: "text/plain", bytes: 5, sha256: sha))
        XCTAssertNoThrow(try m.encoded())
        XCTAssertThrowsError(try meta(target: .question(id: long)))
    }
}
