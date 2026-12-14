# Keychain Token Storage & Biometric Authentication

Self-contained reference for storing authentication tokens in Keychain and
protecting them with Keychain-bound biometric authentication (Face ID /
Touch ID). Covers the patterns most commonly needed alongside Sign in with
Apple, passkey, and OAuth flows.

This is an authentication-adjacent quick reference, not a full security
architecture guide. Route Keychain migration, access-control policy design,
CryptoKit encryption, Secure Enclave keys, certificate pinning, keychain
sharing, storage-hardening strategy, and OWASP MASVS/MASTG mapping to
`swift-security`.

## Contents

- [Storing Tokens in Keychain](#storing-tokens-in-keychain)
- [Reading Tokens from Keychain](#reading-tokens-from-keychain)
- [Deleting Tokens from Keychain](#deleting-tokens-from-keychain)
- [Biometric Authentication with LAContext](#biometric-authentication-with-lacontext)
- [Biometric-Protected Keychain Items](#biometric-protected-keychain-items)
- [Keychain Error Handling](#keychain-error-handling)
- [References](#references)

## Storing Tokens in Keychain

Store local user tokens in the Keychain. Keep private vendor keys on the
server. Run these blocking helpers off the main actor. They assume the
app has only its own access group. With Keychain Sharing or App Groups,
set the exact [`kSecAttrAccessGroup`](https://sosumi.ai/documentation/security/ksecattraccessgroup)
on every operation. Otherwise adds use the first group and reads, updates
and deletes search all groups. Keep `kSecAttrSynchronizable` false for
local sessions.

```swift
nonisolated func saveToKeychain(account: String, data: Data, service: String) throws {
    let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrAccount as String: account,
        kSecAttrService as String: service,
        kSecValueData as String: data,
        kSecAttrAccessible as String: kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
    ]

    let status = SecItemAdd(query as CFDictionary, nil)

    if status == errSecDuplicateItem {
        let updateQuery: [String: Any] = [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrAccount as String: account,
            kSecAttrService as String: service
        ]
        let updates: [String: Any] = [kSecValueData as String: data]
        let updateStatus = SecItemUpdate(updateQuery as CFDictionary, updates as CFDictionary)
        guard updateStatus == errSecSuccess else {
            throw KeychainError.updateFailed(updateStatus)
        }
    } else if status != errSecSuccess {
        throw KeychainError.saveFailed(status)
    }
}
```

## Reading Tokens from Keychain

```swift
nonisolated func readFromKeychain(account: String, service: String) throws -> Data {
    let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrAccount as String: account,
        kSecAttrService as String: service,
        kSecReturnData as String: true,
        kSecMatchLimit as String: kSecMatchLimitOne
    ]

    var result: AnyObject?
    let status = SecItemCopyMatching(query as CFDictionary, &result)

    guard status == errSecSuccess else { throw KeychainError.readFailed(status) }
    guard let data = result as? Data else { throw KeychainError.unexpectedData }
    return data
}
```

## Deleting Tokens from Keychain

```swift
nonisolated func deleteFromKeychain(account: String, service: String) throws {
    let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrAccount as String: account,
        kSecAttrService as String: service
    ]

    let status = SecItemDelete(query as CFDictionary)
    guard status == errSecSuccess || status == errSecItemNotFound else {
        throw KeychainError.deleteFailed(status)
    }
}
```

Use a `ThisDeviceOnly` accessibility class for sensitive app credentials unless
the product explicitly requires restore or sharing behavior. Choose broader
Keychain accessibility, migration, or sharing strategy in `swift-security`, not
in this authentication skill.

Do not use `kSecAttrAccessibleAlways` for app credentials; Apple marks it as not
recommended for application use because items remain accessible regardless of
lock state.


## Biometric Authentication with LAContext

Use `LAContext` from LocalAuthentication for Face ID / Touch ID prompts before
showing sensitive screens or performing protected actions. This is a local
interaction gate, not proof that a stored secret is safe to release. For tokens,
private keys, or high-value credentials, bind access to the Keychain item with
`SecAccessControl` and let `SecItemCopyMatching` perform the authentication.

```swift
import LocalAuthentication

func authenticateWithBiometrics() async throws -> Bool {
    let context = LAContext()
    var error: NSError?

    guard context.canEvaluatePolicy(
        .deviceOwnerAuthenticationWithBiometrics, error: &error
    ) else {
        // Biometrics not available -- fall back to passcode
        if context.canEvaluatePolicy(.deviceOwnerAuthentication, error: &error) {
            return try await context.evaluatePolicy(
                .deviceOwnerAuthentication,
                localizedReason: "Authenticate to access your account"
            )
        }
        throw AuthError.biometricsUnavailable
    }

    return try await context.evaluatePolicy(
        .deviceOwnerAuthenticationWithBiometrics,
        localizedReason: "Authenticate to access your account"
    )
}
```

### Info.plist Requirement

You MUST include `NSFaceIDUsageDescription` in Info.plist:

```xml
<key>NSFaceIDUsageDescription</key>
<string>Authenticate to access your secure data</string>
```

Missing this key causes a crash on Face ID devices.

### LAContext Configuration

```swift
func currentBiometricStateHash() -> Data? {
    let context = LAContext()
    guard context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: nil) else {
        return nil
    }
    return context.domainState.biometry.stateHash
}
```

On iOS 18+, `context.domainState.biometry.stateHash` is `nil` when no biometrics are enrolled. A change may reflect new enrollment or a major OS upgrade. Use it to prompt account verification. Protect credentials with a Keychain access control such as `.biometryCurrentSet`.

## Biometric-Protected Keychain Items

Protect Keychain items with `SecAccessControl` so the system requires biometric
authentication before releasing the secret. Include exact `kSecAttrService` and
`kSecAttrAccount` values (plus exact `kSecAttrAccessGroup` in multi-group apps)
and check `SecAccessControlCreateWithFlags` without force unwrapping.

```swift
nonisolated func saveBiometricToken(
    _ tokenData: Data,
    account: String,
    service: String
) throws {
    var error: Unmanaged<CFError>?
    guard let access = SecAccessControlCreateWithFlags(
        nil,
        kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly,
        .biometryCurrentSet,
        &error
    ) else {
        throw KeychainError.accessControlCreationFailed(error?.takeRetainedValue() as Error?)
    }

    let identityQuery: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrAccount as String: account,
        kSecAttrService as String: service,
        kSecAttrSynchronizable as String: false
    ]

    var addQuery = identityQuery
    addQuery[kSecValueData as String] = tokenData
    addQuery[kSecAttrAccessControl as String] = access

    let status = SecItemAdd(addQuery as CFDictionary, nil)
    guard status == errSecSuccess else { throw KeychainError.saveFailed(status) }
}
```

Read the protected item with the same exact `kSecAttrService` and
`kSecAttrAccount` alongside an `LAContext` so Keychain enforces biometric
authentication directly and handles missing items and failed reads explicitly.

```swift
nonisolated func readBiometricToken(
    account: String,
    service: String,
    reason: String
) throws -> Data? {
    let context = LAContext()
    context.localizedReason = reason

    let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrAccount as String: account,
        kSecAttrService as String: service,
        kSecAttrSynchronizable as String: false,
        kSecReturnData as String: true,
        kSecMatchLimit as String: kSecMatchLimitOne,
        kSecUseAuthenticationContext as String: context
    ]

    var result: AnyObject?
    let status = SecItemCopyMatching(query as CFDictionary, &result)
    switch status {
    case errSecSuccess:
        guard let tokenData = result as? Data else {
            throw KeychainError.unexpectedData
        }
        return tokenData
    case errSecItemNotFound:
        return nil
    case errSecUserCanceled:
        throw KeychainError.userCanceled
    case errSecAuthFailed:
        throw KeychainError.authenticationFailed
    case errSecInteractionNotAllowed:
        throw KeychainError.interactionNotAllowed
    default:
        throw KeychainError.readFailed(status)
    }
}
```

This is a create-only operation. A duplicate does not establish that an
existing item has the requested biometric policy. Verify ownership and
policy before updating the value or migrate to a new versioned account.

`.biometryCurrentSet` invalidates the item when enrollment changes.
Require sign-in for a missing or invalidated credential. Preserve it
when the user cancels or authentication fails. Defer a read that needs
interaction until the user can authenticate. See `swift-security` for
access policy changes and sharing.

## Keychain Error Handling

```swift
nonisolated enum KeychainError: LocalizedError {
    case accessControlCreationFailed((any Error)?)
    case saveFailed(OSStatus)
    case updateFailed(OSStatus)
    case readFailed(OSStatus)
    case deleteFailed(OSStatus)
    case unexpectedData
    case userCanceled
    case authenticationFailed
    case interactionNotAllowed

    var errorDescription: String? {
        switch self {
        case .accessControlCreationFailed(let error):
            return error?.localizedDescription ?? "Unable to create access control"
        case .saveFailed(let status),
             .updateFailed(let status),
             .readFailed(let status),
             .deleteFailed(let status):
            return SecCopyErrorMessageString(status, nil) as String? ?? "Unknown error"
        case .unexpectedData:
            return "Unexpected Keychain data format"
        case .userCanceled:
            return "Authentication canceled"
        case .authenticationFailed:
            return "Biometric authentication failed"
        case .interactionNotAllowed:
            return "Keychain interaction is unavailable"
        }
    }
}
```

## References

- [kSecAttrAccessGroup](https://sosumi.ai/documentation/security/ksecattraccessgroup)
- [Restricting keychain item accessibility](https://sosumi.ai/documentation/security/restricting-keychain-item-accessibility)
- [Accessing Keychain Items with Face ID or Touch ID](https://sosumi.ai/documentation/localauthentication/accessing-keychain-items-with-face-id-or-touch-id)
- [LAContext](https://sosumi.ai/documentation/localauthentication/lacontext)
- [NSFaceIDUsageDescription](https://sosumi.ai/documentation/bundleresources/information-property-list/nsfaceidusagedescription)
- [kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly](https://sosumi.ai/documentation/security/ksecattraccessiblewhenpasscodesetthisdeviceonly)
- [SecAccessControlCreateFlags.userPresence](https://sosumi.ai/documentation/security/secaccesscontrolcreateflags/userpresence)
- [SecAccessControlCreateFlags.biometryCurrentSet](https://sosumi.ai/documentation/security/secaccesscontrolcreateflags/biometrycurrentset)
