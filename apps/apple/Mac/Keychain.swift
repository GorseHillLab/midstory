import Foundation
import Security
import MidstoryKit

/// The device tokens, as generic-password items in the login keychain: service `midstory.lookout`, account = the Lookout's base
/// address (the window's token has its own account, see `BrowserTokenVault`).
///
/// An unsigned build can't use the data-protection keychain (that needs a signed team identity and an entitlement), so these
/// items go to the login keychain, never synced (`kSecAttrSynchronizable` is false). Whether the keychain accepts them for an
/// unsigned build is one of the things the maintainer checks by hand (brief 8).
struct KeychainTokenStore: TokenStore {
    static let service = "midstory.lookout"

    private func query(_ account: String) -> [String: Any] {
        [kSecClass as String: kSecClassGenericPassword,
         kSecAttrService as String: Self.service,
         kSecAttrAccount as String: account,
         kSecAttrSynchronizable as String: false]
    }

    /// `ok`, `not found`, or the OSStatus code and Apple's words for it. Never the item or its account.
    static func result(_ status: OSStatus) -> String {
        switch status {
        case errSecSuccess: return "ok"
        case errSecItemNotFound: return "not found"
        default: return "OSStatus \(status) (\((SecCopyErrorMessageString(status, nil) as String?) ?? "unknown error"))"
        }
    }

    struct Failure: LocalizedError {
        let status: OSStatus
        var errorDescription: String? {
            "The keychain refused (\(status)): " + ((SecCopyErrorMessageString(status, nil) as String?) ?? "unknown error")
        }
    }

    func token(forAccount account: String) throws -> String? {
        var q = query(account)
        q[kSecReturnData as String] = true
        q[kSecMatchLimit as String] = kSecMatchLimitOne
        var item: CFTypeRef?
        let status = SecItemCopyMatching(q as CFDictionary, &item)
        AppLog.log(.keychain, "read: \(Self.result(status))", error: status != errSecSuccess && status != errSecItemNotFound)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess, let data = item as? Data else { throw Failure(status: status) }
        return String(data: data, encoding: .utf8)
    }

    func saveToken(_ token: String, forAccount account: String) throws {
        let data = Data(token.utf8)
        let update = SecItemUpdate(query(account) as CFDictionary, [kSecValueData as String: data] as CFDictionary)
        AppLog.log(.keychain, "update: \(Self.result(update))", error: update != errSecSuccess && update != errSecItemNotFound)
        if update == errSecSuccess { return }
        guard update == errSecItemNotFound else { throw Failure(status: update) }
        var add = query(account)
        add[kSecValueData as String] = data
        let status = SecItemAdd(add as CFDictionary, nil)
        AppLog.log(.keychain, "add: \(Self.result(status))", error: status != errSecSuccess)
        guard status == errSecSuccess else { throw Failure(status: status) }
    }

    func deleteToken(forAccount account: String) throws {
        let status = SecItemDelete(query(account) as CFDictionary)
        AppLog.log(.keychain, "delete: \(Self.result(status))", error: status != errSecSuccess && status != errSecItemNotFound)
        guard status == errSecSuccess || status == errSecItemNotFound else { throw Failure(status: status) }
    }
}
