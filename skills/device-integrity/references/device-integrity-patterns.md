# Device Integrity Extended Patterns

Overflow reference for the `device-integrity` skill. Contains server verification details, advanced error handling, and integration patterns.

## Contents

- [DeviceCheck Server Endpoints](#devicecheck-server-endpoints)
- [Server-Side Attestation Verification](#server-side-attestation-verification)
- [Server-Side Assertion Verification](#server-side-assertion-verification)
- [Server Architecture](#server-architecture)
- [Error Handling](#error-handling)
- [Retry Strategy](#retry-strategy)
- [Handling Rejected Keys](#handling-rejected-keys)
- [Full Integration Manager](#full-integration-manager)
- [Gradual Rollout](#gradual-rollout)
- [Environment Entitlement](#environment-entitlement)

## DeviceCheck Server Endpoints

The server authenticates with a DeviceCheck private key from the Apple
Developer portal and signs a JWT for each request:

| Endpoint | Purpose |
|---|---|
| `https://api.devicecheck.apple.com/v1/query_two_bits` | Read the two bits for a device |
| `https://api.devicecheck.apple.com/v1/update_two_bits` | Set the two bits for a device |
| `https://api.devicecheck.apple.com/v1/validate_device_token` | Validate a token without reading bits |

Use `https://api.development.devicecheck.apple.com` only while testing and
`https://api.devicecheck.apple.com` in production.

## Server-Side Attestation Verification

Your server must:
1. Verify the attestation object is a valid CBOR-encoded structure.
2. Extract the certificate chain and validate it against Apple's App Attest root CA.
3. Compute `clientDataHash = SHA256(challenge)`, append it to the decoded
   `authData`, then compute `nonce = SHA256(authData || clientDataHash)`.
4. Extract the credential certificate extension with OID
   `1.2.840.113635.100.8.2` and verify its octet string equals `nonce`.
5. Compare SHA-256 of the credential public key in X9.62 uncompressed
   point format with the decoded key identifier.
6. Check `RP ID` against `SHA256(appIDPrefix + "." + bundleID)`. Read the
   actual App ID prefix. It usually equals the team ID.
7. Require counter zero and a `credentialId` equal to the decoded key
   identifier. For `aaguid` expect `appattestdevelop` in development or
   `appattest` followed by seven zero bytes in production.
8. Store the verified public key and receipt for future assertion verification.
9. Mark the challenge consumed only after every verification step succeeds,
   ideally in the same transaction that stores the key state.

See [Validating apps that connect to your server](https://sosumi.ai/documentation/devicecheck/validating-apps-that-connect-to-your-server) for the full server verification algorithm.

## Server-Side Assertion Verification

Your server must:
1. Decode the assertion (CBOR).
2. Recompute `clientDataHash = SHA256(clientData)`, where `clientData`
   includes a one-time server challenge and request context.
3. Verify the signature using the stored public key over
   `SHA256(authenticatorData || clientDataHash)`.
4. Verify the `RP ID` hash and the counter (greater than the stored counter, or
   greater than `0` for the first assertion).
5. Confirm the embedded challenge matches the issued challenge and the request
   context binds the assertion to the received request.
6. Mark the challenge consumed and update the stored counter only after every
   verification step succeeds, ideally atomically.

## Server Architecture

### Attestation vs. Assertion

| Phase | When | What It Proves | Frequency |
|-------|------|---------------|-----------|
| **Attestation** | After key generation | The key lives on a genuine Apple device running a legitimate instance of your app | Once per key |
| **Assertion** | With each sensitive request | The request came from the attested app instance | Per request |

### Recommended Server Architecture

1. **Challenge endpoint** -- generate a random nonce with at least 16 bytes of entropy, store it server-side with a short TTL (e.g., 5 minutes), purpose, and expected request/key context.
2. **Attestation verification endpoint** -- validate the attestation object, store the public key and receipt keyed by `keyId`.
3. **Assertion verification middleware** -- verify assertions on sensitive endpoints (purchases, account changes).

Reject expired, missing, mismatched, or already-consumed challenges. Consume a
challenge only after the corresponding attestation or assertion is fully
verified; consuming on receipt can block safe retries after transient failures.

### Risk Assessment

Combine App Attest with [fraud risk assessment](https://sosumi.ai/documentation/devicecheck/assessing-fraud-risk) for defense in depth. App Attest alone does not guarantee the user is not abusing the app -- it confirms the app is genuine.

App Attest is not a user authentication, session, entitlement, TLS, certificate
pinning, or subscription validation system. Keep those controls in the
appropriate authentication, networking, or broader security layer, and require
them in addition to App Attest on protected endpoints.

## Error Handling

### DCError Codes

For [`attestKey(_:clientDataHash:completionHandler:)`](https://sosumi.ai/documentation/devicecheck/dcappattestservice/attestkey(_:clientdatahash:completionhandler:)),
only `DCError.serverUnavailable` retries later with the same `keyId` and
`clientDataHash`. Every other Apple attestation error requires discarding that
`keyId` and generating a new key before retrying.

Check support up front. If App Attest is unavailable, apply the server's
fallback policy. A failed assertion needs its own diagnosis. Avoid
applying the key-discard rule for Apple attestation errors to a canceled
wait, a backend timeout or a failed assertion.

## Retry Strategy

Keep the same server challenge valid for the retry window. On exhaustion,
retain the pending record and coordinate resumption of that challenge
with the server. Stop if the challenge has expired. Resolve the key's
status with the backend before restarting.

```swift
import CryptoKit
import DeviceCheck
import Foundation

extension AppAttestManager {
    private func attestKeyWithRetry(keyId: String, challenge: Data) async throws -> Data {
        let hash = Data(SHA256.hash(data: challenge))
        for attempt in 0..<3 {
            try Task.checkCancellation()
            do {
                return try await DCAppAttestService.shared.attestKey(keyId, clientDataHash: hash)
            } catch let error as DCError where error.code == .serverUnavailable {
                guard attempt < 2 else { throw error }
                try await clock.sleep(for: .seconds(1 << attempt))
            } catch is CancellationError {
                throw CancellationError()
            } catch {
                try discardKey(matching: keyId)
                throw error
            }
        }
        throw DeviceIntegrityError.attestationFailed
    }
}
```

## Handling Rejected Keys

A key can be invalid after repeated attestation, use before attestation
or rejection by the service. For an assertion failure, reconcile with
the server before calling `handleRejectedKey`. On definitive rejection,
remove only the matching local record. The next `prepareKey()` performs
a fresh registration. These reads and writes require one writer across
all processes. The Keychain does not make separate calls transactional.

```swift
import Foundation
import Security

extension AppAttestManager {
    private func setState(_ state: AppAttestKeyRecord.State, matching keyId: String) throws {
        guard try loadKeyRecord()?.keyId == keyId else {
            throw DeviceIntegrityError.keyChanged
        }
        let record = AppAttestKeyRecord(keyId: keyId, state: state)
        let data = try JSONEncoder().encode(record)
        let update = [kSecValueData as String: data]
        let status = SecItemUpdate(identityQuery as CFDictionary, update as CFDictionary)
        guard status == errSecSuccess else { throw mapKeychainFailure(status) }
    }

    private func discardKey(matching keyId: String) throws {
        guard try loadKeyRecord()?.keyId == keyId else { throw DeviceIntegrityError.keyChanged }
        let status = SecItemDelete(identityQuery as CFDictionary)
        guard status == errSecSuccess || status == errSecItemNotFound else {
            throw mapKeychainFailure(status)
        }
    }

    func handleRejectedKey(matching keyId: String) throws {
        guard registration == nil else { throw DeviceIntegrityError.registrationInProgress }
        try discardKey(matching: keyId)
    }
}
```

## Full Integration Manager

1. Check service and extension support before registration.
2. Share one `AppAttestManager` per account on a device. Keep the identifier
   in a location accessible to the full app when handing off from an App Clip.
3. Call `prepareKey()` to join a registration already in progress or load a
   previously verified key. Keep pending and submitted keys across outages.
4. Use `downloadProof(body:)` for sensitive downloads. Verify the exact
   body hash, request context, challenge and counter with the stored key.
5. Discard work for an account after sign-out. Never reuse its manager for
   a different user.

## Gradual Rollout

Apple recommends a gradual rollout. Gate App Attest behind a remote feature
flag and fall back to `DCDevice` tokens on unsupported devices. For large apps,
ramp production adoption gradually and be prepared to reduce attestation traffic
if `.serverUnavailable` or rate-limit behavior increases during rollout.

## Environment Entitlement

Set the App Attest environment in your entitlements file. Use `development`
during testing and `production` for App Store builds:

```xml
<key>com.apple.developer.devicecheck.appattest-environment</key>
<string>production</string>
```

When the entitlement is omitted during development, the app uses the App Attest
sandbox by default. After distribution through TestFlight, the App Store, or the
Apple Developer Enterprise Program, the app ignores the entitlement value and
uses production. Sandbox keys and receipts do not work in production, and
production keys and receipts do not work in sandbox.

If an App Clip or extension uses App Attest, configure the capability for that
target too. App Attest is supported only in Action, extensible SSO, and watchOS
extensions; other extension types are unsupported even if `isSupported` returns
`true`.

### Error Type

```swift
import Security

nonisolated enum DeviceIntegrityError: Error, Sendable {
    case deviceCheckUnsupported
    case invalidKeychainConfiguration
    case keyChanged
    case registrationInProgress
    case attestationFailed
    case attestationRejected
    case attestationVerificationUncertain
    case serverVerificationFailed
    case keychainLocked
    case malformedStoredKey
    case keychainError(OSStatus)
}
```

## Apple Documentation Links

- [DeviceCheck framework](https://sosumi.ai/documentation/devicecheck)
- [DCDevice](https://sosumi.ai/documentation/devicecheck/dcdevice)
- [DCAppAttestService](https://sosumi.ai/documentation/devicecheck/dcappattestservice)
- [Establishing your app's integrity](https://sosumi.ai/documentation/devicecheck/establishing-your-app-s-integrity)
- [Validating apps that connect to your server](https://sosumi.ai/documentation/devicecheck/validating-apps-that-connect-to-your-server)
- [Assessing fraud risk](https://sosumi.ai/documentation/devicecheck/assessing-fraud-risk)
- [Preparing to use the app attest service](https://sosumi.ai/documentation/devicecheck/preparing-to-use-the-app-attest-service)
- [Attestation Object Validation Guide](https://sosumi.ai/documentation/devicecheck/attestation-object-validation-guide)
- [App Attest Environment](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.devicecheck.appattest-environment)
