# Certificate Trust Evaluation & Pinning

> **Scope**: SecCertificate, SecTrust evaluation, SecIdentity, certificate pinning strategies (leaf / intermediate CA / SPKI hash / NSPinnedDomains), custom trust policies, client certificate authentication (mTLS), ATS interaction, and operational pin management. iOS 12+ / macOS 10.14+ baseline, with current-platform notes where relevant.
>
> **Out of scope**: Network-layer encryption beyond TLS certificate handling, server-side certificate management, App Transport Security as a standalone topic (covered briefly where it intersects pinning).

---

## Contents

- [Core Security Types](#core-security-types)
- [Trust Evaluation APIs](#trust-evaluation-apis)
  - [SecTrustEvaluateAsyncWithError — recommended async API (iOS 13+)](#sectrustevaluateasyncwitherror--recommended-async-api-ios-13)
  - [SecTrustEvaluateWithError — synchronous, still current (iOS 12+)](#sectrustevaluatewitherror--synchronous-still-current-ios-12)
  - [SecTrustEvaluate — deprecated since iOS 13](#sectrustevaluate--deprecated-since-ios-13)
  - [SecTrustResultType reference](#sectrustresulttype-reference)
- [Custom Trust Policy Configuration](#custom-trust-policy-configuration)
- [Four Pinning Strategies](#four-pinning-strategies)
  - [Leaf certificate pinning — breaks on every renewal](#leaf-certificate-pinning--breaks-on-every-renewal)
  - [Intermediate CA pinning](#intermediate-ca-pinning)
  - [SPKI hash pinning — survives renewal with same key pair](#spki-hash-pinning--survives-renewal-with-same-key-pair)
  - [NSPinnedDomains — declarative pinning, zero code (iOS 14+)](#nspinneddomains--declarative-pinning-zero-code-ios-14)
  - [Pinning Strategy Decision Matrix](#pinning-strategy-decision-matrix)
- [SecCertificate and SecIdentity](#seccertificate-and-secidentity)
  - [Creating certificates from DER data](#creating-certificates-from-der-data)
  - [Importing PKCS#12 for client certificate authentication](#importing-pkcs12-for-client-certificate-authentication)
  - [Client certificate authentication in URLSession](#client-certificate-authentication-in-urlsession)
  - [Certificate chain inspection (backward-compatible)](#certificate-chain-inspection-backward-compatible)
- [Anti-Patterns AI Code Generators Produce](#anti-patterns-ai-code-generators-produce)
- [Backup Pins, Rotation, and Graceful Degradation](#backup-pins-rotation-and-graceful-degradation)
- [ATS Interaction Points](#ats-interaction-points)
- [API Deprecation Timeline](#api-deprecation-timeline)
- [Thread Safety and Performance](#thread-safety-and-performance)
- [CI/CD Guardrails](#cicd-guardrails)
- [Cross-References](#cross-references)
- [WWDC and Reference Citations](#wwdc-and-reference-citations)
- [Summary Checklist](#summary-checklist)

## Core Security Types

| Type             | Purpose                                                           | Key Operations                                                                                                                  |
| ---------------- | ----------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `SecCertificate` | X.509 certificate (DER-encoded)                                   | `SecCertificateCreateWithData`, `SecCertificateCopyKey` (iOS 12+), `SecCertificateCopyData`, `SecCertificateCopySubjectSummary` |
| `SecTrust`       | Trust evaluation context for a certificate chain against policies | `SecTrustCreateWithCertificates`, `SecTrustEvaluateWithError` (iOS 12+), `SecTrustEvaluateAsyncWithError` (iOS 13+)             |
| `SecIdentity`    | Private key + certificate pair for client authentication          | Extracted via `SecPKCS12Import`; used with `URLCredential(identity:certificates:persistence:)`                                  |
| `SecPolicy`      | Validation policy (SSL hostname check, revocation)                | `SecPolicyCreateSSL`, `SecPolicyCreateRevocation`                                                                               |

---

## Trust Evaluation APIs

Three trust evaluation functions exist. Only two are current.

### SecTrustEvaluateAsyncWithError — recommended async API (iOS 13+)

Call [`SecTrustEvaluateAsyncWithError`](https://sosumi.ai/documentation/security/sectrustevaluateasyncwitherror(_:_:_:))
from the same dispatch queue you pass to it. On `errSecSuccess` the
callback runs exactly once, potentially before the function returns.
Any other status means the callback will never run. Resume the
continuation from that status path or from the callback.

On iOS 17+ and macOS 14+, a `DispatchSerialQueue` can run the actor.
Transfer a distinct trust object with `sending` and leave the evaluation
on that queue.

```swift
import Dispatch
import Foundation
import Security

enum TrustEvaluationError: Error, Sendable {
    case untrusted
    case evaluationFailed(OSStatus)
}

actor TrustEvaluator {
    private let queue: DispatchSerialQueue

    nonisolated var unownedExecutor: UnownedSerialExecutor {
        queue.asUnownedSerialExecutor()
    }

    init(label: String = "com.example.trust-evaluator") {
        self.queue = DispatchSerialQueue(label: label, qos: .userInitiated)
    }

    func evaluate(_ trust: sending SecTrust) async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, any Error>) in
            let status = SecTrustEvaluateAsyncWithError(trust, queue) { _, trusted, error in
                if trusted {
                    continuation.resume()
                } else if let error {
                    continuation.resume(throwing: error)
                } else {
                    continuation.resume(throwing: TrustEvaluationError.untrusted)
                }
            }
            if status != errSecSuccess {
                continuation.resume(throwing: TrustEvaluationError.evaluationFailed(status))
            }
        }
    }
}
```

### SecTrustEvaluateWithError — synchronous, still current (iOS 12+)

[`SecTrustEvaluateWithError`](https://sosumi.ai/documentation/security/sectrustevaluatewitherror(_:_:))
can block on network access. Keep it off the main thread. For URLSession,
check the configured delegate queue before doing synchronous evaluation.

### SecTrustEvaluate — deprecated since iOS 13

```swift
// ❌ DEPRECATED: Returns opaque SecTrustResultType without error context
func SecTrustEvaluate(_ trust: SecTrust,
                      _ result: UnsafeMutablePointer<SecTrustResultType>) -> OSStatus
```

Returns a `SecTrustResultType` enum requiring manual interpretation. Replaced by `SecTrustEvaluateWithError`. **AI generators frequently produce this pattern — reject on sight.**

### SecTrustResultType reference

For code that must inspect results after evaluation via `SecTrustGetTrustResult`:

| Result                     | Meaning                                      | Action                            |
| -------------------------- | -------------------------------------------- | --------------------------------- |
| `.unspecified`             | Chain validates to implicitly trusted anchor | **Proceed** — most common success |
| `.proceed`                 | User explicitly chose to trust this cert     | **Proceed**                       |
| `.deny`                    | User explicitly marked cert as untrusted     | **Reject** — never override       |
| `.recoverableTrustFailure` | Failed but recovery possible                 | Inspect, possibly reconfigure     |
| `.fatalTrustFailure`       | Fundamental certificate defect               | **Reject**                        |
| `.otherError`              | Non-trust error (revoked, OS error)          | **Reject**                        |
| `.invalid`                 | No evaluation performed yet                  | Call evaluation first             |

Modern `SecTrustEvaluateWithError` collapses this to a Boolean. Treat only `.unspecified` and `.proceed` as success.

---

## Custom Trust Policy Configuration

Prefer the trust policy URLSession supplies. For an independent check,
build a server SSL policy with the expected hostname. A custom anchor
changes the set of issuers the app accepts. Specify whether system anchors
should also qualify. Check every setup status before evaluating.

```swift
func makeServerTrust(
    chain: [SecCertificate],
    host: String,
    anchors: [SecCertificate],
    includeSystemAnchors: Bool
) throws -> SecTrust {
    guard !host.isEmpty, !chain.isEmpty, !anchors.isEmpty else {
        throw TrustEvaluationError.evaluationFailed(errSecParam)
    }
    let policy = SecPolicyCreateSSL(true, host as CFString)
    var result: SecTrust?
    let created = SecTrustCreateWithCertificates(chain as CFArray, policy, &result)
    guard created == errSecSuccess else { throw TrustEvaluationError.evaluationFailed(created) }
    guard let trust = result else { throw TrustEvaluationError.untrusted }
    let added = SecTrustSetAnchorCertificates(trust, anchors as CFArray)
    guard added == errSecSuccess else { throw TrustEvaluationError.evaluationFailed(added) }
    let scoped = SecTrustSetAnchorCertificatesOnly(trust, !includeSystemAnchors)
    guard scoped == errSecSuccess else { throw TrustEvaluationError.evaluationFailed(scoped) }
    return trust
}
```

[`SecTrustSetAnchorCertificatesOnly`](https://sosumi.ai/documentation/security/sectrustsetanchorcertificatesonly(_:_:))
takes `true` for a private hierarchy only and `false` to also allow
built-in roots. Choose the policy for the specific host.

## Four Pinning Strategies

Most apps should rely on default system TLS trust, which combines App Transport Security, Certificate Transparency, and Apple's revocation infrastructure without pin-lockout risk. When your threat model requires opt-in pinning, prefer declarative [`NSPinnedDomains`](https://sosumi.ai/documentation/bundleresources/information-property-list/nsapptransportsecurity/nspinneddomains) before introducing custom delegate logic.

### Leaf certificate pinning — breaks on every renewal

Matching the exact leaf certificate bytes breaks when a renewal changes
the serial number or validity period, even with the same key. Avoid this
strategy unless you control the entire certificate lifecycle and have a
tested recovery path.

### Intermediate CA pinning

Configure `NSPinnedCAIdentities` to allow chains containing an expected CA
public key. A renewed leaf can still pass. The hostname and system trust
checks continue to apply. Test a backup pin before rotating issuers.

### SPKI hash pinning — survives renewal with same key pair

Hashing the DER-encoded `SubjectPublicKeyInfo` (SPKI) structure lets a server renew its leaf certificate without breaking pins whenever the key pair stays unchanged. Prefer [`NSPinnedDomains`](https://sosumi.ai/documentation/bundleresources/information-property-list/nsapptransportsecurity/nspinneddomains) whenever static `Info.plist` pins fit your release cycle, because the OS handles full TLS trust evaluation and SPKI extraction directly.

Avoid hand-coding ASN.1 header byte arrays around raw key bytes from `SecKeyCopyExternalRepresentation`. That API returns raw PKCS#1 (RSA) or ANSI X9.63 (EC) key material without the DER `SubjectPublicKeyInfo` wrapper, and fixed byte prefixes break across key algorithms, elliptic curves, key sizes, and non-default RSA exponents.

When dynamic pin sets or custom operational requirements make programmatic SPKI pinning unavoidable, enforce four defensive controls.

- **Use a vetted SPKI source.** Read the DER-encoded X.509 certificate with `SecCertificateCopyData`, extract its `SubjectPublicKeyInfo` DER bytes using a maintained ASN.1 and X.509 parser such as `swift-certificates`, then hash those bytes with `CryptoKit.SHA256` and Base64-encode the digest.
- **Run normal system trust first.** Evaluate `serverTrust` through `SecTrustEvaluateWithError` (only on a non-main queue) or `SecTrustEvaluateAsyncWithError` before comparing pins and reject any chain that fails normal validation.
- **Verify the hostname.** Confirm `challenge.protectionSpace.host` matches the intended pinned domain before applying pin checks, and return `.performDefaultHandling` for unrelated hosts so normal system trust stays intact.
- **Plan for rotation.** Ship at least two pins (a primary pin plus a backup pin from an independent key pair or CA), verify key and certificate rotation in staging before shipping, and never offer a user bypass when pin matching fails.

Generate expected Base64 SHA-256 SPKI hashes from a PEM certificate file with OpenSSL.

```bash
openssl x509 -in cert.pem -noout -pubkey | \
  openssl pkey -pubin -outform der | \
  openssl dgst -sha256 -binary | openssl enc -base64
```

### NSPinnedDomains — declarative pinning, zero code (iOS 14+)

Apple's documented declarative pinning mechanism ([`NSPinnedDomains`](https://sosumi.ai/documentation/bundleresources/information-property-list/nsapptransportsecurity/nspinneddomains)), available on iOS 14+, iPadOS 14+, macOS 11+, and visionOS 1+. Enforced automatically by `URLSession` via ATS using SPKI hashes while preserving normal ATS and system anchor-trust checks.

```xml
<!-- ✅ CORRECT: CA identity pinning with backup pin via NSPinnedDomains -->
<key>NSAppTransportSecurity</key>
<dict>
    <key>NSPinnedDomains</key>
    <dict>
        <key>api.example.com</key>
        <dict>
            <key>NSIncludesSubdomains</key>
            <true/>
            <key>NSPinnedCAIdentities</key>
            <array>
                <dict>
                    <key>SPKI-SHA256-BASE64</key>
                    <string>PrimaryCA_SPKI_Hash_Base64==</string>
                </dict>
                <dict>
                    <!-- Backup CA from a different provider -->
                    <key>SPKI-SHA256-BASE64</key>
                    <string>BackupCA_SPKI_Hash_Base64==</string>
                </dict>
            </array>
        </dict>
    </dict>
</dict>
```

Each pinned domain dictionary supports three keys.

- **`NSPinnedCAIdentities`** — matches any CA or sub-CA certificate in the chain (logical OR within the array)
- **`NSPinnedLeafIdentities`** — matches the leaf certificate only (logical OR within the array)
- **`NSIncludesSubdomains`** — extends the pinning configuration to subdomains of the given domain when `true`

If **both** `NSPinnedCAIdentities` and `NSPinnedLeafIdentities` are specified, ATS requires a match in **each** category (AND between categories, OR within each). Pinning leaves all other ATS and system trust requirements unchanged.

`NSPinnedDomains` applies to `URLSession` and `WKWebView` (iOS 16+) and does not apply to `SFSafariViewController`. Pins live in `Info.plist`, so rotating them requires an app update unless a backup pin is already shipped.

### Pinning Strategy Decision Matrix

| Strategy             | Resilience                         | Specificity                      | Update Frequency     | Best For                                       |
| -------------------- | ---------------------------------- | -------------------------------- | -------------------- | ---------------------------------------------- |
| Default system trust | Survives all standard renewals     | System trust + ATS + CT          | Automatic via OS     | **Default choice for most apps**               |
| `NSPinnedDomains`    | Survives renewal with same key/CA  | High — SPKI-based, OS-enforced   | Only on key rotation | **Default choice for opt-in pinning**          |
| Intermediate CA      | Depends on CA key lifetime | Medium — all certs from CA    | Rarely               | Single-CA-provider apps using declarative pins |
| SPKI hash (code)     | Survives renewal with same key     | High — vetted X.509 SPKI parser  | Only on key rotation | Dynamic pinsets when `Info.plist` pins cannot fit |
| Leaf certificate     | Breaks on renewal           | Highest — exact cert match       | Every renewal        | Avoid in production                            |

---

## SecCertificate and SecIdentity

### Creating certificates from DER data

```swift
func certificate(fromDER bytes: Data) throws -> SecCertificate {
    guard let certificate = SecCertificateCreateWithData(nil, bytes as CFData) else {
        throw CocoaError(.fileReadCorruptFile)
    }
    return certificate
}
```

Supply DER bytes. Decode a PEM certificate’s Base64 body first.

### Importing PKCS#12 for client certificate authentication

[`SecPKCS12Import`](https://sosumi.ai/documentation/security/secpkcs12import(_:_:_:))
returns one dictionary per certificate or identity. Pass the password via
`kSecImportExportPassphrase`. Handle `errSecAuthFailed`, `errSecDecode`
and other failures before inspecting the results. Select the intended
identity, even if the first dictionary only contains a certificate. Refuse
missing or ambiguous identities and verify the value with
`SecIdentityGetTypeID()` before treating it as a `SecIdentity`.

Result dictionary keys from `SecPKCS12Import`:

- **`kSecImportItemIdentity`** (`SecIdentity`) — private key + certificate pair
- **`kSecImportItemCertChain`** (`[SecCertificate]`) — full certificate chain
- **`kSecImportItemTrust`** (`SecTrust`) — pre-configured trust object
- **`kSecImportItemKeyID`** (`Data`) — typically SHA-1 hash of public key

**Never bundle passwords with your app.** Prompt the user or read from the Keychain.

### Client certificate authentication in URLSession

Store a `Sendable` [`URLCredential`](https://sosumi.ai/documentation/foundation/urlcredential/init(identity:certificates:persistence:)) created with `.forSession` persistence and pass `nil` for `intermediateCertificates` unless the server requires client intermediates. Scope the client identity strictly to the intended HTTPS host and port, cancel after a prior client-auth failure so errors surface cleanly, and return `.performDefaultHandling` for `NSURLAuthenticationMethodServerTrust` so `URLSession` enforces default system trust (including ATS and `NSPinnedDomains`) and preserves standard `URLError` TLS failures.

```swift
import Foundation
import Security

nonisolated final class MutualTLSDelegate: NSObject, URLSessionDelegate, Sendable {
    private let expectedHost: String
    private let expectedPort: Int
    private let clientCredential: URLCredential

    init(
        expectedHost: String,
        expectedPort: Int = 443,
        clientCredential: URLCredential
    ) {
        self.expectedHost = expectedHost.lowercased()
        self.expectedPort = expectedPort
        self.clientCredential = clientCredential
    }

    convenience init(
        expectedHost: String,
        expectedPort: Int = 443,
        identity: SecIdentity,
        intermediateCertificates: [SecCertificate]? = nil
    ) {
        let credential = URLCredential(
            identity: identity,
            certificates: intermediateCertificates,
            persistence: .forSession
        )
        self.init(
            expectedHost: expectedHost,
            expectedPort: expectedPort,
            clientCredential: credential
        )
    }

    func urlSession(
        _ session: URLSession,
        didReceive challenge: URLAuthenticationChallenge,
        completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void
    ) {
        let space = challenge.protectionSpace

        guard space.authenticationMethod == NSURLAuthenticationMethodClientCertificate else {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        guard !space.isProxy(),
              space.protocol == NSURLProtectionSpaceHTTPS,
              space.host.lowercased() == expectedHost,
              space.port == expectedPort,
              challenge.previousFailureCount == 0 else {
            completionHandler(.cancelAuthenticationChallenge, nil)
            return
        }
        completionHandler(.useCredential, clientCredential)
    }
}
```

URLSession sends client-certificate and server-trust challenges to the
[session delegate](https://sosumi.ai/documentation/foundation/urlsessiondelegate/urlsession(_:didreceive:completionhandler:)).
If it omits that method, the task delegate can handle them. All paths must
complete the challenge once. Keep default handling for server trust.

### Certificate chain inspection (backward-compatible)

```swift
// ✅ CORRECT: Backward-compatible chain inspection
func certificateChain(from trust: SecTrust) -> [SecCertificate] {
    if #available(iOS 15.0, macOS 12.0, *) {
        return SecTrustCopyCertificateChain(trust) as? [SecCertificate] ?? []
    } else {
        return (0..<SecTrustGetCertificateCount(trust)).compactMap {
            SecTrustGetCertificateAtIndex(trust, $0)
        }
    }
}
```

---

## Anti-Patterns AI Code Generators Produce

| Anti-Pattern                                                                  | Risk                                            | Correct Replacement                                                   |
| ----------------------------------------------------------------------------- | ----------------------------------------------- | --------------------------------------------------------------------- |
| Using deprecated `SecTrustEvaluate`                                           | No error context, deprecated iOS 13             | `SecTrustEvaluateWithError` or `SecTrustEvaluateAsyncWithError`       |
| Disabling ATS globally                                                        | Enables trivial MITM, triggers App Store review | `NSAllowsLocalNetworking` for dev; targeted exceptions for production |
| Unintended custom-anchor policy | Changes the trusted issuer set | Specify whether built-in roots should also qualify |
| `SecPolicyCreateSSL` with `nil` hostname                                      | Disables hostname verification — MITM vector    | Always pass the actual expected hostname                              |
| Skipping system trust eval before pin checks                                  | Expired/revoked certs pass pin checks           | Always `SecTrustEvaluateWithError` first, then check pins             |
| Using `SecTrustGetCertificateAtIndex`                                         | Deprecated iOS 15                               | `SecTrustCopyCertificateChain` (with backward-compat fallback)        |
| Using `SecTrustCopyPublicKey`                                                 | Deprecated iOS 14                               | `SecCertificateCopyKey` or `SecTrustCopyKey`                          |
| Raw key hashing or hand-coded ASN.1 SPKI prefixes                             | Wrong hashes or breaks on non-matching key types | Use `NSPinnedDomains` or extract SPKI DER via a vetted X.509 parser and hash with `CryptoKit.SHA256` |
| Evaluating trust on `.main` queue or wrong queue                              | UI freezes or breaks `SecTrustEvaluateAsyncWithError` queue contract | Run `SecTrustEvaluateAsyncWithError` from the same background `DispatchSerialQueue` backing an actor |
| Unscoped mTLS delegate or manual server trust override                        | Leaks client identity to other hosts and flattens TLS errors | Scope client `URLCredential` to expected HTTPS host and port, use `.performDefaultHandling` for server trust |

```xml
<!-- ❌ DANGEROUS: Never ship this -->
<key>NSAppTransportSecurity</key>
<dict>
    <key>NSAllowsArbitraryLoads</key>
    <true/>
</dict>

<!-- ✅ CORRECT: Local networking only for development -->
<key>NSAppTransportSecurity</key>
<dict>
    <key>NSAllowsLocalNetworking</key>
    <true/>
</dict>
```

---

## Backup Pins, Rotation, and Graceful Degradation

**Always include at least two pins.** A single pin means any certificate revocation, CA compromise, or unplanned key rotation bricks your app's networking.

**Backup strategy**: pre-generate a backup key pair, compute its SPKI hash, include it as a pin — without deploying the corresponding certificate. If the primary key is compromised, issue a certificate for the backup key server-side. The app already trusts it.

**When all pins fail**: display a clear error that server credentials could not be verified, switch to offline/cached mode, **never allow the user to bypass the pin**, log for diagnostics. Recovery requires an App Store update (consumer apps) or MDM profile update (managed deployments).

**OWASP's current nuanced position**: pinning should only be done when you control both client and server, can update the pinset securely, and have a clear rotation strategy. Certificate Transparency (enforced on Apple platforms since iOS 12.1.1) plus Apple's revocation infrastructure provides substantial protection without pinning's operational risk.

---

## ATS Interaction Points

ATS enforces TLS 1.2+, 2048-bit RSA or 256-bit ECC keys, SHA-256+ hashing, AES-128/256, and forward secrecy on all `URLSession` connections.

**iOS 17 change**: ATS now requires HTTPS for connections to bare IP addresses (not just domain names).

Keys that trigger additional App Store review: `NSAllowsArbitraryLoads`, `NSAllowsArbitraryLoadsForMedia`, `NSAllowsArbitraryLoadsInWebContent`, `NSExceptionAllowsInsecureHTTPLoads`, `NSExceptionMinimumTLSVersion`.

Use `nscurl --ats-diagnostics https://your-server.com` on macOS to diagnose ATS compatibility.

---

## API Deprecation Timeline

| OS Version           | Year | Key Changes                                                                            |
| -------------------- | ---- | -------------------------------------------------------------------------------------- |
| iOS 12 / macOS 10.14 | 2018 | `SecTrustEvaluateWithError` introduced; Certificate Transparency enforced (iOS 12.1.1) |
| iOS 13 / macOS 10.15 | 2019 | `SecTrustEvaluateAsyncWithError` introduced; `SecTrustEvaluate` deprecated             |
| iOS 14 / macOS 11    | 2020 | **`NSPinnedDomains`** introduced; `SecTrustCopyKey` replaces `SecTrustCopyPublicKey`   |
| iOS 15 / macOS 12    | 2021 | **`SecTrustCopyCertificateChain`** replaces `SecTrustGetCertificateAtIndex`/`Count`    |
| iOS 17 / macOS 14    | 2023 | ATS enforced for IP addresses; EAP-TLS 1.3 support                                     |
| iOS 18 / macOS 15    | 2024 | Swift 6 strict concurrency affects callback-based Security code                        |
| iOS 26 / macOS 26    | 2025 | Existing `SecTrustEvaluateWithError` / `SecTrustEvaluateAsyncWithError` patterns remain current |

---

## Thread Safety and Performance

- Finish configuring a trust object before transferring it. Avoid mutating
  it during evaluation or inspection. Independent instances can run concurrently.
- Run blocking evaluation on a background queue. Keep the client identity
  in a `URLCredential` when a Sendable URLSession delegate needs it.

## CI/CD Guardrails

- **Fail builds** if `NSAllowsArbitraryLoads` is `true` in production `Info.plist`.
- **Validate** that `SecPolicyCreateSSL` is never called with a `nil` hostname in production code paths.
- **Enforce** that any `NSPinnedDomains` entry contains at least two SPKI hashes (backup pin requirement).
- **Scan** for deprecated APIs: `SecTrustEvaluate(`, `SecTrustGetCertificateAtIndex(`, `SecTrustCopyPublicKey(`.
- **Test** pinning with certificate rotation in staging before production deployment.

---

## Cross-References

- `keychain-item-classes.md` — `kSecClassCertificate` and `kSecClassIdentity` storage, PKCS#12 import patterns
- `keychain-fundamentals.md` — SecItem CRUD patterns for certificate and identity persistence
- `cryptokit-public-key.md` — PEM/DER key interoperability, curve selection for client certificates
- `compliance-owasp-mapping.md` — M5 (Insecure Communication) trust evaluation requirements

---

## WWDC and Reference Citations

- **WWDC 2017 Session 709** — "Your Apps and Evolving Network Security Standards" (ATS, CT, pinning guidance)
- **Apple Developer Documentation** — "Evaluating a Trust and Parsing the Result", `SecTrustEvaluateAsyncWithError`, `NSPinnedDomains`
- **Apple Platform Security Guide** — Revocation infrastructure, Certificate Transparency
- **Apple News Article** — "Identity Pinning: How to configure server certificates for your app"
- **OWASP Pinning Cheat Sheet** — Strategy recommendations, backup pin guidance
- **OWASP MASTG** — Certificate pinning test cases

---

## Summary Checklist

1. **Trust evaluation uses modern API** — `SecTrustEvaluateWithError` (sync) or `SecTrustEvaluateAsyncWithError` (async); no deprecated `SecTrustEvaluate`
2. **Trust evaluation runs on the required background queue** — call `SecTrustEvaluateAsyncWithError` from the same background `DispatchSerialQueue` passed as its `queue` parameter, and call synchronous `SecTrustEvaluateWithError` inside `URLSessionDelegate` only when the session uses a non-main `delegateQueue`
3. **Default trust first, declarative pinning when opt-in** — rely on default system TLS trust for most apps, prefer `NSPinnedDomains` when pinning is required, and avoid raw leaf certificate pinning in production
4. **At least two pins configured** — primary + backup from different CA or pre-generated backup key pair
5. **System trust and hostname verified before custom pins** — evaluate `serverTrust` with system trust and match `challenge.protectionSpace.host` before checking pins, returning `.performDefaultHandling` for unrelated hosts
6. **SPKI hashes come from vetted sources** — rely on `NSPinnedDomains` or extract `SubjectPublicKeyInfo` DER bytes with a maintained X.509 parser and hash with `CryptoKit.SHA256`, avoiding raw key hashing and hand-coded ASN.1 prefixes
7. **Custom anchors** — Choose whether the host should also accept built-in roots.
8. **SSL policy binds hostname** — `SecPolicyCreateSSL` always receives actual expected hostname, never `nil`
9. **ATS not globally disabled** — no `NSAllowsArbitraryLoads: true` in production; use targeted exceptions (`NSAllowsLocalNetworking`, per-domain exceptions)
10. **Chain inspection uses current APIs** — `SecTrustCopyCertificateChain` (iOS 15+) with fallback to `SecTrustGetCertificateAtIndex` for older targets; `SecCertificateCopyKey` not `SecTrustCopyPublicKey`
11. **Client certificate passwords not bundled** — PKCS#12 passwords prompted at runtime or stored in Keychain, never hardcoded or embedded in app bundle
12. **Mutual TLS stays tightly scoped** — store a `Sendable` `URLCredential`, supply the client identity only for the intended HTTPS host and port when `previousFailureCount == 0`, and defer server trust via `.performDefaultHandling`
