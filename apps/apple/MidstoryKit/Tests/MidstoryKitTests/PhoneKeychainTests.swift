import XCTest
import Security
@testable import MidstoryKit

/// A keychain made of a dictionary. It records every call so the tests can read the attributes the store asked for.
final class FakeSecItems: KeychainBackend, @unchecked Sendable {
    private let lock = NSLock()
    private var items: [String: [String: Any]] = [:]
    private(set) var adds: [[String: Any]] = []
    private(set) var updates: [(query: [String: Any], changes: [String: Any])] = []
    private(set) var copies: [[String: Any]] = []
    private(set) var deletes: [[String: Any]] = []
    var failWith: OSStatus?

    private func key(_ q: [String: Any]) -> String { "\(q[kSecAttrService as String] ?? "")|\(q[kSecAttrAccount as String] ?? "")" }

    func copy(_ query: [String: Any]) -> (status: OSStatus, data: Data?) {
        lock.lock(); defer { lock.unlock() }
        copies.append(query)
        if let f = failWith { return (f, nil) }
        guard let item = items[key(query)] else { return (errSecItemNotFound, nil) }
        return (errSecSuccess, item[kSecValueData as String] as? Data)
    }

    func add(_ attributes: [String: Any]) -> OSStatus {
        lock.lock(); defer { lock.unlock() }
        adds.append(attributes)
        if let f = failWith { return f }
        items[key(attributes)] = attributes
        return errSecSuccess
    }

    func update(_ query: [String: Any], _ changes: [String: Any]) -> OSStatus {
        lock.lock(); defer { lock.unlock() }
        updates.append((query, changes))
        if let f = failWith { return f }
        guard var item = items[key(query)] else { return errSecItemNotFound }
        for (k, v) in changes { item[k] = v }
        items[key(query)] = item
        return errSecSuccess
    }

    func delete(_ query: [String: Any]) -> OSStatus {
        lock.lock(); defer { lock.unlock() }
        deletes.append(query)
        return items.removeValue(forKey: key(query)) == nil ? errSecItemNotFound : errSecSuccess
    }
}

final class PhoneKeychainTests: XCTestCase {
    let account = "https://mac-example.tail0000.ts.net"

    func testDeleteAllAsksForEveryItemOfTheServiceAndNoOther() throws {
        let fake = FakeSecItems()
        try PhoneKeychainStore(backend: fake).deleteAll()
        let q = try XCTUnwrap(fake.deletes.first)
        XCTAssertEqual(q[kSecAttrService as String] as? String, "midstory.lookout")
        XCTAssertEqual(q[kSecClass as String] as? String, kSecClassGenericPassword as String)
        XCTAssertNil(q[kSecAttrAccount as String], "no account: every Mac's token of an earlier install")
        fake.failWith = nil
    }

    func testOnlyAFirstLaunchWithEmptyPreferencesClearsTheKeychain() {
        let paired = URL(string: "https://mac-example.tail0000.ts.net")
        XCTAssertTrue(FreshInstall.shouldClearKeychain(hasLaunchedBefore: false, pairedBase: nil))
        XCTAssertFalse(FreshInstall.shouldClearKeychain(hasLaunchedBefore: true, pairedBase: nil), "a later launch")
        XCTAssertFalse(FreshInstall.shouldClearKeychain(hasLaunchedBefore: false, pairedBase: paired), "an update of a phone already paired")
        XCTAssertFalse(FreshInstall.shouldClearKeychain(hasLaunchedBefore: true, pairedBase: paired))
    }

