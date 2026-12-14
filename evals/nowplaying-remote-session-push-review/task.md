# Remote Speaker Now Playing Design Review

## Problem/Feature Description

A connected-speaker team needs help with four failures in its iOS 27 remote playback feature.

1. The main app starts a `RemoteMediaSession` and later calls `requestToBecomeSystemPrimary()` from a silent background task when the user switches tracks on the speaker, but the session never becomes system primary.
2. Their remote media app extension never activates. Its `Info.plist` currently declares `NSExtensionPointIdentifier`.
3. Push updates from their backend are ignored by the device. The server sends `apns-push-type: alert` to topic `com.example.audio`.
4. Some live `session.update(updatedAttributes)` calls fail with an invalid-attributes error when the speaker switches tracks and their code assigns a new track UUID to `attributes.id`.

They also plan to enable this remote session code in their Mac Catalyst build. Review every issue and provide the corrected setup.

## Output Specification

Write the review to `remote-nowplaying-review.md`.

- A diagnosis and fix for each of the four bugs plus the Mac Catalyst platform constraint.
- Corrected extension `Info.plist`, push-token observation, and APNs header/payload examples.
