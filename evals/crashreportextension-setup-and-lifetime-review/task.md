# CrashReportExtension Implementation Audit

## Problem/Feature Description

A mobile wallet team (`com.example.wallet`) shipping on iOS 27 and Mac Catalyst is replacing its old in-process POSIX signal handler with `CrashReportExtension`. Review the initial implementation across iPhone, native macOS, Catalyst, and iPhone apps running on an Apple silicon Mac.

1. They configured the new extension target with bundle identifier `com.example.crash-service`.
2. They left `EXAppExtensionAttributes` out of the extension's `Info.plist`.
3. Inside `processCrashReport(process:)`, they launch `Task.detached` to read `process.corpsePort`, loop over frame addresses calling `process.symbolicateAddress(_:)` one by one, and upload the JSON report over the network so `processCrashReport(process:)` returns immediately.
4. They assume the extension can replace the existing reporting path on all these platforms.

Review every bug in this setup and provide the corrected target configuration and Swift extension pattern.

## Output Specification

Write the review to `crash-extension-review.md`.

- A diagnosis and fix for each issue, including the Mac Catalyst limitation.
- Corrected `Info.plist` XML and Swift `CrashReporterExtension` implementation snippets.
