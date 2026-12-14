---
name: crashreportextension
description: "Build an out-of-process crash reporter on iOS, iPadOS, or macOS 27+ with CrashReportExtension. Use when configuring a CrashReporterExtension target, inspecting CrashedProcess binary images or corpsePort, symbolizing addresses before the callback returns, or choosing between custom reporting and MetricKit."
---

# CrashReportExtension

Use a `CrashReporterExtension` for custom crash analysis that must inspect the
crashed process. The system runs this code in a separate process. For standard
production crash and hang reports, use MetricKit.

## Contents

- [Availability and Target Setup](#availability-and-target-setup)
- [Implementing CrashReporterExtension](#implementing-crashreporterextension)
- [Inspecting CrashedProcess](#inspecting-crashedprocess)
- [Lifetime and Persistence Constraints](#lifetime-and-persistence-constraints)
- [Data Minimization and Privacy](#data-minimization-and-privacy)
- [Scope Boundaries](#scope-boundaries)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Availability and Target Setup

`CrashReportExtension` is available on iOS 27.0+, iPadOS 27.0+, and macOS 27.0+.
It is unavailable on tvOS and watchOS, and Apple explicitly documents that it is
**not available** to Mac Catalyst apps or to iOS apps running on Mac computers
with Apple silicon.

Give the extension its own iOS 27 deployment target. Keep the host app’s
existing diagnostics on iOS 26 and unsupported platforms. The iOS 27.2
Simulator SDK omits this framework. Exclude the extension from that build
and guard shared declarations with `#if canImport(CrashReportExtension)`.

Use Xcode 27.2’s **Crash Reporter Extension** template. Verify the generated
bundle identifier and extension point.

1. Set the extension bundle identifier as a child of the main app bundle
   identifier (for example, `com.example.myapp.crash-handler` for
   `com.example.myapp`).
2. Declare `com.apple.crash-reporter.extension` under
   `EXAppExtensionAttributes` in the extension's Info.plist.

```xml
<dict>
    <key>EXAppExtensionAttributes</key>
    <dict>
        <key>EXExtensionPointIdentifier</key>
        <string>com.apple.crash-reporter.extension</string>
    </dict>
</dict>
```

3. To share reports with the host app, enable App Groups on both targets.
   Select the same group in each target’s `com.apple.security.application-groups`
   entitlement. Replace the example identifier below with that group.

## Implementing CrashReporterExtension

Use one `@main` type that conforms to `CrashReporterExtension`. Complete the
inspection and write synchronously inside `processCrashReport(process:)`.

This example keeps only the latest crash. It limits the record to 16 codes,
the first 256 image candidates and 64 KiB of JSON. These are example budgets.
The stored image fields exclude paths, and images without a UUID are omitted.

```swift
import CrashReportExtension
import Foundation

nonisolated struct MinimalCrashReport: Codable, Sendable {
    nonisolated struct Image: Codable, Sendable {
        let uuid: UUID
        let baseAddress: UInt64
        let size: UInt64
    }

    static let maxEncodedBytes = 65_536
    let exception: Int32
    let codes: [UInt64]
    let images: [Image]
    let omittedImageCount: Int

    func writeLatest(in directory: URL) throws {
        let data = try JSONEncoder().encode(self)
        guard data.count <= Self.maxEncodedBytes else { return }
        try data.write(
            to: directory.appending(path: "latest-crash.json"),
            options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication]
        )
    }
}

@available(iOS 27.0, macOS 27.0, *)
@main
struct AppCrashReporterExtension: CrashReporterExtension {
    nonisolated func processCrashReport(process: CrashedProcess) {
        guard let directory = FileManager.default.containerURL(
            forSecurityApplicationGroupIdentifier: "group.com.example.myapp.crashes"
        ) else { return }

        let candidates = process.binaryImages
        let images = candidates.prefix(256).compactMap { image -> MinimalCrashReport.Image? in
            guard let uuid = image.uuid else { return nil }
            return .init(uuid: uuid, baseAddress: image.baseAddress, size: image.size)
        }
        let report = MinimalCrashReport(
            exception: process.reason.exception,
            codes: Array(process.reason.codes.prefix(16)),
            images: images,
            omittedImageCount: candidates.count - images.count
        )
        try? report.writeLatest(in: directory)
    }
}
```

Keep `MinimalCrashReport` in a Foundation-only file shared with the host.
The write is best effort. A later crash replaces any unclaimed report.
On launch, have a single host reader move the file to a private processing
location before reading it. Reject nonregular or oversized files. Bound the
host queue too, delete expired reports and check consent before uploading.

This record has no stack frames. If a crash library supplies instruction
addresses, symbolicate them during the callback or keep the offsets and
matching image identifiers for server-side symbolication. For that use,
prioritize images containing those addresses before applying a count limit.

## Inspecting CrashedProcess

`CrashedProcess` acts as a synchronous client for inspecting the crashed host
process through the members below.

| Member | Type | Purpose |
|---|---|---|
| `reason` | `CrashReason` (`exception: Int32`, `codes: [UInt64]`) | Exception type and low-level exception codes for the crash. |
| `corpsePort` | `mach_port_t` | Read-only Mach port to the crashed process for Mach IPC inspection (such as reading thread states). |
| `binaryImages` | `[BinaryImageInfo]` | Loaded images (`path`, `uuid`, `baseAddress`, `size`, `cpuType`, `cpuSubType`, conforming to `Codable` and `Sendable`). |
| `symbolicateAddress(_:)` | `[SymbolicatedFrame]` | Symbolicates one address with inline frame expansion. |
| `symbolicateAddresses(_:)` | `[[SymbolicatedFrame]]` | Batch-symbolicates multiple addresses (`symbol`, `symbolOffset`, `sourceFile`, `sourceLine`, `isInline`, conforming to `Codable` and `Sendable`). |
| `symbolAddress(imageName:symbolName:)` | `UInt64` | Looks up a symbol's address by image and symbol name. |

Batch stack addresses with `symbolicateAddresses(_:)`. For later dSYM
symbolication, preserve the matching `uuid`, `baseAddress` and `size` with
the offsets. Encoding `BinaryImageInfo` directly also saves `path`.

## Lifetime and Persistence Constraints

- Finish all `CrashedProcess` inspection and local persistence before returning
  from `processCrashReport(process:)`, because the callback is synchronous and
  runs in a short-lived, system-managed extension process.
- Never store `CrashedProcess` or `corpsePort` beyond
  `processCrashReport(process:)`, and never assume a fire-and-forget `Task {}`
  or unawaited background network call will finish after the method returns.
- Write the compact report atomically to a durable location (such as an App
  Group outbox read by the host app on next launch) or complete a tightly
  bounded upload before returning. Apply file count and byte retention caps so
  repeated crashes cannot fill disk storage.
- Minimize framework dependencies and memory footprint in the extension target
  so the extension itself is not jettisoned under memory pressure.

## Data Minimization and Privacy

`corpsePort` provides read-only Mach access to the crashed process's memory
snapshot. Enforce strict data minimization when reading from it.

- Collect only the crash reason and the frame or image fields needed for
  diagnosis. Check `SymbolicatedFrame.sourceFile` for sensitive paths too.
- Never dump raw heap regions, stack variable contents, environment variables,
  auth tokens, payment data, or user text from the corpse into crash payloads.
- Strip or omit full user-specific filesystem paths when not required, and align
  any server upload with your app's privacy disclosures and user consent policy.

## Scope Boundaries

| Task | Use instead |
|---|---|
| Collect daily `hangTime` histograms and individual `HangDiagnostic`, `MemoryExceptionDiagnostic` or `CrashDiagnostic` reports in the main app | `metrickit` |
| Interactive crash debugging in Xcode, LLDB, or Instruments | `debugging-instruments` |
| Diagnose retained heap ownership or memory leaks from `.memgraph` files | `ios-memgraph-analysis` |
| Schedule deferred background uploads from the host app | `background-processing` |

Use `MetricKit` when standard system-generated `CrashDiagnostic` reports and
Xcode Organizer aggregation meet your needs. Add `CrashReportExtension` only
when your app requires a dedicated out-of-process custom crash reporter with
direct `CrashedProcess` / `corpsePort` inspection.

## Common Mistakes

| Mistake | Fix |
|---|---|
| Removing crash coverage for older systems | Keep a separate fallback such as MetricKit on iOS 26. Use the extension for custom inspection only where supported. |
| Detaching an unawaited `Task` or URLSession upload inside `processCrashReport(process:)` | Finish `CrashedProcess` reads and atomic persistence synchronously before `processCrashReport(process:)` returns. |
| Shipping `CrashReportExtension` expecting it to run on Mac Catalyst or iOS apps on Apple silicon Macs | Document and handle the platform restriction because Mac Catalyst and iOS-on-Mac are unsupported. |
| Using an unrelated bundle identifier or omitting `EXExtensionPointIdentifier` | Make the extension bundle ID a child of the main app ID and set `EXAppExtensionAttributes.EXExtensionPointIdentifier` to `com.apple.crash-reporter.extension`. |
| Dumping raw process memory via `corpsePort` into uploaded crash logs | Extract only crash reason, stack/frame addresses, and binary image metadata, and never exfiltrate arbitrary heap/stack memory or user secrets. |
| Calling `symbolicateAddress(_:)` one frame at a time | Batch frame addresses with `symbolicateAddresses(_:)` or defer full symbolication to your server using preserved `BinaryImageInfo` UUIDs and offsets. |

## Review Checklist

- [ ] Verify repeated crashes on a device replace the single file, respect the byte limit and omit paths. Check handoff on next launch and build the host independently for Simulator.
- [ ] Both targets use the same App Group when sharing reports.
- [ ] Extension target uses a child bundle ID of the main app and declares `EXExtensionPointIdentifier` = `com.apple.crash-reporter.extension`
- [ ] Platform availability accounts for iOS/iPadOS/macOS 27.0+ and excludes Mac Catalyst and iOS apps on Apple silicon Macs
- [ ] `@main` type conforms to `CrashReporterExtension` and completes all `CrashedProcess` inspection synchronously inside `processCrashReport(process:)`
- [ ] Neither `CrashedProcess` nor `corpsePort` escapes the callback, and no unawaited async tasks are assumed to outlive return
- [ ] Reports are persisted atomically with bounded disk retention (or uploaded within strict bounds) before returning
- [ ] Payload omits unnecessary paths, raw heap and stack contents, credentials and personal data
- [ ] Choice of `CrashReportExtension` vs `MetricKit` is justified without duplicating standard crash diagnostics unnecessarily

## References

- [CrashReportExtension](https://sosumi.ai/documentation/crashreportextension)
- [CrashReporterExtension](https://sosumi.ai/documentation/crashreportextension/crashreporterextension)
- [processCrashReport(process:)](https://sosumi.ai/documentation/crashreportextension/crashreporterextension/processcrashreport(process:))
- [CrashedProcess](https://sosumi.ai/documentation/crashreportextension/crashedprocess)
