# Hardware Vendor MediaDeviceExtension Design Audit

## Problem/Feature Description

A streaming-stick manufacturer drafted an iOS 27 `MediaDeviceExtension` so their hardware appears in the system route picker with screen mirroring support. Check five design decisions before submission.

1. They embed the extension inside their flagship smart-home app, which already holds HomeKit and Push Notification entitlements.
2. During `startDeviceDiscovery()`, they open persistent TCP sockets to every streaming stick found on the LAN so activation feels faster.
3. They construct each device as `MediaOutputDevice(id: "stick-living-room", displayName: "Living Room TV", capabilities: [.realtimeVideoStreaming])`.
4. Inside `setVolume(_:for:)`, they immediately call `routingManager.volumeChanged(for: device)` to confirm the change back to iOS.
5. For screen mirroring, they start `ScreenCaptureKit` capture inside `startRealtimeSampleDelivery(session:)` without registering an Audio Server Driver plug-in.

Audit every flaw in this design and describe the exact fixes required by `MediaDevice` on iOS 27.

## Output Specification

Write the review to `mediadevice-extension-audit.md`.

- A finding-by-finding audit of all five design defects.
- Corrected entitlement, `Info.plist`, device construction, and real-time mirroring requirements.
