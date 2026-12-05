import Foundation
import Security

/// The few keychain calls the phone's token store makes, in the shape of `SecItem*`, so a test can stand in for the keychain and
/// assert exactly which attributes are asked for.
public protocol KeychainBackend: Sendable {
    func copy(_ query: [String: Any]) -> (status: OSStatus, data: Data?)
    func add(_ attributes: [String: Any]) -> OSStatus
    func update(_ query: [String: Any], _ changes: [String: Any]) -> OSStatus
    func delete(_ query: [String: Any]) -> OSStatus
}

/// The real keychain.
public struct SecItemBackend: KeychainBackend {
    public init() {}

    public func copy(_ query: [String: Any]) -> (status: OSStatus, data: Data?) {
        var item: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &item)
        return (status, item as? Data)
    }

    public func add(_ attributes: [String: Any]) -> OSStatus { SecItemAdd(attributes as CFDictionary, nil) }

    public func update(_ query: [String: Any], _ changes: [String: Any]) -> OSStatus {
        SecItemUpdate(query as CFDictionary, changes as CFDictionary)
    }

    public func delete(_ query: [String: Any]) -> OSStatus { SecItemDelete(query as CFDictionary) }
}

/// When the app clears what an earlier install left in the keychain. Deleting an app on iOS removes its preferences but not its
/// keychain items, so empty preferences on a first launch mean any `midstory.lookout` item is left over. A phone that is already
/// paired (an update from a build that did not keep the flag) never qualifies.
public enum FreshInstall {
    public static func shouldClearKeychain(hasLaunchedBefore: Bool, pairedBase: URL?) -> Bool {
        !hasLaunchedBefore && pairedBase == nil
    }
}

public struct KeychainFailure: Error, Equatable, LocalizedError {
    public let status: OSStatus
    public var errorDescription: String? { "The keychain refused (\(status))." }
}

/// The iPhone's token store (design, section 2): a generic-password item, service `midstory.lookout`, account = the Lookout's base
/// address, readable **after the first unlock** (so a background upload can use it) and **this device only** (never in iCloud
/// Keychain or a backup), and never synchronised.
public struct PhoneKeychainStore: TokenStore {
    public static let service = "midstory.lookout"
    /// `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly`.
    public static let accessible = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly as String

    private let backend: KeychainBackend

    public init(backend: KeychainBackend = SecItemBackend()) { self.backend = backend }

    /// What finds (or deletes) an item.
    func match(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: Self.service,
         kSecAttrAccount as String: account,
         kSecAttrSynchronizable as String: false]
    }

    /// What a new item carries: the match, the data and the accessibility class.
    func newItem(_ account: String, _ data: Data) -> [String: Any] {
        var attributes = match(account)
        attributes[kSecValueData as String] = data
        attributes[kSecAttrAccessible as String] = Self.accessible
        return attributes
    }

    public func token(forAccount account: String) throws -> String? {
        var query = match(account)
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        let (status, data) = backend.copy(query)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = data else { throw KeychainFailure(status: status) }
        return String(data: data, encoding: .utf8)
    }

    public func saveToken(_ token: String, forAccount account: String) throws {
        let data = Data(token.utf8)
        // An update also re-asserts the accessibility class, so an item an older build saved more loosely is tightened.
        let update = backend.update(match(account), [kSecValueData as String: data, kSecAttrAccessible as String: Self.accessible])
        if update == errSecSuccess { return }
        guard update == errSecItemNotFound else { throw KeychainFailure(status: update) }
        let status = backend.add(newItem(account, data))
        guard status == errSecSuccess else { throw KeychainFailure(status: status) }
    }

    /// Every item of this service, whatever its account. For a fresh install: iOS keeps keychain items when an app is deleted, so a
    /// token from an earlier install would still be here with nothing in the app that knows about it.
    public func deleteAll() throws {
        let status = backend.delete([kSecClass as String: kSecClassGenericPassword,
                                     kSecAttrService as String: Self.service,
                                     kSecAttrSynchronizable as String: false])
        guard status == errSecSuccess || status == errSecItemNotFound else { throw KeychainFailure(status: status) }
    }

    public func deleteToken(forAccount account: String) throws {
        let status = backend.delete(match(account))
        guard status == errSecSuccess || status == errSecItemNotFound else { throw KeychainFailure(status: status) }
    }
}
