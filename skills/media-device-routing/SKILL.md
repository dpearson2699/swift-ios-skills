---
name: media-device-routing
description: "Connect third-party playback hardware and media apps to the iOS 27+ system route picker with MediaDevice and AVSystemRouting. Use when building a vendor MediaDeviceExtension with MediaOutputDevice or RealtimeSampleHandling, or routing URL, companion-app, and DataChannel playback through AVSystemRouteController."
---

# Media Device Routing

Use `MediaDevice` to expose third-party hardware in the system route
picker. Use `AVSystemRouting` in the app that sends playback to it.
Both require iOS or iPadOS 27 and exclude Mac Catalyst.

The iOS 27.2 Simulator SDK has neither module. Guard each target’s imports and implementations with `#if canImport(MediaDevice)` or `#if canImport(AVSystemRouting)`. Exclude the vendor extension from unsupported builds. In the client, gate the new routes with `#available(iOS 27, *)` and keep standard AirPlay or existing vendor integration on iOS 26.

Use `avkit` for standard AirPlay and player UI. For Lock Screen controls,
use `nowplaying`. Its `NowPlaying.MediaDevice` describes the receiver
shown to the user.

## Contents

- [Choose Your Role](#choose-your-role)
- [Vendor Extension (`MediaDevice`)](#vendor-extension-mediadevice)
- [Real-Time Sample Streaming (`RealtimeSampleHandling`)](#real-time-sample-streaming-realtimesamplehandling)
- [Media App Client (`AVSystemRouting`)](#media-app-client-avsystemrouting)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Choose Your Role

| Role | Framework | Target type | Required configuration |
|---|---|---|---|
| Hardware / protocol vendor | `MediaDevice` | Generic App Extension + dedicated delivery-only container app | `com.apple.developer.media-device-extension` entitlement (both targets), `EXExtensionPointIdentifier` = `com.apple.media-device-extension`, `UTExportedTypeDeclarations` conforming to `public.media-sharing-protocol` |
| Media playback app | `AVSystemRouting` | Main iOS app | `MDESupportedProtocols` dictionary (for `.application` mode) and/or `MDESupportsUniversalURLPlayback` = `true` (for `.player` mode) in `Info.plist` |

## Vendor Extension (`MediaDevice`)

### 1. Entitlement, Container App, and Info.plist

1. Add the `com.apple.developer.media-device-extension` entitlement to **both** the extension and its container app. Per Apple's entitlement reference, set its value to an array of protocol identifiers using the `media-device-protocol.` prefix, matching the exact string provisioned in your profile.

```xml
<key>com.apple.developer.media-device-extension</key>
<array>
    <string>media-device-protocol.example</string>
</array>
```

   An app holding `com.apple.developer.media-device-extension` cannot hold any other managed entitlements, and the container app's sole purpose must be delivering the extension and user instructions.

2. In the extension's `Info.plist`, register the extension point and export the identical protocol identifier conforming to `public.media-sharing-protocol`.

```xml
<key>EXAppExtensionAttributes</key>
<dict>
    <key>EXExtensionPointIdentifier</key>
    <string>com.apple.media-device-extension</string>
</dict>
<key>UTExportedTypeDeclarations</key>
<array>
    <dict>
        <key>UTTypeIdentifier</key>
        <string>media-device-protocol.example</string>
        <key>UTTypeDescription</key>
        <string>Example Cast</string>
        <key>UTTypeConformsTo</key>
        <array>
            <string>public.media-sharing-protocol</string>
        </array>
    </dict>
</array>
```

   The entitlement value, `UTTypeIdentifier`, and `MediaDeviceExtension.protocolType` must match identically or the extension will not run. `UTTypeDescription` is shown to users in the picker, Settings, and error UI.

3. Add the discovery usage keys your transport requires, including `NSLocalNetworkUsageDescription` and `NSBonjourServices` for `NWBrowser`, `NSBluetoothAlwaysUsageDescription` for Core Bluetooth, and the iOS screen-capture setup for mirroring. Follow the user's scope and microphone choices in the system picker.

### 2. Discovery, Activation, Pairing, Volume, and Playback

Import `ExtensionFoundation` in the extension target. Give its `@main` class `@MainActor` isolation and `MediaDeviceExtension` conformance. Create a `MediaDeviceRoutingManager` with `.routingManager(for: self)`. Publish each discovered device with its stable identifier and the endpoints needed to contact it.

```swift
import Foundation
import MediaDevice
import Network

@MainActor
func publishTelevision(
    id: UUID,
    name: String,
    endpoint: NWEndpoint,
    to manager: MediaDeviceRoutingManager
) {
    guard let device = MediaOutputDevice(
        id: id,
        displayName: name,
        capabilities: [.urlPlayback, .appLaunch],
        deviceType: .tv,
        volumeControl: .absolute,
        canMute: true,
        requiredNetworkEndpoints: [endpoint]
    ) else { return }

    manager.foundDevice(device)
}
```

Complete each lifecycle callback through the same routing manager.

1. Start scanning in `startDeviceDiscovery()` and cancel the scan in `stopDeviceDiscovery()`. Report disappearance when an endpoint goes away.
2. In `activateDevice(_:session:for:)`, connect or call `requestPairingCode(for:session:reason:authorizationMethod:)`. Handle cancellation in `connectUsingPairingCode(_:to:session:)`. Report either `activatedDevice(_:session:)` or `failedToActivateDevice(_:session:error:)`.
3. In `startSession(_:identifier:url:)`, start the receiver and retain the playback controller. Call `started(application:playbackControl:session:)` on success or `sessionFailed(_:error:)` on failure. Release playback resources in `stopSession(_:)` and disconnect in `deactivateDevice(_:session:)`.

- Never hold persistent connections to devices during discovery. Connect only after `activateDevice(_:session:for:)`.
- Call `routingManager.discoveryFailed(_:)` only on real discovery errors, never when zero devices are found.
- Store pairing-derived credentials in Keychain. Choose from `AuthorizationMethod` options `.none`, `.numericCode(length: .fourCharacter | .sixCharacter)`, and `.password`.
- `playbackControl` passed to `routingManager.started(application:playbackControl:session:)` must conform to `AVKit.AVPlaybackUserInterfaceControllable` (`@MainActor`, `Observable`).
- Call `routingManager.volumeChanged(for:)` **only** for external volume changes (e.g., hardware buttons), never in response to system calls to `setVolume` or `changeVolume`.
- Relay app messages in both directions. The system calls `sendData(_:toApplication:session:)` when an iOS app sends data to the remote app, and your extension calls `routingManager.receiveData(_:fromApplication:session:)` when data arrives from the remote app for the iOS app.

## Real-Time Sample Streaming (`RealtimeSampleHandling`)

Use `RealtimeSampleHandling` when a receiver needs system audio samples or screen mirroring, with or without URL playback.

1. Include `.realtimeAudioStreaming` in `MediaOutputDevice.Capabilities`. For screen mirroring, include **both** `.realtimeVideoStreaming` and `.realtimeAudioStreaming`.
2. Conform your extension class to `RealtimeSampleHandling` (`startRealtimeSampleDelivery(session:)` and `stopRealtimeSampleDelivery(session:)`).
3. Inside `startRealtimeSampleDelivery(session:)`, promptly publish an Audio Server Driver plug-in via `AudioServerPlugInRegisterMediaDeviceExtension(_:_:)` exposing a single output device whose `kAudioDevicePropertyDeviceUID` matches `device.id` and whose transport type is `kAudioDeviceTransportTypeRemoteStreaming` (audio) or `kAudioDeviceTransportTypeRemoteScreen` (screen mirroring). Missing the prompt publication causes deactivation ("Unable to Connect"), and a wrong device count or transport type fails with `kAudioHardwareIllegalOperationError`.
4. Encode audio via `AudioToolbox`. For video mirroring, capture via `ScreenCaptureKit` (`SCContentSharingPicker` / `SCStream`), encode with `VideoToolbox`, and report streaming KPIs via `routingManager.reportQualityMetricsPassed(_:forSession:)`. Tear down capture and encoders in `stopRealtimeSampleDelivery(session:)`.

## Media App Client (`AVSystemRouting`)

### 1. Info.plist Declaration

Declare at least one mode in your media app's `Info.plist`.

```xml
<key>MDESupportsUniversalURLPlayback</key>
<true/>
<key>MDESupportedProtocols</key>
<dict>
    <key>media-device-protocol.example</key>
    <string>com.example.receiverapp</string>
</dict>
```

- `MDESupportedProtocols` is a **dictionary** mapping each supported extension protocol `UTTypeIdentifier` to the remote companion application ID (empty string allowed if targeting no specific remote app). Required for `AVSystemRoute.LaunchMode.application`.
- `MDESupportsUniversalURLPlayback` (`true`) is required for `AVSystemRoute.LaunchMode.player`. Missing the required key for your chosen launch mode causes `session.start()` to fail.

### 2. Manage a playback session

Load the [routing client implementation](references/routing-client.md)
to connect a companion app, handle activation and deactivation, exchange
messages, and release the session.

- Check `AVSystemRouteController.supportedExtensionAvailable` and the `Bool` return value of `addObserver(_:)`, then unregister via `removeObserver(_:)` when done.
- Always call `route.addSession(session)` and check its `Bool` result **before** calling `try await session.start()`.
- Treat `AVSystemRouteSession` as **single-use**. After calling `stop()` or `removeSession(_:)`, create a new `AVSystemRouteSession` for the next playback.
- Access `mediaSession.playbackControl`, which conforms to `@MainActor AVPlaybackUserInterfaceControllable` (`Observable`). Read `metadata`, `timeRange`, `playbackPosition`, `isPlaying`, and `isBuffering`, mutate `isPlaying`, `playbackSpeed`, `volume`, and `isMuted`, and seek with **`seek(to:tolerance:)`** because there is no settable `currentPlaybackPosition` property.
- Use `route.routeDataChannel` whenever the route is active, and unwrap `mediaSession.dataChannel` safely because it is `nil` in `.player` mode. Strongly retain the `AVSystemRouteDataDelegate` object because `dataDelegate` is `weak`.
- Use `route.protocolType`, `route.routeDisplayName`, and `route.routeSymbolName` (`UIImage(systemName:)`) to show the active destination in your UI.

## Common Mistakes

| Mistake | Fix |
|---|---|
| Declaring `MDESupportedProtocols` as an Array or omitting `MDESupportsUniversalURLPlayback` for `.player` mode | Declare `MDESupportedProtocols` as a Dictionary (`protocolID: remoteAppID`) for `.application` mode, and set `MDESupportsUniversalURLPlayback` to `true` for `.player` mode. |
| Assigning `control.currentPlaybackPosition = ...` on `AVPlaybackUserInterfaceControllable` | Call `control.seek(to:tolerance:)` on `@MainActor` and read `control.playbackPosition`. |
| Constructing `MediaOutputDevice(id: "string", ...)` without `requiredNetworkEndpoints` | Pass `id: UUID`, non-empty `requiredNetworkEndpoints: [NWEndpoint]`, and unwrap the failable `MediaOutputDevice?`. |
| Calling `session.start()` before `route.addSession(session)` or reusing a stopped `AVSystemRouteSession` | Call `guard route.addSession(session)` first, and allocate a fresh `AVSystemRouteSession` after `stop()` / `removeSession(_:)`. |
| Holding persistent device connections during `startDeviceDiscovery()` | Connect only after `activateDevice(_:session:for:)` and disconnect in `deactivateDevice(_:session:)`. |
| Calling `routingManager.volumeChanged(for:)` inside `setVolume` or `changeVolume` | Call `volumeChanged(for:)` only when the hardware's volume changes externally. |
| Failing to retain `AVSystemRouteDataDelegate` strongly or assuming `mediaSession.dataChannel` is non-nil in `.player` mode | Keep a strong reference to `dataDelegate` (channel holds it weakly) and unwrap `mediaSession.dataChannel`. |
| Bundling `MediaDeviceExtension` inside a full-featured consumer app with other managed entitlements | Deliver `MediaDeviceExtension` from a dedicated container app with only `com.apple.developer.media-device-extension`. |
| Registering `.realtimeVideoStreaming` without `.realtimeAudioStreaming` or delaying Audio Server Driver plug-in publication | Pair `.realtimeVideoStreaming` with `.realtimeAudioStreaming` and call `AudioServerPlugInRegisterMediaDeviceExtension` promptly in `startRealtimeSampleDelivery(session:)`. |

## Review Checklist

- [ ] Build the guarded app in Simulator. Verify route activation, failure and teardown on physical hardware.
- [ ] Both `MediaDevice` and `AVSystemRouting` usage gated to iOS/iPadOS 27.0+ (not Mac Catalyst or visionOS)
- [ ] Declare `com.apple.developer.media-device-extension` on both the vendor extension and its dedicated delivery-only container app with no other managed entitlements
- [ ] Match the vendor extension's entitlement protocol ID, `UTExportedTypeDeclarations` `UTTypeIdentifier` (conforming to `public.media-sharing-protocol`), and `protocolType` verbatim
- [ ] Set `EXExtensionPointIdentifier` to `com.apple.media-device-extension` in the vendor extension and obtain the manager with `MediaDeviceRoutingManager.routingManager(for: self)`
- [ ] Avoid persistent hardware connections before `activateDevice` in the vendor extension, and create `MediaOutputDevice` with a stable `UUID` and `requiredNetworkEndpoints`
- [ ] Pair `.realtimeVideoStreaming` with `.realtimeAudioStreaming` in a `RealtimeSampleHandling` vendor extension, and promptly call `AudioServerPlugInRegisterMediaDeviceExtension` with a matching `device.id` UID and remote transport type
- [ ] Configure the client app's `MDESupportedProtocols` dictionary and/or `MDESupportsUniversalURLPlayback` boolean to match `LaunchMode`
- [ ] Check `supportedExtensionAvailable` and the `addObserver(_:)` return value in the client app, and remove the observer on cleanup
- [ ] Check `route.addSession(session)` before calling `session.start()` in the client app, treat sessions as single-use, and clean them up with `stop()` and `removeSession(_:)`
- [ ] Access `playbackControl` on `@MainActor` using `seek(to:tolerance:)` in the client app, retain `dataDelegate` strongly, and unwrap `mediaSession.dataChannel` safely

## References

- [Media Device framework](https://sosumi.ai/documentation/mediadevice)
- [Creating a media device extension](https://sosumi.ai/documentation/mediadevice/creating-a-media-device-extension)
- [MediaDeviceExtension](https://sosumi.ai/documentation/mediadevice/mediadeviceextension)
- [MediaDeviceRoutingManager](https://sosumi.ai/documentation/mediadevice/mediadeviceroutingmanager)
- [RealtimeSampleHandling](https://sosumi.ai/documentation/mediadevice/realtimesamplehandling)
- [com.apple.developer.media-device-extension](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.media-device-extension)
- [AVSystemRouting framework](https://sosumi.ai/documentation/avsystemrouting)
- [Routing media to third-party devices](https://sosumi.ai/documentation/avsystemrouting/routing-media-to-third-party-devices)
- [Routing and streaming media to remote devices](https://sosumi.ai/documentation/avsystemrouting/routing-and-streaming-media-to-remote-devices)
- [MDESupportedProtocols](https://sosumi.ai/documentation/bundleresources/information-property-list/mdesupportedprotocols)
- [MDESupportsUniversalURLPlayback](https://sosumi.ai/documentation/bundleresources/information-property-list/mdesupportsuniversalurlplayback)
- [AVPlaybackUserInterfaceControllable](https://sosumi.ai/documentation/avkit/avplaybackuserinterfacecontrollable-92fri)
