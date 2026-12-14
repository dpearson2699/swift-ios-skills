# iOS 27 Screen Recording and In-App Camera Overlay Design

## Problem/Feature Description

An iOS 27 SwiftUI tutorial app lets users choose between two recording modes.

1. Full-display recording that continues capturing system audio and optional microphone narration even when the user switches into other apps.
2. Current-app-only recording with an optional front-camera overlay positioned over the app's UI.

After recording finishes to an MP4 file, the user should be able to preview and trim the recording with the system editor and optionally save it to their Photos library.

Design the `ScreenCaptureKit` architecture covering target signing and entitlements, `Info.plist` keys, background modes, picker presentation, stream recording, camera overlay lifecycle, preview editing, and Photos export.

## Output Specification

Save the result in `ios-screen-recording-design.md`.

- Target signing, entitlement verification on a physical device and a plan to diagnose provisioning errors.
- Required `Info.plist` usage descriptions and `UIBackgroundModes` entries.
- Swift snippets for presenting the picker in both modes, direct file recording, attaching the in-app camera overlay, presenting the system editor, and saving to Photos.
- Explain how to include the first captured sample, how a later recording segment differs, and when the app can safely move a file after review.

Do not create an Xcode project.
