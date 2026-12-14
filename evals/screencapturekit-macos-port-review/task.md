# macOS-to-iOS 27 ScreenCaptureKit Port Audit

## Problem/Feature Description

A teammate copied an existing macOS `ScreenCaptureKit` capture helper into an iOS 27 app target and hit both compiler errors and immediate capture failures on backgrounding. Review the original implementation across both platforms.

1. Calls `SCShareableContent.current` to look up the main display and constructs `SCContentFilter(display:excludingWindows:)`.
2. Sets `config.captureMicrophone = true` and `config.minimumFrameInterval = CMTime(value: 1, timescale: 30)` on `SCStreamConfiguration`.
3. Calls `try await stream.updateConfiguration(config)` mid-stream to change output dimensions.
4. Captures a single still screenshot with `SCScreenshotManager.captureImage(contentFilter:configuration:)` and processes every `.screen` `CMSampleBuffer` without checking frame status.
5. Declares no `UIBackgroundModes` in `Info.plist`.

Audit everything that fails on iOS 27 and explain the exact iOS 27 replacement for each item.

## Output Specification

Write the review to `ios-screencapturekit-port-review.md`.

- A point-by-point audit of every macOS-only API and missing iOS configuration.
- Concrete iOS 27 replacements and short Swift snippets where they clarify the fix.
