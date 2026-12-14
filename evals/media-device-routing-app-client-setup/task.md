# Third-Party TV Routing Integration for an iOS 27 Video App

## Problem/Feature Description

An iOS 27 video streaming app wants to route playback from the system media route picker to third-party TVs. When the user selects a TV backed by our custom protocol extension (`media-device-protocol.example`), the app should launch our companion TV receiver app (`com.example.receiverapp`) and open a bidirectional control data channel. On other third-party TVs that do not host our companion app, the app should support universal URL playback.

Design the `AVSystemRouting` client integration covering `Info.plist` keys, route observation, session creation and teardown, seeking, and data-channel delegate ownership.

## Output Specification

Save the result in `avsystemrouting-client-guide.md`.

- Required `Info.plist` entries for both launch modes.
- Swift code for route observation, single-use session startup and cleanup, `@MainActor` playback seeking, and data-channel messaging.
- Short lifecycle and platform-availability notes.

Do not create an Xcode project.
