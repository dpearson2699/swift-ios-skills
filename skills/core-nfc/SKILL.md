---
name: core-nfc
description: "Read and write NFC tags using CoreNFC. Use when scanning NDEF tags, reading ISO7816/ISO15693/FeliCa/MIFARE tags, writing NDEF messages, handling NFC session lifecycle, configuring NFC entitlements, or implementing background tag reading in iOS apps."
---

# CoreNFC

Read and write NFC tags on iPhone using the CoreNFC framework. Covers NDEF
reader sessions, tag reader sessions, NDEF message construction, entitlements,
and background tag reading.

## Contents

- [Setup](#setup)
- [NDEF Reader Session](#ndef-reader-session)
- [Tag Reader Session](#tag-reader-session)
- [Writing NDEF Messages](#writing-ndef-messages)
- [NDEF Payload Types](#ndef-payload-types)
- [Background Tag Reading](#background-tag-reading)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Setup

### Project Configuration

1. Add the **Near Field Communication Tag Reading** capability in Xcode
2. Add `NFCReaderUsageDescription` to Info.plist with a user-facing reason string
3. Add the `com.apple.developer.nfc.readersession.formats` entitlement with the current `TAG` value; do not add legacy `NDEF`
4. For ISO 7816 tags, add supported application identifiers to `com.apple.developer.nfc.readersession.iso7816.select-identifiers` in Info.plist
5. For FeliCa tags, add supported system codes to `com.apple.developer.nfc.readersession.felica.systemcodes`; do not use wildcard system codes

### Device Requirements

NFC reading requires iPhone 7 or later. Always check for reader session
availability before creating NFC UI or sessions. Use the concrete reader
session type you are about to create.

```swift
import CoreNFC

guard NFCNDEFReaderSession.readingAvailable else {
    // Device does not support NFC or feature is restricted
    showUnsupportedMessage()
    return
}
```

### Key Types

| Type | Role |
|---|---|
| `NFCNDEFReaderSession` | Scans for NDEF-formatted tags |
| `NFCTagReaderSession` | Scans for ISO7816, ISO15693, FeliCa, MIFARE tags |
| `NFCNDEFMessage` | Collection of NDEF payload records |
| `NFCNDEFPayload` | Single record within an NDEF message |
| `NFCNDEFTag` | Protocol for interacting with an NDEF-capable tag |

## NDEF Reader Session

Use `NFCNDEFReaderSession` to read NDEF-formatted data from tags. This is the
simplest path for reading standard tag content like URLs, text, and MIME data.

```swift
import CoreNFC

@MainActor
final class NDEFReader: NSObject, @MainActor NFCNDEFReaderSessionDelegate {
    private var session: NFCNDEFReaderSession?
    var onMessage: (NFCNDEFMessage) -> Void
    var onError: (Error) -> Void

    init(onMessage: @escaping (NFCNDEFMessage) -> Void, onError: @escaping (Error) -> Void) {
        self.onMessage = onMessage
        self.onError = onError
    }

    func beginScanning() {
        guard session == nil, NFCNDEFReaderSession.readingAvailable else { return }
        let reader = NFCNDEFReaderSession(
            delegate: self,
            queue: .main,
            invalidateAfterFirstRead: true
        )
        session = reader
        reader.alertMessage = "Hold your iPhone near an NFC tag."
        reader.begin()
    }

    func readerSession(
        _ session: NFCNDEFReaderSession,
        didDetectNDEFs messages: [NFCNDEFMessage]
    ) {
        guard self.session === session else { return }
        for message in messages { onMessage(message) }
    }

    func readerSession(
        _ session: NFCNDEFReaderSession,
        didInvalidateWithError error: Error
    ) {
        guard self.session === session else { return }
        self.session = nil
        switch (error as? NFCReaderError)?.code {
        case .readerSessionInvalidationErrorFirstNDEFTagRead,
             .readerSessionInvalidationErrorUserCanceled:
            return
        default:
            onError(error)
        }
    }
}
```

Retain the reader until invalidation. This example selects `.main` for
delegate delivery, allowing a main-actor-isolated delegate conformance.
Pass data to the app only after checking the expected record type and
validating any external URL before navigation.

### Reading with Tag Connection

Implementing `readerSession(_:didDetect:)` switches to read-write mode
and suppresses `readerSession(_:didDetectNDEFs:)`. Set
`invalidateAfterFirstRead` to `false`. Connect one tag, query NDEF
support and read with `readNDEF` on a readable tag. Restart polling if
multiple tags are present. The writer below shows the same connection
lifecycle and checks write access separately.

## Tag Reader Session

Use `NFCTagReaderSession` when you need direct access to the native tag
protocol (ISO 7816, ISO 15693, FeliCa, or MIFARE).

| Polling option | Tags |
|---|---|
| `.iso14443` | ISO 7816-compatible and MIFARE |
| `.iso15693` | ISO 15693 |
| `.iso18092` | FeliCa |

Do not use this session for payment-related AIDs. Load
[nfc-patterns.md](references/nfc-patterns.md) for protocol-specific connection,
APDU, command, and response handling.

## Writing NDEF Messages

Start a write only after the person chooses the URL and requests a write.
This single-use writer retains the session and tag on the main actor.
Completion closures pass only results back to that owner. On dismissal,
call `cancel()` and retain the writer through the invalidation callback.

```swift
import CoreNFC

@MainActor
final class NDEFWriter: NSObject, @MainActor NFCNDEFReaderSessionDelegate {
    private let message: NFCNDEFMessage
    private var session: NFCNDEFReaderSession?
    private var tag: (any NFCNDEFTag)?
    private var started = false
    private var finishing = false
    private(set) var didWrite = false
    private(set) var failure: Error?

    init?(url: URL) {
        guard let record = NFCNDEFPayload.wellKnownTypeURIPayload(url: url) else { return nil }
        message = NFCNDEFMessage(records: [record])
    }

    func begin() {
        guard !started, !finishing, NFCNDEFReaderSession.readingAvailable else { return }
        started = true
        let session = NFCNDEFReaderSession(delegate: self, queue: .main, invalidateAfterFirstRead: false)
        self.session = session
        session.begin()
    }

    func cancel() {
        guard !finishing else { return }
        finishing = true
        session?.invalidate()
    }

    func readerSession(_ session: NFCNDEFReaderSession, didDetectNDEFs messages: [NFCNDEFMessage]) {}

    func readerSession(_ session: NFCNDEFReaderSession, didDetect tags: [any NFCNDEFTag]) {
        guard !finishing, tag == nil, self.session === session else { return }
        guard tags.count == 1, let detected = tags.first else {
            session.alertMessage = "Hold a single tag near iPhone."
            session.restartPolling()
            return
        }
        tag = detected
        session.connect(to: detected) { [weak self] error in
            Task { @MainActor in self?.connected(error) }
        }
    }

    private func connected(_ error: Error?) {
        guard !finishing, let tag else { return }
        guard error == nil else { return fail("Connection failed.", error) }
        tag.queryNDEFStatus { [weak self] status, capacity, error in
            let writable = status == .readWrite
            Task { @MainActor in
                self?.writeIfPossible(writable: writable, capacity: capacity, error: error)
            }
        }
    }

    private func writeIfPossible(writable: Bool, capacity: Int, error: Error?) {
        guard !finishing, let tag else { return }
        guard error == nil else { return fail("Cannot check this tag.", error) }
        guard writable else { return fail("This tag is not writable.") }
        guard message.length <= capacity else { return fail("Message exceeds tag capacity.") }
        tag.writeNDEF(message) { [weak self] error in
            Task { @MainActor in
                guard let self, !self.finishing else { return }
                guard error == nil else { return self.fail("Write failed.", error) }
                self.didWrite = true
                self.finishing = true
                self.session?.alertMessage = "Tag written."
                self.session?.invalidate()
            }
        }
    }

    private func fail(_ message: String, _ error: Error? = nil) {
        finishing = true
        failure = error
        session?.invalidate(errorMessage: message)
    }

    func readerSession(_ session: NFCNDEFReaderSession, didInvalidateWithError error: Error) {
        guard self.session === session else { return }
        if !finishing, (error as? NFCReaderError)?.code != .readerSessionInvalidationErrorUserCanceled {
            failure = error
        }
        finishing = true
        tag = nil
        self.session = nil
    }
}
```

## NDEF Payload Types

### Creating Common Payloads

```swift
// URL payload
let urlPayload = NFCNDEFPayload.wellKnownTypeURIPayload(
    url: URL(string: "https://example.com")!
)

// Text payload
let textPayload = NFCNDEFPayload.wellKnownTypeTextPayload(
    string: "Hello NFC",
    locale: Locale(identifier: "en")
)

// Custom payload
let customPayload = NFCNDEFPayload(
    format: .nfcExternal,
    type: "com.example:mytype".data(using: .utf8)!,
    identifier: Data(),
    payload: "custom-data".data(using: .utf8)!
)
```

### Parsing Payload Content

Load [Parsing NDEF Payload Content](references/nfc-patterns.md#parsing-ndef-payload-content)
for the complete type-name-format switch and multi-record handling.

## Background Tag Reading

On iPhone XS and later, iOS can read NFC tags in the background without
opening your app. The NDEF message must contain a URI record
(`typeNameFormat == .nfcWellKnown`, type `U`). If there are multiple URI
records, the system uses the first one.

For app-specific routing, write a universal link to the tag and configure the
Associated Domains capability for that domain. Background tag reading also
supports specific system URL schemes such as web, email, SMS, telephone,
FaceTime, Maps, and HomeKit setup. It does not support custom URL schemes, and
the system does not route by bundle ID or arbitrary NDEF content type.

When a user taps a compatible tag, iOS displays a notification that opens
your app. Handle the tag data via `NSUserActivity`:

```swift
func scene(
    _ scene: UIScene,
    continue userActivity: NSUserActivity
) {
    guard userActivity.activityType ==
        NSUserActivityTypeBrowsingWeb else { return }

    let message = userActivity.ndefMessagePayload
    guard let first = message.records.first, first.typeNameFormat != .empty else { return }

    for record in message.records {
        processRecord(record)
    }
}
```

## Common Mistakes

### DON'T: Use stale or missing NFC entitlements

Without the `com.apple.developer.nfc.readersession.formats` entitlement,
reader sessions cannot access NFC hardware. Use the current `TAG` value for
Core NFC reader sessions; do not copy older examples that add `NDEF`.

### DON'T: Ignore session invalidation errors

Distinguish user cancellation and automatic invalidation after a successful
read from a failure. Clear the stored session when it invalidates. Ignore
late callbacks from previous operations and create a new reader session
for the next scan.

## Review Checklist

- [ ] NFC capability added in Signing & Capabilities
- [ ] `NFCReaderUsageDescription` set in Info.plist
- [ ] `com.apple.developer.nfc.readersession.formats` entitlement uses `TAG`, not legacy `NDEF`
- [ ] `NFCNDEFReaderSession.readingAvailable` or `NFCTagReaderSession.readingAvailable` checked before creating sessions
- [ ] Session delegate set before calling `begin()`
- [ ] Session reference set to nil after invalidation
- [ ] `didInvalidateWithError` distinguishes user cancellation from actual errors
- [ ] NDEF status queried before write operations
- [ ] Tag capacity checked before writing large messages
- [ ] ISO 7816 application identifiers listed in Info.plist if using `NFCTagReaderSession`
- [ ] FeliCa system codes listed in Info.plist when polling `.iso18092`
- [ ] Background tag reading uses a URI NDEF record and universal links or supported system URL schemes
- [ ] Custom URL schemes, bundle IDs, or arbitrary NDEF content types are not used for background routing
- [ ] Payment-related AIDs are routed away from `NFCTagReaderSession`
- [ ] Only one reader session active at a time

## References

- Extended patterns (ISO 7816 commands, multi-tag scanning, NDEF locking): [references/nfc-patterns.md](references/nfc-patterns.md)
- [Core NFC framework](https://sosumi.ai/documentation/corenfc)
- [NFCNDEFReaderSession](https://sosumi.ai/documentation/corenfc/nfcndefreadersession)
- [NFCTagReaderSession](https://sosumi.ai/documentation/corenfc/nfctagreadersession)
- [NFCNDEFMessage](https://sosumi.ai/documentation/corenfc/nfcndefmessage)
- [NFCNDEFPayload](https://sosumi.ai/documentation/corenfc/nfcndefpayload)
- [NFCNDEFTag](https://sosumi.ai/documentation/corenfc/nfcndeftag)
- [NFCNDEFReaderSessionDelegate](https://sosumi.ai/documentation/corenfc/nfcndefreadersessiondelegate)
- [NFCTagReaderSessionDelegate](https://sosumi.ai/documentation/corenfc/nfctagreadersessiondelegate-2joku)
- [Building an NFC Tag-Reader App](https://sosumi.ai/documentation/corenfc/building-an-nfc-tag-reader-app)
- [Adding Support for Background Tag Reading](https://sosumi.ai/documentation/corenfc/adding-support-for-background-tag-reading)
- [Near Field Communication Tag Reader Session Formats Entitlement](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.nfc.readersession.formats)
- [ISO7816 application identifiers for NFC Tag Reader Session](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.nfc.readersession.iso7816.select-identifiers)
- [ISO18092 system codes for NFC Tag Reader Session](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.nfc.readersession.felica.systemcodes)
