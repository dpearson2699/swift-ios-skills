---
name: device-integrity
description: "Verify device legitimacy and app integrity with DeviceCheck and App Attest. Use when storing DCDevice per-device bits, generating DCAppAttestService attestations and assertions, validating app authenticity with Apple servers, or hardening sensitive backend endpoints against compromised clients. Use trustinsights for iOS 27+ social-engineering and scam coaching checks."
---

# Device Integrity

Verify that requests to your server come from a genuine Apple device running a
legitimate instance of your app. DeviceCheck provides per-device bits for
simple flags (e.g., "claimed promo offer"). App Attest uses Secure Enclave keys
and Apple attestation to cryptographically prove app legitimacy on sensitive
requests.

## Contents

- [DCDevice (DeviceCheck Tokens)](#dcdevice-devicecheck-tokens)
- [DCAppAttestService (App Attest)](#dcappattestservice-app-attest)
- [App Attest Key Generation](#app-attest-key-generation)
- [App Attest Attestation Flow](#app-attest-attestation-flow)
- [App Attest Assertion Flow](#app-attest-assertion-flow)
- [Server Verification Guidance](#server-verification-guidance)
- [Error Handling](#error-handling)
- [Common Patterns](#common-patterns)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## DCDevice (DeviceCheck Tokens)

[`DCDevice`](https://sosumi.ai/documentation/devicecheck/dcdevice) generates a
unique, ephemeral token that identifies a device. Treat each token as
single-use: generate a new token for each server operation instead of caching or
reusing one. The token is sent to your server, which then communicates with
Apple's servers to read or set two per-device bits. Available on iOS 11+.

### Token Generation

```swift
import DeviceCheck

func generateDeviceToken() async throws -> Data {
    guard DCDevice.current.isSupported else {
        throw DeviceIntegrityError.deviceCheckUnsupported
    }

    return try await DCDevice.current.generateToken()
}
```

### Sending the Token to Your Server

```swift
func sendTokenToServer(_ token: Data) async throws {
    let tokenString = token.base64EncodedString()

    var request = URLRequest(url: serverURL.appending(path: "verify-device"))
    request.httpMethod = "POST"
    request.setValue("application/json", forHTTPHeaderField: "Content-Type")
    request.httpBody = try JSONEncoder().encode(["device_token": tokenString])

    let (_, response) = try await URLSession.shared.data(for: request)
    guard let httpResponse = response as? HTTPURLResponse,
          httpResponse.statusCode == 200 else {
        throw DeviceIntegrityError.serverVerificationFailed
    }
}
```

### Server-Side Overview

The server exchanges each fresh token with Apple's authenticated DeviceCheck API.
Load [DeviceCheck Server Endpoints](references/device-integrity-patterns.md#devicecheck-server-endpoints)
for endpoint and environment details.

### What the Two Bits Are For

Apple stores two Boolean values per device per developer team. You decide what
they mean. Common uses:

- **Bit 0:** Device has claimed a promotional offer.
- **Bit 1:** Device has been flagged for fraud.

Bits persist across app reinstall. You control when to reset them via the
server API.

## DCAppAttestService (App Attest)

[`DCAppAttestService`](https://sosumi.ai/documentation/devicecheck/dcappattestservice)
validates that a specific instance of your app on a specific device is
legitimate. It uses a hardware-backed key in the Secure Enclave to create
cryptographic attestations and assertions. Available on iOS 14+.

The flow has three phases:
1. **Key generation** -- create a key pair in the Secure Enclave.
2. **Attestation** -- Apple certifies the key belongs to a genuine Apple device running your app.
3. **Assertion** -- sign server requests with the attested key to prove ongoing legitimacy.

### Checking Support

Check `DCAppAttestService.shared.isSupported` before starting. On
unsupported devices use another server-approved risk assessment, such
as a fresh `DCDevice` token when available.

For app extensions, App Attest is supported only in Action, extensible SSO, and
watchOS extensions. Treat other extension types as unsupported even if
`isSupported` returns `true`.

## App Attest Key Generation

Share one manager per account on each device. Keep a single writer for
that record. Regular updates preserve App Attest keys. Reinstall, device
migration and backup restore require a new key even if an identifier
remains. A missing launch flag alone cannot establish this.

Use a fixed service, account and [authorized group](https://sosumi.ai/documentation/security/ksecattraccessgroup).
Keep [synchronization](https://sosumi.ai/documentation/security/ksecattrsynchronizable)
off. Only a missing item permits creation. A duplicate
[add](https://sosumi.ai/documentation/security/secitemadd(_:_:)) must
retain the existing key. A lock, corrupt record or entitlement failure
must surface without generating another identity.

Combine the Swift sections with the [retry helper](references/device-integrity-patterns.md#retry-strategy),
[record changes](references/device-integrity-patterns.md#handling-rejected-keys)
and [errors](references/device-integrity-patterns.md#error-type) in one
source file. Supply the authenticated backend and monotonic clock at the
app boundary.

```swift
import DeviceCheck
import Foundation
import Security

nonisolated struct AppAttestKeyRecord: Codable, Sendable, Equatable {
    enum State: String, Codable, Sendable { case pending, submitted, attested }
    let keyId: String
    let state: State
}

actor AppAttestManager {
    private let backend: any AttestationBackend
    private let clock: any Clock<Duration>
    private let keychainService: String
    private let keychainAccount: String
    private let accessGroup: String
    private var registration: Task<String, any Error>?

    init(account: String, service: String, accessGroup: String,
         backend: any AttestationBackend, clock: any Clock<Duration>) throws {
        guard !account.isEmpty, !service.isEmpty, !accessGroup.isEmpty else {
            throw DeviceIntegrityError.invalidKeychainConfiguration
        }
        self.keychainAccount = account
        self.keychainService = service
        self.accessGroup = accessGroup
        self.backend = backend
        self.clock = clock
    }

    func prepareKey() async throws -> String {
        guard DCAppAttestService.shared.isSupported else {
            throw DeviceIntegrityError.deviceCheckUnsupported
        }
        if let registration { return try await registration.value }
        let task = Task {
            defer { self.registration = nil }
            let record = try await self.loadOrCreateKeyRecord()
            if record.state != .attested { try await self.attestKey(record) }
            return record.keyId
        }
        registration = task
        return try await task.value
    }

    private var identityQuery: [String: Any] {
        [
            kSecClass as String: kSecClassGenericPassword,
            kSecAttrService as String: keychainService,
            kSecAttrAccount as String: keychainAccount,
            kSecAttrAccessGroup as String: accessGroup,
            kSecAttrSynchronizable as String: false,
            kSecUseDataProtectionKeychain as String: true
        ]
    }

    private func loadOrCreateKeyRecord() async throws -> AppAttestKeyRecord {
        if let record = try loadKeyRecord() { return record }
        let keyId = try await DCAppAttestService.shared.generateKey()
        return try addKeyRecord(AppAttestKeyRecord(keyId: keyId, state: .pending))
    }

    private func loadKeyRecord() throws -> AppAttestKeyRecord? {
        var query = identityQuery
        query[kSecReturnData as String] = true
        query[kSecMatchLimit as String] = kSecMatchLimitOne
        var result: CFTypeRef?
        let status = SecItemCopyMatching(query as CFDictionary, &result)
        if status == errSecItemNotFound { return nil }
        guard status == errSecSuccess else { throw mapKeychainFailure(status) }
        guard let data = result as? Data else { throw DeviceIntegrityError.malformedStoredKey }
        let record: AppAttestKeyRecord
        do {
            record = try JSONDecoder().decode(AppAttestKeyRecord.self, from: data)
        } catch {
            throw DeviceIntegrityError.malformedStoredKey
        }
        guard !record.keyId.isEmpty else { throw DeviceIntegrityError.malformedStoredKey }
        return record
    }

    private func addKeyRecord(_ record: AppAttestKeyRecord) throws -> AppAttestKeyRecord {
        var attributes = identityQuery
        attributes[kSecValueData as String] = try JSONEncoder().encode(record)
        attributes[kSecAttrAccessible as String] = kSecAttrAccessibleAfterFirstUnlockThisDeviceOnly
        let status = SecItemAdd(attributes as CFDictionary, nil)
        if status == errSecSuccess { return record }
        if status == errSecDuplicateItem {
            guard let existing = try loadKeyRecord() else {
                throw DeviceIntegrityError.keychainError(errSecItemNotFound)
            }
            return existing
        }
        throw mapKeychainFailure(status)
    }

    private func mapKeychainFailure(_ status: OSStatus) -> DeviceIntegrityError {
        status == errSecInteractionNotAllowed ? .keychainLocked : .keychainError(status)
    }
}
```

## App Attest Attestation Flow

The backend below is an app-defined contract. Authenticate the account
over HTTPS. Bind each random, single-use challenge to that account, key
and operation. Check existing registration before issuing a challenge.
After an uncertain response, return the server's stored decision or
throw while reconciliation is pending. Treat transport errors, an
expired session and malformed responses as inconclusive.

### Client-Side Attestation

```swift
import CryptoKit

nonisolated enum RegistrationStatus: Sendable {
    case accepted
    case rejected
    case challenge(Data)
}

nonisolated enum Verification: Sendable { case accepted, rejected }

nonisolated protocol AttestationBackend: Sendable {
    func registrationStatus(keyId: String) async throws -> RegistrationStatus
    func verify(keyId: String, attestation: Data, challenge: Data) async throws -> Verification
    func assertionChallenge(keyId: String) async throws -> Data
}

extension AppAttestManager {
    private func attestKey(_ record: AppAttestKeyRecord) async throws {
        let keyId = record.keyId
        let verdict: Verification
        switch try await backend.registrationStatus(keyId: keyId) {
        case .accepted:
            verdict = .accepted
        case .rejected:
            verdict = .rejected
        case .challenge(let challenge):
            guard record.state == .pending, challenge.count >= 16 else {
                throw DeviceIntegrityError.attestationVerificationUncertain
            }
            let proof = try await attestKeyWithRetry(keyId: keyId, challenge: challenge)
            try setState(.submitted, matching: keyId)
            verdict = try await backend.verify(keyId: keyId, attestation: proof, challenge: challenge)
        }

        switch verdict {
        case .accepted:
            try setState(.attested, matching: keyId)
        case .rejected:
            try discardKey(matching: keyId)
            throw DeviceIntegrityError.attestationRejected
        }
    }
}
```

If persisting `.submitted` fails after Apple returns the proof, keep the
proof in memory for recovery where possible. Reconcile an interrupted
registration with the server before retrying. Never attest a known
submitted key twice.

### Server-Side Attestation Verification

The server must verify the attestation before the client treats `keyId` as usable,
then store the verified public key and receipt. Load
[Server-Side Attestation Verification](references/device-integrity-patterns.md#server-side-attestation-verification)
for the certificate, App ID, environment, counter, credential, and nonce checks.

## App Attest Assertion Flow

After attestation, use assertions to sign sensitive requests. Each assertion
proves the request came from the attested app instance and includes a
server-issued, one-time challenge to prevent replay.

### Client-Side Assertion

Only an accepted record can produce an assertion. This example fixes
the method and endpoint. For a variable route, include any query,
resource identifier and other authorization-relevant inputs in the
signed data. Verify the exact encoded bytes on the server.

```swift
import CryptoKit
import DeviceCheck
import Foundation

nonisolated struct AppAttestClientData: Encodable, Sendable {
    let challenge: Data
    let method: String
    let path: String
    let bodySHA256: Data
}

nonisolated struct DownloadProof: Sendable {
    let keyId: String
    let clientData: Data
    let assertion: Data
}

extension AppAttestManager {
    func downloadProof(body: Data) async throws -> DownloadProof {
        let keyId = try await prepareKey()
        let challenge = try await backend.assertionChallenge(keyId: keyId)
        guard challenge.count >= 16 else { throw DeviceIntegrityError.serverVerificationFailed }
        let clientData = try JSONEncoder().encode(AppAttestClientData(
            challenge: challenge, method: "POST", path: "/premium/download",
            bodySHA256: Data(SHA256.hash(data: body))
        ))
        let assertion = try await DCAppAttestService.shared.generateAssertion(
            keyId, clientDataHash: Data(SHA256.hash(data: clientData))
        )
        return DownloadProof(keyId: keyId, clientData: clientData, assertion: assertion)
    }
}
```

### Using Assertions in Network Requests

Send the same body to the authenticated `POST /premium/download`
endpoint on the trusted origin. Include the key identifier, assertion
and original client data, using Base64 where the transport requires
text. Keep the request inside the signed-in account's session. Reject
redirects to other origins and unexpected paths.

### Server-Side Assertion Verification

The server must verify each assertion's signature, RP ID, counter, one-time
challenge, and request binding before authorizing the request. Load
[Server-Side Assertion Verification](references/device-integrity-patterns.md#server-side-assertion-verification)
for the complete algorithm.

## Server Verification Guidance

See [references/device-integrity-patterns.md](references/device-integrity-patterns.md) for full server architecture guidance including attestation vs. assertion comparison, recommended endpoint design, and risk assessment.

### Security Boundaries

Verify the app instance with App Attest, then authenticate the user and
authorize the operation on the server. Keep transport and session protection.
A valid assertion cannot establish that the person is acting freely. On iOS 27+,
use `trustinsights` to assess possible coaching during sensitive transactions.
Keep the same baseline controls if that signal is unavailable or denied.

## Error Handling

For `attestKey`, retry only `.serverUnavailable` with the **same key
and client data hash**. Discard the matching identifier after other
Apple attestation errors. A canceled caller or a failure from your own
server requires separate handling. See [retry and recovery](references/device-integrity-patterns.md#retry-strategy).

`.invalidKey` can mean repeated attestation, an assertion with an
unattested key or service rejection. Diagnose the operation that failed.
Check support before key creation and correct malformed input before
attempting another registration.

## Common Patterns

### Environment Entitlement

Set the App Attest environment in your entitlements file. Use `development`
during testing and `production` for App Store builds. Load
[Environment Entitlement](references/device-integrity-patterns.md#environment-entitlement)
for the XML, default sandbox behavior, distribution behavior, and extension limits.

See [references/device-integrity-patterns.md](references/device-integrity-patterns.md) for the full integration manager pattern, gradual rollout guidance, and error type definition.

## Common Mistakes

1. **Generating a new key on every launch.** Generate once per user account on a device, persist the `keyId`, and keep key counts low.
2. **Reusing `DCDevice` tokens.** Treat generated tokens as single-use. Generate a new token for each server operation.
3. **Skipping the fallback for unsupported devices or extensions.** Not all devices and extension types support App Attest. Use `DCDevice` tokens or other risk assessment as fallback.
4. **Trusting attestation client-side.** All verification must happen on your server.
5. **Signing only the raw request body.** Assertion client data must include a one-time server challenge and enough request context for the server to bind the assertion to the request.
6. **Verifying the wrong attestation nonce.** Compare the certificate extension with `SHA256(authData || SHA256(challenge))`, not `SHA256(challenge)` alone.
7. **Not implementing replay protection.** The server must validate one-time challenges and track the assertion counter.
8. **Mixing development and production environments.** Sandbox keys and receipts do not work in production, and production keys and receipts do not work in sandbox.
9. **Repeating attestation after a lost server response.** Reconcile the submitted key before taking further action.

## Review Checklist

- [ ] `DCDevice` tokens generated per server operation and never cached for reuse
- [ ] `DCAppAttestService.isSupported` checked before use; unsupported devices and extension types have a fallback
- [ ] One manager and one local record per account and device, with add-only key creation and duplicate reload
- [ ] Pending keys stay blocked from assertions until confirmed server acceptance and remain stored across uncertain HTTP or transport responses for backend reconciliation
- [ ] Server validates attestation certificate chain, App ID hash, environment `aaguid`, credential ID, and nonce `SHA256(authData || SHA256(challenge))`
- [ ] Assertions include one-time challenge plus request context; server verifies signature, RP ID, counter, challenge, and request binding
- [ ] Protected endpoints still enforce normal user authentication and entitlement authorization after App Attest passes
- [ ] Only `.serverUnavailable` retries `attestKey` with the original key and hash. Other Apple attestation errors discard that key.
- [ ] App Attest environment entitlement and sandbox/production server routing are consistent
- [ ] Gradual rollout considered; feature flag in place for enabling/disabling

## References

- [Verify attestations and assertions on the server and recover from rejected keys](references/device-integrity-patterns.md)
- [DeviceCheck framework](https://sosumi.ai/documentation/devicecheck)
- [DCDevice](https://sosumi.ai/documentation/devicecheck/dcdevice)
- [DCAppAttestService](https://sosumi.ai/documentation/devicecheck/dcappattestservice)
- [Establishing your app's integrity](https://sosumi.ai/documentation/devicecheck/establishing-your-app-s-integrity)
- [Validating apps that connect to your server](https://sosumi.ai/documentation/devicecheck/validating-apps-that-connect-to-your-server)
- [Attestation Object Validation Guide](https://sosumi.ai/documentation/devicecheck/attestation-object-validation-guide)
- [App Attest Environment](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.devicecheck.appattest-environment)