    func testNewItemIsAfterFirstUnlockThisDeviceOnlyAndNeverSynchronised() throws {
        let fake = FakeSecItems()
        let store = PhoneKeychainStore(backend: fake)
        try store.saveToken("tok-example-0001", forAccount: account)
        let added = try XCTUnwrap(fake.adds.first)
        XCTAssertEqual(added[kSecClass as String] as? String, kSecClassGenericPassword as String)
        XCTAssertEqual(added[kSecAttrService as String] as? String, "midstory.lookout")
        XCTAssertEqual(added[kSecAttrAccount as String] as? String, account)
        XCTAssertEqual(added[kSecAttrAccessible as String] as? String, kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly as String)
        XCTAssertEqual(added[kSecAttrSynchronizable as String] as? Bool, false)
        XCTAssertEqual(added[kSecValueData as String] as? Data, Data("tok-example-0001".utf8))
        // Not the always-readable or the when-unlocked-only classes, and not one that can leave the device.
        XCTAssertNotEqual(added[kSecAttrAccessible as String] as? String, kSecAttrAccessibleAfterFirstUnlock as String)
        XCTAssertNotEqual(added[kSecAttrAccessible as String] as? String, kSecAttrAccessibleWhenUnlockedThisDeviceOnly as String)
    }

    func testSavingAgainUpdatesAndKeepsTheAccessClass() throws {
        let fake = FakeSecItems()
        let store = PhoneKeychainStore(backend: fake)
        try store.saveToken("one", forAccount: account)
        try store.saveToken("two", forAccount: account)
        XCTAssertEqual(fake.adds.count, 1)
        let changes = try XCTUnwrap(fake.updates.last).changes
        XCTAssertEqual(changes[kSecAttrAccessible as String] as? String, kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly as String)
        XCTAssertEqual(try store.token(forAccount: account), "two")
    }

    func testReadAsksForOneItemAndTheDataOnly() throws {
        let fake = FakeSecItems()
        let store = PhoneKeychainStore(backend: fake)
        XCTAssertNil(try store.token(forAccount: account))
        let q = try XCTUnwrap(fake.copies.first)
        XCTAssertEqual(q[kSecAttrSynchronizable as String] as? Bool, false)
        XCTAssertEqual(q[kSecReturnData as String] as? Bool, true)
        XCTAssertEqual(q[kSecMatchLimit as String] as? String, kSecMatchLimitOne as String)
    }

    func testDeleteAndErrors() throws {
        let fake = FakeSecItems()
        let store = PhoneKeychainStore(backend: fake)
        try store.saveToken("one", forAccount: account)
        try store.deleteToken(forAccount: account)
        XCTAssertNil(try store.token(forAccount: account))
        try store.deleteToken(forAccount: account) // already gone: fine
        fake.failWith = errSecInteractionNotAllowed
        XCTAssertThrowsError(try store.token(forAccount: account)) { XCTAssertEqual($0 as? KeychainFailure, KeychainFailure(status: errSecInteractionNotAllowed)) }
        XCTAssertThrowsError(try store.saveToken("x", forAccount: account))
    }

    func testTheWindowTokenSlotIsNotTheAppTokenSlot() {
        XCTAssertNotEqual(PhonePairing.account(for: URL(string: "https://mac-example.tail0000.ts.net")!),
                          BrowserTokenVault.account(forBase: account))
    }
}

final class RecordingEffects: PhoneEffects {
    var calls: [String] = []
    func cancelUploads() async { calls.append("cancel") }
    func deleteToken(forAccount account: String) { calls.append("delete \(account)") }
    func clearWebData() async { calls.append("clear web view") }
}

final class PhoneForgettingTests: XCTestCase {
    func testForgettingCancelsUploadsBeforeTheTokenIsDeleted() async {
        let effects = RecordingEffects()
        let base = URL(string: "https://mac-example.tail0000.ts.net")!
        await PhoneForgetting.forget(base: base, effects: effects)
        XCTAssertEqual(effects.calls, ["cancel", "delete https://mac-example.tail0000.ts.net", "clear web view"],
                       "uploads stop, the token goes, and the web view's cookie goes with it")
    }

    func testTheBackgroundSessionGivesUpAfterFifteenMinutes() {
        XCTAssertEqual(UploadPolicy.resourceTimeout, 15 * 60)
    }
}
