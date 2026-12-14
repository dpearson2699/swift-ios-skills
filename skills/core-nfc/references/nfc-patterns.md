# CoreNFC Extended Patterns

Overflow reference for the `core-nfc` skill. Contains advanced patterns that exceed the main skill file's scope.

## Contents

- [ISO 7816 APDU Commands](#iso-7816-apdu-commands)
- [ISO 15693 Tag Reading](#iso-15693-tag-reading)
- [MIFARE Tag Operations](#mifare-tag-operations)
- [FeliCa Tag Operations](#felica-tag-operations)
- [Multi-Record NDEF Messages](#multi-record-ndef-messages)
- [Parsing NDEF Payload Content](#parsing-ndef-payload-content)
- [NDEF Tag Locking](#ndef-tag-locking)
- [SwiftUI NFC Scanner](#swiftui-nfc-scanner)
- [Error Handling Reference](#error-handling-reference)

## ISO 7816 APDU Commands

Send APDU commands to ISO 7816-compliant smart cards and tags. Annotate each
response as `NFCISO7816ResponseAPDU` to select the async overload, verify both
status words on every command, and invalidate `NFCTagReaderSession` once after
reading finishes or fails.

```swift
import CoreNFC

func readISO7816(
    tag: sending any NFCISO7816Tag,
    session: NFCTagReaderSession
) async -> Data? {
    let selectAID = NFCISO7816APDU(
        instructionClass: 0x00,
        instructionCode: 0xA4,
        p1Parameter: 0x04,
        p2Parameter: 0x00,
        data: Data([0xD2, 0x76, 0x00, 0x00, 0x85, 0x01, 0x01]),
        expectedResponseLength: -1
    )

    do {
        let selectResponse: NFCISO7816ResponseAPDU = try await tag.sendCommand(
            apdu: selectAID
        )
        guard selectResponse.statusWord1 == 0x90,
              selectResponse.statusWord2 == 0x00 else {
            session.invalidate(errorMessage: "Select failed.")
            return nil
        }

        let readBinary = NFCISO7816APDU(
            instructionClass: 0x00,
            instructionCode: 0xB0,
            p1Parameter: 0x00,
            p2Parameter: 0x00,
            data: Data(),
            expectedResponseLength: 256
        )

        let readResponse: NFCISO7816ResponseAPDU = try await tag.sendCommand(
            apdu: readBinary
        )
        guard readResponse.statusWord1 == 0x90,
              readResponse.statusWord2 == 0x00 else {
            session.invalidate(errorMessage: "Read failed.")
            return nil
        }

        let payload = readResponse.payload ?? Data()
        session.alertMessage = "Read \(payload.count) bytes."
        session.invalidate()
        return payload
    } catch {
        session.invalidate(errorMessage: "Read failed.")
        return nil
    }
}
```

### Common APDU Commands

| Command | CLA | INS | Description |
|---|---|---|---|
| SELECT | 0x00 | 0xA4 | Select an application or file |
| READ BINARY | 0x00 | 0xB0 | Read data from a transparent file |
| UPDATE BINARY | 0x00 | 0xD6 | Write data to a transparent file |
| READ RECORD | 0x00 | 0xB2 | Read a record from a record-oriented file |
| GET DATA | 0x00 | 0xCA | Retrieve a data object |

## ISO 15693 Tag Reading

Await single-block and multi-block reads sequentially and return the data so
the caller updates and invalidates `NFCTagReaderSession` once after reading
finishes or fails.

```swift
struct ISO15693ReadResult: Sendable {
    let firstBlock: Data
    let blocks: [Data]
}

func readISO15693(
    tag: sending any NFCISO15693Tag
) async throws -> ISO15693ReadResult {
    let flags: NFCISO15693RequestFlag = [.highDataRate, .address]
    let firstBlock = try await tag.readSingleBlock(
        requestFlags: flags,
        blockNumber: 0
    )
    let blocks = try await tag.readMultipleBlocks(
        requestFlags: flags,
        blockRange: NSRange(location: 0, length: 4)
    )
    return ISO15693ReadResult(firstBlock: firstBlock, blocks: blocks)
}

func finishISO15693Read(
    tag: sending any NFCISO15693Tag,
    session: NFCTagReaderSession
) async {
    do {
        let result = try await readISO15693(tag: tag)
        session.alertMessage = "Read \(result.firstBlock.count) bytes and \(result.blocks.count) blocks."
        session.invalidate()
    } catch {
        session.invalidate(errorMessage: "Read failed.")
    }
}
```

### Getting System Info

```swift
tag.getSystemInfo(requestFlags: [.highDataRate, .address]) {
    identifier, dsfid, afi, blockSize, blockCount, icReference, error in
    guard error == nil else { return }
    print("UID: \(identifier.map { String(format: "%02x", $0) }.joined())")
    print("Block size: \(blockSize), Block count: \(blockCount)")
}
```

## MIFARE Tag Operations

```swift
func readMiFare(
    tag: sending any NFCMiFareTag,
    session: NFCTagReaderSession
) async -> Data? {
    switch tag.mifareFamily {
    case .ultralight:
        return await readMiFareUltralight(tag: tag, session: session)
    case .desfire:
        session.invalidate(
            errorMessage: "Use app-specific DESFire commands for this card."
        )
        return nil
    case .plus:
        session.alertMessage = "MIFARE Plus tag detected."
        session.invalidate()
        return nil
    case .unknown:
        session.invalidate(errorMessage: "Unsupported MIFARE tag.")
        return nil
    @unknown default:
        session.invalidate(errorMessage: "Unsupported MIFARE tag.")
        return nil
    }
}

func readMiFareUltralight(
    tag: sending any NFCMiFareTag,
    session: NFCTagReaderSession
) async -> Data? {
    let readCommand = Data([0x30, 0x04])

    do {
        let data = try await tag.sendMiFareCommand(commandPacket: readCommand)
        session.alertMessage = "Read \(data.count) bytes."
        session.invalidate()
        return data
    } catch {
        session.invalidate(errorMessage: "Read failed.")
        return nil
    }
}
```

## FeliCa Tag Operations

FeliCa discovery requires `.iso18092` polling and
`com.apple.developer.nfc.readersession.felica.systemcodes` entries in
Info.plist. Each system code must be explicit; wildcard values are not allowed.

```swift
func readFeliCa(
    tag: sending any NFCFeliCaTag,
    session: NFCTagReaderSession
) async -> [Data]? {
    do {
        let systemCodes = try await tag.requestSystemCode()
        session.alertMessage = "FeliCa tag read successfully."
        session.invalidate()
        return systemCodes
    } catch {
        session.invalidate(errorMessage: "System code request failed.")
        return nil
    }
}
```

## Multi-Record NDEF Messages

Build messages with multiple records of different types:

```swift
func buildMultiRecordMessage() -> NFCNDEFMessage {
    var records: [NFCNDEFPayload] = []

    // Text record
    if let textPayload = NFCNDEFPayload.wellKnownTypeTextPayload(
        string: "Product: Widget Pro",
        locale: Locale(identifier: "en")
    ) {
        records.append(textPayload)
    }

    // URL record
    if let urlPayload = NFCNDEFPayload.wellKnownTypeURIPayload(
        url: URL(string: "https://example.com/product/123")!
    ) {
        records.append(urlPayload)
    }

    // Custom external type record
    let externalPayload = NFCNDEFPayload(
        format: .nfcExternal,
        type: "com.example:product".data(using: .utf8)!,
        identifier: Data(),
        payload: """
        {"sku":"WP-001","batch":"2026-03"}
        """.data(using: .utf8)!
    )
    records.append(externalPayload)

    return NFCNDEFMessage(records: records)
}
```

## Parsing NDEF Payload Content

```swift
func processRecord(_ record: NFCNDEFPayload) {
    switch record.typeNameFormat {
    case .nfcWellKnown:
        if let url = record.wellKnownTypeURIPayload() {
            print("URL: \(url)")
        } else {
            let (text, locale) = record.wellKnownTypeTextPayload()
            if let text {
                let localeID = locale?.identifier ?? "unknown"
                print("Text (\(localeID)): \(text)")
            }
        }
    case .absoluteURI:
        print(String(decoding: record.payload, as: UTF8.self))
    case .media, .nfcExternal:
        print("Type: \(String(decoding: record.type, as: UTF8.self))")
    case .empty, .unknown, .unchanged:
        break
    @unknown default:
        break
    }
}
```

Process every record in an `NFCNDEFMessage`; do not assume the first record is
the only application payload.

### Checking Message Size Against Tag Capacity

```swift
func writeIfFits(
    message: sending NFCNDEFMessage,
    to tag: sending any NFCNDEFTag,
    session: NFCNDEFReaderSession
) async {
    do {
        let (status, capacity) = try await tag.queryNDEFStatus()
        guard status == .readWrite else {
            session.invalidate(errorMessage: "Tag is not writable.")
            return
        }

        let messageLength = message.length
        guard messageLength <= capacity else {
            session.invalidate(
                errorMessage: "Message (\(messageLength) bytes) exceeds "
                + "tag capacity (\(capacity) bytes)."
            )
            return
        }

        try await tag.writeNDEF(message)
        session.alertMessage = "Written \(messageLength) bytes."
        session.invalidate()
    } catch {
        session.invalidate(errorMessage: "Write failed.")
    }
}
```

## NDEF Tag Locking

Lock a tag to make it permanently read-only. This is irreversible.

```swift
func lockTag(
    _ tag: sending any NFCNDEFTag,
    session: NFCNDEFReaderSession
) async {
    do {
        let (status, _) = try await tag.queryNDEFStatus()
        switch status {
        case .readWrite:
            try await tag.writeLock()
            session.alertMessage = "Tag locked permanently."
            session.invalidate()
        case .readOnly:
            session.invalidate(errorMessage: "Tag is already read-only.")
        case .notSupported:
            session.invalidate(errorMessage: "Tag is not NDEF compliant.")
        @unknown default:
            session.invalidate(errorMessage: "Tag cannot be locked.")
        }
    } catch {
        session.invalidate(errorMessage: "Lock failed.")
    }
}
```

## SwiftUI NFC Scanner

Wrap the NFC reader in an `@Observable` model for SwiftUI integration:

```swift
import CoreNFC
import SwiftUI

@Observable
@MainActor
final class NFCScannerModel: NSObject {
    var scannedText: String = ""
    var scannedURL: URL?
    var isScanning = false
    var errorMessage: String?

    private var session: NFCNDEFReaderSession?

    var isAvailable: Bool {
        NFCNDEFReaderSession.readingAvailable
    }

    func startScan() {
        guard isAvailable else {
            errorMessage = "NFC not available on this device."
            return
        }

        session = NFCNDEFReaderSession(
            delegate: self,
            queue: nil,
            invalidateAfterFirstRead: true
        )
        session?.alertMessage = "Hold your iPhone near an NFC tag."
        session?.begin()
        isScanning = true
        errorMessage = nil
    }
}

extension NFCScannerModel: NFCNDEFReaderSessionDelegate {
    nonisolated func readerSessionDidBecomeActive(
        _ session: NFCNDEFReaderSession
    ) { }

    nonisolated func readerSession(
        _ session: NFCNDEFReaderSession,
        didDetectNDEFs messages: [NFCNDEFMessage]
    ) {
        var detectedURL: URL?
        var detectedText: String?
        for message in messages {
            for record in message.records {
                if let url = record.wellKnownTypeURIPayload() {
                    detectedURL = url
                } else {
                    let (text, _) = record.wellKnownTypeTextPayload()
                    if let text {
                        detectedText = text
                    }
                }
            }
        }
        Task { @MainActor [detectedURL, detectedText] in
            if let detectedURL {
                scannedURL = detectedURL
            }
            if let detectedText {
                scannedText = detectedText
            }
            isScanning = false
        }
    }

    nonisolated func readerSession(
        _ session: NFCNDEFReaderSession,
        didInvalidateWithError error: Error
    ) {
        Task { @MainActor in
            let nfcError = error as? NFCReaderError
            if nfcError?.code != .readerSessionInvalidationErrorUserCanceled,
               nfcError?.code != .readerSessionInvalidationErrorFirstNDEFTagRead {
                errorMessage = error.localizedDescription
            }
            isScanning = false
            self.session = nil
        }
    }
}

struct NFCScannerView: View {
    @State private var scanner = NFCScannerModel()

    var body: some View {
        VStack {
            if !scanner.isAvailable {
                ContentUnavailableView(
                    "NFC Unavailable",
                    systemImage: "wave.3.right.circle.fill",
                    description: Text("This device does not support NFC.")
                )
            } else {
                Button("Scan NFC Tag") {
                    scanner.startScan()
                }
                .buttonStyle(.borderedProminent)
                .disabled(scanner.isScanning)

                if let url = scanner.scannedURL {
                    Text("URL: \(url.absoluteString)")
                }
                if !scanner.scannedText.isEmpty {
                    Text("Text: \(scanner.scannedText)")
                }
                if let error = scanner.errorMessage {
                    Text(error).foregroundStyle(.red)
                }
            }
        }
        .padding()
    }
}
```

## Error Handling Reference

### NFCReaderError Codes

| Code | Meaning |
|---|---|
| `.readerSessionInvalidationErrorUserCanceled` | User tapped Cancel in the NFC sheet |
| `.readerSessionInvalidationErrorFirstNDEFTagRead` | Session ended after first read (when `invalidateAfterFirstRead` is true) |
| `.readerSessionInvalidationErrorSessionTimeout` | 60-second session timeout elapsed |
| `.readerSessionInvalidationErrorSessionTerminatedUnexpectedly` | System terminated the session |
| `.readerTransceiveErrorTagConnectionLost` | Tag moved out of range during communication |
| `.readerTransceiveErrorRetryExceeded` | Too many failed communication attempts |
| `.readerTransceiveErrorTagNotConnected` | Attempted to communicate without connecting first |
| `.readerSessionInvalidationErrorSystemIsBusy` | Another NFC session is active |

### Graceful Error Recovery

```swift
nonisolated func readerSession(
    _ session: NFCNDEFReaderSession,
    didInvalidateWithError error: Error
) {
    let nfcError = error as? NFCReaderError
    Task { @MainActor in
        switch nfcError?.code {
        case .readerSessionInvalidationErrorUserCanceled:
            break  // User chose to cancel
        case .readerSessionInvalidationErrorFirstNDEFTagRead:
            break  // Expected when invalidateAfterFirstRead is true
        case .readerSessionInvalidationErrorSessionTimeout:
            errorMessage = "Scan timed out. Try again."
        case .readerTransceiveErrorTagConnectionLost:
            errorMessage = "Tag moved away. Hold steady and try again."
        default:
            errorMessage = error.localizedDescription
        }
        self.session = nil
    }
}
```
