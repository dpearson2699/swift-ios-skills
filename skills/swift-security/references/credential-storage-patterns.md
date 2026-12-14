# Credential Storage Patterns

Keep credentials in the Keychain. Choose an access policy, update a
rotated token pair as one item, and clear session data on logout. Keep
long-lived service secrets on a backend.

## Contents

- [The Six Anti-Patterns AI Code Generators Reproduce](#the-six-anti-patterns-ai-code-generators-reproduce)
  - [Anti-Pattern 1 — Tokens in UserDefaults](#anti-pattern-1--tokens-in-userdefaults)
  - [Anti-Pattern 2 — Hardcoded API Keys in Source Code](#anti-pattern-2--hardcoded-api-keys-in-source-code)
  - [Anti-Pattern 3 — Production Secrets in .xcconfig](#anti-pattern-3--production-secrets-in-xcconfig)
  - [Anti-Pattern 4 — Missing kSecAttrAccessible Specification](#anti-pattern-4--missing-ksecattraccessible-specification)
  - [Anti-Pattern 5 — Non-Atomic Token Refresh](#anti-pattern-5--non-atomic-token-refresh)
  - [Anti-Pattern 6 — Incomplete Credential Clearing on Logout](#anti-pattern-6--incomplete-credential-clearing-on-logout)
  - [Correct Baseline for Credential Storage](#correct-baseline-for-credential-storage)
- [Data Protection Class Selection for Credentials](#data-protection-class-selection-for-credentials)
- [Actor-Based KeychainManager — Thread-Safe Credential Storage](#actor-based-keychainmanager--thread-safe-credential-storage)
- [OAuth2 Token Storage and Retrieval Cycle](#oauth2-token-storage-and-retrieval-cycle)
  - [Token Model](#token-model)
- [Atomic Token Refresh with Rotation Support](#atomic-token-refresh-with-rotation-support)
  - [Sharing a refresh task](#sharing-a-refresh-task)
- [Server-side secrets and scoped tokens](#server-side-secrets-and-scoped-tokens)
- [Comprehensive Credential Clearing on Logout](#comprehensive-credential-clearing-on-logout)
- [Key Rotation and Versioned Migration](#key-rotation-and-versioned-migration)
  - [Rotation Strategies by Secret Type](#rotation-strategies-by-secret-type)
  - [Versioned Keychain Items for Migration](#versioned-keychain-items-for-migration)
  - [Detecting Compromised Credentials](#detecting-compromised-credentials)
- [Device Binding and Backup Implications](#device-binding-and-backup-implications)
- [Biometric Protection for High-Value Credentials](#biometric-protection-for-high-value-credentials)
- [iOS 17+ and 18+ Modernizations](#ios-17-and-18-modernizations)
- [Static Analysis and CI/CD Guardrails](#static-analysis-and-cicd-guardrails)
- [OWASP MASTG Compliance Mapping](#owasp-mastg-compliance-mapping)
- [Summary Checklist](#summary-checklist)

## The Six Anti-Patterns AI Code Generators Reproduce

AI coding assistants routinely generate insecure credential handling. Each anti-pattern below is documented with evidence, an incorrect code sample, and the correct alternative.

### Anti-Pattern 1 — Tokens in UserDefaults

`UserDefaults` writes an unencrypted XML plist at `/var/mobile/Containers/Data/Application/{APP_ID}/Library/Preferences/{BUNDLE_ID}.plist`. This file is included in iTunes/Finder device backups, readable with iMazing or iExplorer on non-jailbroken devices, and trivially extractable on jailbroken devices via `objection`'s `ios nsuserdefaults get` command. Apple's documentation is explicit: the defaults system stores information on disk in an unencrypted format and must not be used for personal or sensitive information.

```swift
// ❌ INCORRECT — AI-generated token storage in UserDefaults
// Tokens are written as plaintext XML plist, readable from device backups
func saveTokens(accessToken: String, refreshToken: String) {
    UserDefaults.standard.set(accessToken, forKey: "access_token")
    UserDefaults.standard.set(refreshToken, forKey: "refresh_token")
}
```

**OWASP mapping:** Violates M9 (Insecure Data Storage), MASVS-STORAGE-1, MASWE-0002, and fails MASTG-TEST-0300/0301.

> For the canonical ❌/✅ code samples, objection detection commands, and full remediation checklist for this pattern, see `common-anti-patterns.md` § Anti-Pattern #1 — Storing Secrets in UserDefaults.

### Anti-Pattern 2 — Hardcoded API Keys in Source Code

CISA and the FBI classify hardcoded credentials as a formal "bad security practice" (CWE-798, ranked in 2024 CWE Top 25). The Cybernews research team found 815,000+ hardcoded secrets across 156,080 iOS apps simply by unzipping IPA files and scanning plaintext — no decompilation required.

```swift
// ❌ INCORRECT — Hardcoded API key discoverable via `strings` on the Mach-O binary
struct APIConfig {
    static let stripeSecretKey = "sk_live_51ABC123DEF456..."
    static let firebaseAPIKey = "AIzaSyB1234567890abcdefg"
}
// Attacker runs: strings MyApp.app/MyApp | grep "sk_live"
```

**OWASP mapping:** Violates M1 (Improper Credential Usage), MASWE-0005, and CISA/FBI advisory item #8.

### Anti-Pattern 3 — Production Secrets in .xcconfig

The `.xcconfig` pattern solves only the git-commit problem. When you reference `$(MY_API_KEY)` in Info.plist, Xcode resolves the variable at build time and embeds the literal plaintext value in the compiled Info.plist inside the `.app` bundle. Extraction takes seconds: rename `.ipa` to `.zip`, unzip, open Info.plist.

```swift
// ❌ INCORRECT — .xcconfig value compiled into Info.plist as plaintext
// In Secrets.xcconfig:  MAPS_API_KEY = gm_pk_a1b2c3d4e5f6g7h8i9
// In Info.plist:         <key>MapsAPIKey</key><string>$(MAPS_API_KEY)</string>

let apiKey = Bundle.main.infoDictionary?["MapsAPIKey"] as? String
// Attacker: unzip App.ipa && plutil -p Payload/App.app/Info.plist | grep Maps
```

### Anti-Pattern 4 — Missing kSecAttrAccessible Specification

When you add a Keychain item without specifying `kSecAttrAccessible`, the system applies the default: `kSecAttrAccessibleWhenUnlocked` (iOS 4.0+). While reasonable, this default allows Keychain items to migrate to new devices via encrypted backups and treats devices without a passcode as "always unlocked." Explicitly setting `kSecAttrAccessibleWhenUnlockedThisDeviceOnly` prevents backup migration and confines the credential to the original hardware.

### Anti-Pattern 5 — Non-Atomic Token Refresh

When an access token expires, the app must replace it atomically with add-or-update semantics. If the app deletes the old token and stores the new one as separate operations, a crash between those operations leaves the Keychain in an inconsistent state. Concurrent refresh attempts compound the problem: two threads can both detect expiry, both call the refresh endpoint, and one writes a stale or already-rotated refresh token. With Refresh Token Rotation (RTR), this race can invalidate the entire token family.

### Anti-Pattern 6 — Incomplete Credential Clearing on Logout

The most common partial-cleanup bug is deleting the access token while leaving the refresh token in the Keychain. A refresh token is often longer-lived and more powerful — it can silently generate new access tokens.

```swift
// ❌ INCORRECT — Partial cleanup leaves refresh token behind
func logout() {
    let query: [String: Any] = [
        kSecClass as String: kSecClassGenericPassword,
        kSecAttrService as String: "com.myapp.auth",
        kSecAttrAccount as String: "access_token"
    ]
    SecItemDelete(query as CFDictionary)
    // BUG: refresh_token, user_profile, cached API keys all remain
}
```

### Correct Baseline for Credential Storage

- Keep the local session in Keychain and the vendor secret on the server.
- Choose an explicit access policy. Check each `OSStatus`.
- Update replaceable tokens in place. Create long-lived identities only once.
- On sign-out, remove only the signed-in session and its derived data.

## Data Protection Class Selection for Credentials

Choose the narrowest access window that supports the operation.

| Accessibility Class                                | Device-Bound | Background Access       | Primary Use Case              | Risk Note                                                           |
| -------------------------------------------------- | ------------ | ----------------------- | ----------------------------- | ------------------------------------------------------------------- |
| `kSecAttrAccessibleWhenUnlockedThisDeviceOnly`     | Yes          | No                      | Foreground OAuth tokens       | Use for ordinary foreground sessions                 |
| `kSecAttrAccessibleWhenPasscodeSetThisDeviceOnly`  | Yes          | No                      | Highest-assurance secrets     | Item permanently destroyed if user removes passcode                 |
| `kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly` | Yes          | Yes (post-first unlock) | Background token refresh      | Larger exposure window; use only when background access is required |
| `kSecAttrAccessibleAfterFirstUnlock`               | No           | Yes                     | Background + backup migration | Transfers via encrypted backup; avoid for sensitive tokens          |

Keep local tokens non-synced. Use `AfterFirstUnlockThisDeviceOnly` only
when background access is required. See [access control](keychain-access-control.md)
for additional user-presence and passcode requirements.

## Actor-Based KeychainManager — Thread-Safe Credential Storage

Use a single manager per service and access group. Its synchronous actor
methods serialize this instance's writes. Other processes and other
managers can still modify shared items. Handle duplicate and missing
items even with an actor.

When [`kSecAttrAccessGroup`](https://sosumi.ai/documentation/security/ksecattraccessgroup)
is omitted, an add uses the first group. Reads, updates and deletes search
all authorized groups. An app with Keychain Sharing or App Groups should
supply the exact entitled group on every operation. Use
[`kSecAttrSynchronizable`](https://sosumi.ai/documentation/security/ksecattrsynchronizable)
set to `false` for a local session.

```swift
import Foundation
import Security

public actor KeychainManager {

    public enum KeychainError: Error {
        case unexpectedStatus(OSStatus), itemNotFound, encodingFailed, decodingFailed
    }

    let service: String
    private let accessGroup: String?
    private let accessibility: CFString

    public init(service: String, accessGroup: String? = nil,
                accessibility: CFString = kSecAttrAccessibleWhenUnlockedThisDeviceOnly) {
        self.service = service
        self.accessGroup = accessGroup
        self.accessibility = accessibility
    }

    func baseQuery(account: String) -> [CFString: Any] {
        var q: [CFString: Any] = [
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: service,
            kSecAttrAccount: account,
            kSecAttrSynchronizable: false
        ]
        if let accessGroup { q[kSecAttrAccessGroup] = accessGroup }
        #if os(macOS)
        q[kSecUseDataProtectionKeychain] = true
        #endif
        return q
    }

    public func save(account: String, data: Data) throws {
        let identity = baseQuery(account: account)
        let attributes: [CFString: Any] = [kSecValueData: data, kSecAttrAccessible: accessibility]
        var item = identity
        item[kSecValueData] = data
        item[kSecAttrAccessible] = accessibility
        var status = SecItemAdd(item as CFDictionary, nil)
        if status == errSecDuplicateItem {
            status = SecItemUpdate(identity as CFDictionary, attributes as CFDictionary)
        }
        guard status == errSecSuccess else { throw KeychainError.unexpectedStatus(status) }
    }

    public func load(account: String) throws -> Data {
        var q = baseQuery(account: account)
        q[kSecReturnData] = true
        q[kSecMatchLimit] = kSecMatchLimitOne
        var result: AnyObject?
        let status = SecItemCopyMatching(q as CFDictionary, &result)
        switch status {
        case errSecSuccess:
            guard let data = result as? Data else { throw KeychainError.decodingFailed }
            return data
        case errSecItemNotFound: throw KeychainError.itemNotFound
        default: throw KeychainError.unexpectedStatus(status)
        }
    }

    public func delete(account: String) throws {
        let status = SecItemDelete(baseQuery(account: account) as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw KeychainError.unexpectedStatus(status)
        }
    }
}
```

Keychain calls block the thread executing them. Keep them off the main
actor. If sustained blocking is a concern, isolate them on a dedicated
serial queue. An actor can accept other work whenever a method suspends.

## OAuth2 Token Storage and Retrieval Cycle

Use `authentication` for OAuth presentation and callback checks. After a
successful code exchange, persist the token pair under a single service
and account with `save(account:data:)`. Tie the account to the signed-in
session so an old request cannot overwrite a later login.

### Token Model

```swift
nonisolated struct OAuthTokens: Codable, Sendable {
    let accessToken: String
    let refreshToken: String
    let expiresAt: Date
    let tokenType: String
}
```

## Atomic Token Refresh with Rotation Support

A provider may invalidate the previous refresh token on rotation. Encode
the replacement pair together and [update the existing item](https://sosumi.ai/documentation/security/updating-and-deleting-keychain-items).
Deleting it first can lose the only local copy if the app stops between
writes. A missing item during refresh may indicate logout. Propagate the
error instead of restoring that session.

```swift
extension KeychainManager {
    func replaceTokens(_ tokens: OAuthTokens, account: String) throws {
        let data = try JSONEncoder().encode(tokens)
        let query = baseQuery(account: account)
        let changes: [CFString: Any] = [kSecValueData: data]
        let status = SecItemUpdate(query as CFDictionary, changes as CFDictionary)
        if status == errSecItemNotFound { throw KeychainError.itemNotFound }
        guard status == errSecSuccess else { throw KeychainError.unexpectedStatus(status) }
    }
}
```

This local write cannot commit the server's rotation and the Keychain
update together. Handle interrupted writes according to the provider's
recovery policy. Reauthenticate if the rotated credentials are lost.

### Sharing a refresh task

Share one coordinator per signed-in session. Store the task before the
first suspension so concurrent readers share the same load and refresh.
Inject the provider's exchange and a clock for expiry checks.

```swift
actor TokenRefreshCoordinator {
    private let keychain: KeychainManager
    private let account: String
    private let now: @Sendable () -> Date
    private let exchange: @Sendable (String) async throws -> OAuthTokens
    private var pending: Task<String, Error>?
    private var signedOut = false

    init(keychain: KeychainManager, account: String, now: @escaping @Sendable () -> Date,
         exchange: @escaping @Sendable (String) async throws -> OAuthTokens) {
        self.keychain = keychain
        self.account = account
        self.now = now
        self.exchange = exchange
    }

    func validAccessToken() async throws -> String {
        guard !signedOut else { throw CancellationError() }
        if let pending {
            let token = try await pending.value
            guard !signedOut else { throw CancellationError() }
            return token
        }
        let task = Task {
            let data = try await keychain.load(account: account)
            let tokens = try JSONDecoder().decode(OAuthTokens.self, from: data)
            try Task.checkCancellation()
            if tokens.expiresAt.timeIntervalSince(now()) > 60 { return tokens.accessToken }
            let updated = try await exchange(tokens.refreshToken)
            try Task.checkCancellation()
            try await keychain.replaceTokens(updated, account: account)
            try Task.checkCancellation()
            return updated.accessToken
        }
        pending = task
        defer { pending = nil }
        let token = try await task.value
        guard !signedOut else { throw CancellationError() }
        return token
    }

    func invalidate() {
        signedOut = true
        pending?.cancel()
    }
}
```

Call `invalidate()` before revoking or deleting credentials on sign-out.
A locked Keychain (`errSecInteractionNotAllowed`) or a transient network
failure allows recovery. Surface the error and preserve credentials.

## Server-side secrets and scoped tokens

Make vendor requests on the backend. Keep its long-lived key there, even
when the app uses App Attest. Authenticate the user, authorize the operation
and return only the result or a short-lived token scoped to that user.
For a renewable session, use the [refresh coordinator](#sharing-a-refresh-task)
with the server's expiry time and an injected clock.

## Comprehensive Credential Clearing on Logout

1. Invalidate the session coordinator, cancel work, and prevent new authenticated requests.
2. Revoke tokens with the provider when supported. A network failure must not block local sign-out.
3. Delete the signed-in session's Keychain item using exact `kSecAttrService`, exact session `kSecAttrAccount`, exact authorized `kSecAttrAccessGroup` in multi-group apps, and non-synced scope (`kSecAttrSynchronizable` set to `false`). Delete any derived session secrets by their explicit account names, check every `OSStatus`, and handle failures.
4. Clear account-specific profile data, caches, and app-owned cookies. Verify a delayed refresh cannot restore the session or affect a later login.

## Key Rotation and Versioned Migration

### Rotation Strategies by Secret Type

Use the provider's rotation and reuse-detection policy for refresh
tokens. Rotate a vendor key on the server, verify the replacement and
revoke the old key.

### Versioned Keychain Items for Migration

Pause other writers. Add a new versioned account with the intended policy
and read it back before removing the old account. A duplicate can mean a
previous attempt succeeded or a different credential exists. Verify the
destination's identity, protection and value first. On a conflict or
locked read, keep both copies. See [retryable migration](migration-legacy-stores.md#retryable-migration).

### Detecting Compromised Credentials

If the server confirms token reuse or revocation, invalidate the session
and require sign-in. Keep transport errors separate from confirmed rejection.

## Device Binding and Backup Implications

A `ThisDeviceOnly` credential does not migrate to a different device through
backup restore. A missing item calls for sign-in. An unavailable item may
be readable after unlock. A stored token still requires validation before
restoring a session. Follow [startup and reinstall](migration-legacy-stores.md#startup-and-reinstall).

## Biometric Protection for High-Value Credentials

For user-initiated operations such as payment authorization, bind the
credential to [an access control policy](keychain-access-control.md).
Use [LocalAuthentication](biometric-authentication.md) to configure the
prompt. Keep background refresh independent of an interactive prompt.

## iOS 17+ and 18+ Modernizations

**iOS 17** introduced `ASWebAuthenticationSession.Callback` (iOS 17.4+), enabling HTTPS universal link callbacks instead of custom URL schemes — more secure redirect handling that verifies domain ownership. Shared password groups let teams share credentials via end-to-end encrypted iCloud Keychain. Third-party credential provider extensions can now supply passkeys alongside passwords.

**iOS 18** brought the standalone Passwords app (replacing Keychain Access for end users), automatic passkey upgrades via `.conditional` registration style, and expanded credential provider extensions to support verification codes. No new `SecItem*` APIs were introduced, but the ecosystem shift toward passkeys means the Keychain's role is evolving from storing passwords to storing cryptographic keys for WebAuthn-based authentication.

**WWDC 2024** Session 10125 "Streamline sign-in with passkey upgrades and credential managers" detailed the automatic passkey upgrade flow. WWDC 2021 Session 10105 introduced on-device TOTP verification code generation synced via iCloud Keychain, reducing dependence on SMS-based 2FA.

**Swift 6 strict concurrency direction:** The community `swift-keychain-kit` library introduces `SecretData` as a non-copyable type (`~Copyable`) that uses `mlock` to prevent swapping to disk and zeroes memory on deallocation. While not yet an Apple framework, this pattern points toward where Keychain APIs are heading: consumed secrets that cannot accidentally be copied into insecure memory.

---

## Static Analysis and CI/CD Guardrails

Catch credential anti-patterns before they reach production:

| Tool                         | Purpose                                                | Integration Point        |
| ---------------------------- | ------------------------------------------------------ | ------------------------ |
| **truffleHog / gitleaks**    | Scan for hardcoded secrets in source code              | PR/commit hooks          |
| **strings / class-dump**     | Verify no secrets in compiled binary                   | Post-build CI step       |
| **SwiftLint** (custom rules) | Flag `UserDefaults` usage for token-like keys          | Local + CI               |
| **Frida / Objection**        | Verify `kSecAttrAccessible` values at runtime          | QA / penetration testing |
| **MobSF**                    | Automated network traffic and storage leakage analysis | Dynamic regression gate  |

**Rule:** Fail the build if static analysis detects secrets in the codebase or compiled binary.

---

## OWASP MASTG Compliance Mapping

The OWASP Mobile Top 10 (2024) places M1 (Improper Credential Usage) as the number-one mobile security risk. The MASVS v2.1.0 restructured requirements with MASWE (Mobile App Security Weakness Enumeration) bridging controls to specific tests.

| Pattern                                    | OWASP Controls          | MASWE Weaknesses                   | MASTG Tests                           |
| ------------------------------------------ | ----------------------- | ---------------------------------- | ------------------------------------- |
| Keychain with `WhenUnlockedThisDeviceOnly` | M1, M9, MASVS-STORAGE-1 | MASWE-0002, MASWE-0004, MASWE-0036 | MASTG-TEST-0299, 0300, 0301, 0302     |
| Actor-based thread-safe access             | M9, MASVS-STORAGE-1     | MASWE-0002                         | MASTG-TEST-0300                       |
| ASWebAuthenticationSession (ephemeral)     | M1, MASVS-AUTH-1        | MASWE-0032                         | MASTG-TEST-0064                       |
| Atomic token refresh                       | M1, MASVS-AUTH-1        | MASWE-0038                         | —                                     |
| Runtime secret fetching                    | M1, MASVS-STORAGE-1     | MASWE-0005                         | —                                     |
| Comprehensive logout cleanup               | M9, MASVS-STORAGE-2     | MASWE-0004                         | MASTG-TEST-0298                       |
| Biometric + `ThisDeviceOnly`               | M9, MASVS-STORAGE-2     | MASWE-0046                         | MASTG-TEST-0298, MASTG-DEMO-0043–0047 |

The legacy test identifiers MSTG-STORAGE-1 and MSTG-STORAGE-2 map to the deprecated MASTG-TEST-0052 and MASTG-TEST-0053, now replaced by the granular suite MASTG-TEST-0296 through MASTG-TEST-0314.

---

## Summary Checklist

1. **Local credentials** — persist a session only in the Keychain under an explicit access policy.
2. **Serialized access** — share a Keychain manager per service and handle concurrent writes from other processes.
3. **Web sign-in** — use `ASWebAuthenticationSession` with PKCE and validate state before exchanging a code.
4. **Token rotation** — share concurrent refreshes and write the pair with one `SecItemUpdate`. Never delete the current item before replacing it.
5. **Server-side vendor secrets** — keep private long-lived third-party API keys on your backend proxy and issue only short-lived scoped user tokens to the client, caching them in Keychain with server-issued expiry metadata and an injected clock
6. **Logout** — invalidate the coordinator, revoke tokens when possible, and delete the signed-in session account and any explicitly named derived accounts using exact service, authorized access group, and non-synced scope alongside cookies and caches
7. **Local scope** — use `kSecAttrSynchronizable` set to `false` for local sessions.
8. **Device restore detection** — app detects missing `ThisDeviceOnly` credentials after device restore and gracefully routes to re-authentication
9. **Versioned migration** — Keychain items versioned via `kSecAttrAccount` naming (e.g., `oauth_tokens_v2`) to support format changes and rollback during rotation
10. **CI/CD secret scanning** — static analysis (truffleHog, gitleaks, `strings`) integrated into build pipeline to catch hardcoded secrets before deployment; fail the build on detection
11. **OWASP MASTG compliance** — patterns satisfy M1, M9, MASVS-STORAGE-1, MASVS-AUTH-1 controls; validate with MASTG-TEST-0298 through 0302 and dynamic analysis (Frida/Objection) confirming protection classes at runtime
