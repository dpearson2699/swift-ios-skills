# Migration and legacy stores

Move credentials out of `UserDefaults`, property lists and NSCoding archives.
The example covers a device-local session token on iOS. Keep the old data
available until the new item is readable and verified. Restoring a session
is a separate decision from copying its bytes.

## Contents

- [Startup and reinstall](#startup-and-reinstall)
- [One local credential](#one-local-credential)
- [Retryable migration](#retryable-migration)
- [Schema changes and app transfers](#schema-changes-and-app-transfers)
- [Testing recovery](#testing-recovery)
- [References](#references)

## Startup and reinstall

A missing `UserDefaults` flag can mean a new installation, a reset or a
changed preference key. Apple makes no general promise about Keychain
persistence after uninstall. Handle both surviving and missing items.

1. Hold back SDKs that restore sessions. A launch callback returning
   successfully says nothing about the outcome of asynchronous checks.
2. Before reading the marker or legacy files, check
   `UIApplication.shared.isProtectedDataAvailable`. This is a file-protection
   signal. Inspect the actual status of every Keychain operation separately.
3. With no marker, require sign-in. A different design can validate the
   stored session with the server and confirm the account with the person
   before resuming it. Record the marker only after successful sign-in or
   validation and successful credential storage.
4. With a marker, look up the account's token. Only `errSecItemNotFound`
   means no match. Validate a candidate token with the server. A timeout
   leaves the session unresolved. A definitive rejection requires sign-in.
5. Defer on `errSecInteractionNotAllowed`. It can mean that interaction is
   prohibited even when protected files are accessible. Keep the credential.
   Retry on unlock or when the scene becomes active and UI is allowed.

Use one lifecycle owner. Subscribe to
`UIApplication.protectedDataDidBecomeAvailableNotification` before checking
availability, then recheck on each event while deferred. Coalesce overlapping
attempts, remove the observer on teardown and ignore late results after sign-out
or an account switch. Recheck the marker and account on each retry.

```swift
import Foundation
import Security

nonisolated enum CredentialError: Error, Equatable {
    case status(OSStatus)
    case malformedValue
    case conflictingValue
}

nonisolated enum StartupDecision: Equatable, Sendable {
    case deferred
    case signIn
    case validateWithServer(Data)
}

nonisolated func startupDecision(
    protectedDataAvailable: Bool,
    hasMarker: () throws -> Bool,
    readToken: () throws -> Data?
) throws -> StartupDecision {
    guard protectedDataAvailable else { return .deferred }
    guard try hasMarker() else { return .signIn }
    do {
        guard let token = try readToken() else { return .signIn }
        guard !token.isEmpty else { throw CredentialError.malformedValue }
        return .validateWithServer(token)
    } catch CredentialError.status(errSecInteractionNotAllowed) {
        return .deferred
    }
}
```

## One local credential

Omitting `kSecAttrAccessGroup` lets reads, updates and deletes search all
the app's groups. Adds default to the first group. In apps with multiple
groups, supply the exact authorized group from the signed entitlements.
Choose the app's private group if a companion or extension must keep its own
session. Even an exact delete in a shared group affects every app using that item.

Keep a device-local credential non-synchronizable. `kSecAttrSynchronizableAny`
matches local and synced items. Deleting a synced item affects copies on
other devices. Never perform a class-wide or launch-triggered deletion.

```swift
nonisolated struct OwnedKeychainItem: Sendable {
    let service: String
    let account: String
    let accessGroup: String

    var identityQuery: [CFString: Any] {
        [
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: service,
            kSecAttrAccount: account,
            kSecAttrAccessGroup: accessGroup,
            kSecAttrSynchronizable: false
        ]
    }
}

actor LocalCredentialStore {
    let item: OwnedKeychainItem

    init(item: OwnedKeychainItem) {
        self.item = item
    }

    func read() throws -> Data? {
        var query = item.identityQuery
        query[kSecReturnData] = true
        query[kSecMatchLimit] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess else { throw CredentialError.status(status) }
        guard let data = result as? Data, !data.isEmpty else {
            throw CredentialError.malformedValue
        }
        return data
    }

    func signOutLocally() throws {
        let status = SecItemDelete(item.identityQuery as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw CredentialError.status(status)
        }
    }
}
```

The actor keeps blocking calls off the main actor. For explicit local sign-out,
stop session use and pending refreshes first. Serialize deletion with credential
writes. A missing item already satisfies the delete. Defer a blocked delete
and keep the account signed out while it is pending. Surface other failures.
Never let a delayed delete remove a replacement session. For server rejection,
confirm the rejected token still belongs to the current session before cleanup.

## Retryable migration

Keychain and preferences have no shared transaction. Stop concurrent writers,
including extensions, while migrating. First confirm access to the source.
Use a source adapter that throws on a failed read or decode and returns `nil`
only for known absence. If the store cannot distinguish the two, defer or
require sign-in before making a destructive decision.

```swift
nonisolated func migrateToken(
    readLegacy: () throws -> Data?,
    addDestination: (Data) throws -> OSStatus,
    readDestination: () throws -> Data?,
    removeLegacy: () throws -> Void
) throws {
    guard let original = try readLegacy() else { return }
    guard !original.isEmpty else { throw CredentialError.malformedValue }
    let status = try addDestination(original)
    guard status == errSecSuccess || status == errSecDuplicateItem else {
        throw CredentialError.status(status)
    }
    guard try readDestination() == original else {
        throw CredentialError.conflictingValue
    }
    try removeLegacy()
}

extension LocalCredentialStore {
    func migrate(
        readLegacy: @Sendable () throws -> Data?,
        removeLegacy: @Sendable () throws -> Void
    ) throws {
        try migrateToken(
            readLegacy: readLegacy,
            addDestination: { data in
                var query = item.identityQuery
                query[kSecValueData] = data
                query[kSecAttrAccessible] = kSecAttrAccessibleWhenUnlockedThisDeviceOnly
                return SecItemAdd(query as CFDictionary, nil)
            },
            readDestination: read,
            removeLegacy: removeLegacy
        )
    }
}
```

Use a new versioned account dedicated to this migration with a known access
policy. If the destination may come from another writer or policy, verify
its protection attributes too. A duplicate can be a previous interrupted
copy. If the bytes differ, preserve both and reconcile with the server or
require reauthentication. Never overwrite a newer credential from a stale
legacy copy.

Remove only the verified key with `removeObject(forKey:)` or the specific
legacy file. Confirm removal when the source supports it. Preserve unrelated
preferences and report cleanup failures. A crash after a write can leave
both copies, so repeat the verification on retry. Removing a preference
does not guarantee physical erasure or remove old backups. Rotate any token
that may have been exposed.

Keep `kSecAttrAccessible` out of lookup and delete queries. A protection
filter can hide an existing item and turn the next add into a duplicate.
Only choose `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` if background
access after first unlock is required.

## Schema changes and app transfers

- Store the schema version under a distinct, app-owned identity. Only
  `errSecItemNotFound` on that lookup starts at version zero. Reject
  malformed or unknown future versions. On lock or failure leave the
  version and source intact for retry.
- Run required steps in order for every supported upgrade path. Advance
  the version only when each required item is verified and its cleanup
  succeeds. If recording the version fails, retry idempotently. Keep the
  schema version separate from the sign-in marker.
- Keep service and account names stable. If they must change, migrate
  using the old and new identities. For a rollback window, retain only
  what the rollback actually needs and set an explicit removal deadline.
  Avoid retaining plaintext as a rollback mechanism.
- On an app transfer, compare signed access groups in both builds. For
  [apps using Keychain Sharing](keychain-sharing.md#app-transfers-between-teams),
  plan for sign-in again after the update. Never export credentials into
  shared containers or sandbox files.

## Testing recovery

Run the [migration and startup tests](testing-security-code.md#advanced-patterns)
with synthetic tokens. Simulate a lock during read-back, interrupted cleanup,
a duplicate with different bytes, a server timeout and an account switch.
Check that failed migrations preserve the source and the old schema version.
Verify the signed entitlement and real lock behavior separately on a device
using dedicated test items.

## References

- [`SecItemDelete(_:)`](https://sosumi.ai/documentation/security/secitemdelete(_:)) — query matching, deletion scope, and blocking-thread guidance
- [`SecItemUpdate(_:_:)`](https://sosumi.ai/documentation/security/secitemupdate(_:_:)) — search query, update attributes, and blocking-thread guidance
- [`kSecAttrAccessGroup`](https://sosumi.ai/documentation/security/ksecattraccessgroup) — access-group defaults and scoping searches or deletes to one group
- [`kSecAttrSynchronizable`](https://sosumi.ai/documentation/security/ksecattrsynchronizable) — `kCFBooleanFalse` local scope and cross-device deletion caveat
- [`Updating and deleting keychain items`](https://sosumi.ai/documentation/security/updating-and-deleting-keychain-items) — status checking for `errSecSuccess` and `errSecItemNotFound`
- [`Restricting keychain item accessibility`](https://sosumi.ai/documentation/security/restricting-keychain-item-accessibility) — `ThisDeviceOnly` backup restore rules and accessibility tiers
- [`errSecInteractionNotAllowed`](https://sosumi.ai/documentation/security/errsecinteractionnotallowed) — locked or unavailable Security Server interaction status
- [`errSecItemNotFound`](https://sosumi.ai/documentation/security/errsecitemnotfound) — genuine item absence status
- [`isProtectedDataAvailable`](https://sosumi.ai/documentation/uikit/uiapplication/isprotecteddataavailable) — `nonisolated` file data protection hint for `.complete` and `.completeUnlessOpen` files
- [`protectedDataDidBecomeAvailableNotification`](https://sosumi.ai/documentation/uikit/uiapplication/protecteddatadidbecomeavailablenotification) — notification for retrying protected-data access
