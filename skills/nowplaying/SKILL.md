---
name: nowplaying
description: "Publish media sessions to the Lock Screen, Control Center, Apple Watch, and CarPlay with NowPlaying on iOS 27+. Use when driving artwork, playback snapshots or transport commands, registering RemoteMediaSessionExtension for APNs nowplaying pushes, or migrating MediaPlayer integration."
---

# Now Playing

Publish local and remote media playback metadata, timing snapshots, artwork, and transport commands to system surfaces (Lock Screen, Control Center, Apple Watch, and CarPlay) using the `NowPlaying` framework. Targets Swift 6.4 / iOS 27+.

- Local sessions (`MediaSession`, `MediaSessionRepresentable`, `MediaPlaybackSnapshot`, `MediaCommand`, and content types) require iOS 27+, iPadOS 27+, Mac Catalyst 27+, macOS 27+, tvOS 27+, visionOS 27+, or watchOS 27+. `MediaSession` is unavailable in app extensions, and `isSystemPrimary` and `requestToBecomeSystemPrimary()` are iOS and iPadOS 27+ only.
- Remote sessions (`RemoteMediaSession`, `RemoteMediaSessionExtension`, `RemoteMediaSessionRepresentable`, `RemoteMediaSessionAttributes`, and `NowPlaying.MediaDevice`) are available on iOS and iPadOS 27+ only (unavailable on Mac Catalyst, macOS, tvOS, watchOS, and visionOS). `NowPlaying.MediaDevice.DeviceType.speakerGroup` and `.tvAndSpeaker` require iOS 27.2+.

Choose one local publisher at runtime. On iOS 27+, use `MediaSession` and disable AVKit’s automatic updates. On iOS 26, keep `MPNowPlayingInfoCenter` and `MPRemoteCommandCenter`. Mixing these APIs with NowPlaying for local playback has undefined behavior.

Use `avkit` for player UI, `musickit` for the Apple Music catalog, `carplay` for templates, and `media-device-routing` for third-party devices in the route picker. `NowPlaying.MediaDevice` only describes a remote session’s device.

## Contents

- [Workflow](#workflow)
- [Local Media Sessions](#local-media-sessions)
- [Content Types, Artwork, and App Intents Links](#content-types-artwork-and-app-intents-links)
- [Playback Commands](#playback-commands)
- [Remote Media Sessions and Push Updates](#remote-media-sessions-and-push-updates)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Workflow

1. Choose **local** (`MediaSession` + `MediaSessionRepresentable`) for playback on the current device, or **remote** (`RemoteMediaSession` + `RemoteMediaSessionExtension`) for playback on external speakers, TVs, or streaming sticks.
2. Remove any `MPNowPlayingInfoCenter` / `MPRemoteCommandCenter` calls on the same local playback path, and disable `AVPlayerViewController.updatesNowPlayingInfoCenter` if hosting an AVKit player.
3. Configure `AVAudioSession` for playback before requesting primary status. Enable the `audio` background mode if the app continues playing in the background.
4. Model session state with `@Observable` + `@MainActor` so the framework observes content, `MediaPlaybackSnapshot`, and `MediaCommand` changes automatically without polling timers.
5. Verify play/pause, scrubbing, disabled command states, foreground-only `requestToBecomeSystemPrimary()`, interruptions, and session teardown (`session = nil` or `remoteSession.end()`).

## Local Media Sessions

Conform an `@Observable @MainActor` type to `MediaSessionRepresentable`, wrap it in `MediaSession`, retain the session strongly, and request primary status.

Use the [local player example](references/local-session.md) for
`MusicContent`, artwork loading, seeking, and session activation.

- Report `MediaPlaybackSnapshot.PlaybackState` using `.stopped`, `.playing(rate:)` (defaults to `1.0`), `.paused`, `.buffering`, or `.interrupted`. Supply `elapsedTime` and `timestamp` at state and seek boundaries so the system extrapolates progress without periodic updates.
- Apps with multiple players (e.g., music and podcast) can hold multiple `MediaSession` instances and switch the active one via `requestToBecomeApplicationPrimary()`. Check `canBecomeApplicationPrimary`, `isApplicationPrimary`, and `isSystemPrimary` (all `@Observable` on `MediaSession`).
- `requestToBecomeSystemPrimary()` makes the session both application primary and system primary, but only works while the app is in the foreground (no-op in background).
- Release the last strong `MediaSession` reference when playback ends so the system unregisters it.
- Handle all `MediaSessionError` cases (`.internalFailure`, `.sessionInvalidated`, and `.invalidState`).

## Content Types, Artwork, and App Intents Links

Pick the concrete `MediaContentRepresentable` struct that matches your media.

| Type | Core initializer fields | Extra mutable fields |
|---|---|---|
| `MusicContent` | `id`, `songTitle`, `artistName`, `albumName`, `type`, `duration`, `artwork` | `composer`, `isrc` |
| `PodcastContent` | `id`, `episodeTitle`, `showName`, `releaseDate`, `type`, `duration`, `artwork` | — |
| `MovieContent` | `id`, `title`, `duration`, `artwork` (`type` is fixed `.video`) | — |
| `TVShowContent` | `id`, `episodeTitle`, `showName`, `duration`, `artwork` (`type` is fixed `.video`) | — |
| `BookContent` | `id`, `title`, `authorName`, `narratorName`, `type`, `duration`, `artwork` | `chapter: (current: Int, total: Int)?` |
| `RadioContent` | `id`, `stationName`, `programName`, `type`, `duration` (default `.live`), `artwork` | — |
| `HomeMediaContent` | `id`, `sourceName`, `contentDescription`, `type`, `duration`, `artwork` | — |
| `GenericContent` | `id`, `title`, `subtitle`, `type`, `duration`, `artwork` | — |

All content types share mutable `isExplicit: Bool?`, `isExcludedFromSuggestions: Bool?`, and `genre: String?`. Assign them after initialization instead of passing them to `init`.

- Set `MediaDuration` to `.live`, `.continuous`, or `.finite(TimeInterval)`.
- Supply static artwork with `Artwork(id:artworkProvider:)`, which fetches asynchronously on demand at the requested `CGSize` and returns `ArtworkRepresentation(data:)` or `ArtworkRepresentation(cgImage:)`.
- For `AnimatedArtwork(id:supportedAspectRatios:preview:video:)`, check `AnimatedArtwork.compatibleAspectRatios` (`.square`, `.tall`) and provide a non-optional static `artwork: Artwork` fallback in content initializers that accept `animatedArtwork:`.
- To link playback to Siri and Apple Intelligence, import `AppIntents` alongside `NowPlaying` in the main app (unavailable in app extensions) and assign `content.appEntityIdentifiers = [EntityIdentifier(for: SongEntity.self, identifier: track.id)]` so Siri can resolve the currently playing item.

## Playback Commands

Declare only commands your player handles in `commands: [MediaCommand]`. Every action closure is `@escaping () async throws -> Void` (or takes the command parameter).

- Offer `.play`, `.pause`, `.stop` and `.togglePlayPause` for basic transport controls.
- Support queue navigation and skipping with `.next`, `.previous`, `.skipForward(preferredIntervals:_:)`, and `.skipBackward(preferredIntervals:_:)` (default interval `[10]`).
- Support seeking with `.seekToPosition`, `.seekForward(beginAction:endAction:)`, and `.seekBackward(beginAction:endAction:)`.
- Support playback modes with `.changePlaybackRate(supported:_:)`, `.changeRepeatMode(current:supported:_:)` (`.off`, `.one`, `.all`), and `.changeShuffleMode(current:supported:_:)` (`.off`, `.items`, `.collections`).
- Support user feedback actions with `.feedback(title:shortTitle:status:_:)` (`.positive`, `.neutral`, `.negative`).

Chain `.enabled(Bool)` on commands that depend on queue or stream state so disabled commands remain visible in system UI without invoking their handler.

## Remote Media Sessions and Push Updates

Use remote sessions to publish playback running on external hardware (speakers, TVs, streaming sticks) so Lock Screen and Control Center controls route back through your extension even when the main app is suspended.

### 1. Shared Attributes and Extension Info.plist

Share a `Codable` `RemoteMediaSessionAttributes` struct (with a stable `id: String`) between the app and extension targets, and register the remote-media extension point in the extension's `Info.plist`.

```xml
<key>EXAppExtensionAttributes</key>
<dict>
    <key>EXExtensionPointIdentifier</key>
    <string>com.apple.nowplaying.remote-media</string>
</dict>
```

### 2. Extension Entry Point and Representable

Keep the `@main` entry point in the extension. Forward commands to the selected receiver through an authenticated client.

Use the [remote extension example](references/remote-session.md) to publish
device controls and apply new snapshots from `update(_:)`.

- Use `.absoluteVolume(_:onChange:)` (`0.0...1.0`) for direct volume sliders or `.relativeVolume(onIncrement:onDecrement:)` for step-only devices.
- The framework caches the returned `RemoteMediaSessionRepresentable` and routes updates to `update(_:)`. Reuse backend/device connections across `session(_:)` calls instead of reconnecting on every update.

### 3. Main App Control and APNs Payloads

Run each line at the matching event in the main app. Retain the session between calls. Request system priority only while the app is in the foreground and end the session when remote playback finishes.

```swift
let session = try await RemoteMediaSession.start(attributes: attributes)
try await session.update(updatedAttributes)
try await session.requestToBecomeSystemPrimary()
try await session.end()
```

- `update(_:)` throws `RemoteMediaSessionError.invalidAttributes` if `updatedAttributes.id` does not match the session's `id`. Use `RemoteMediaSession<Attributes>.sessions()` to inspect existing sessions.
- For push-to-start in the main app, read `RemoteMediaSession<Attributes>.pushToStartToken` and observe `RemoteMediaSession<Attributes>.pushToStartTokenUpdates`.
- For per-session update and end tokens in the extension, read `pushToken` and observe `pushTokenUpdates` on your `RemoteMediaSessionRepresentable`.
- Send APNs headers `apns-push-type: nowplaying` and `apns-topic: <your-bundle-id>.push-type.nowplaying`.
- Include APNs `aps` payload keys `"event"` (`"start"`, `"update"`, or `"end"`), `"timestamp"` (Unix epoch), and `"attributes"` (JSON-encoded `RemoteMediaSessionAttributes`, where `"end"` requires only `attributes.id`).

## Common Mistakes

| Mistake | Fix |
|---|---|
| Mixing `NowPlaying` with `MPNowPlayingInfoCenter` or `MPRemoteCommandCenter` | Use one stack per local playback path, and set `playerVC.updatesNowPlayingInfoCenter = false` when using `AVPlayerViewController` alongside `NowPlaying`. |
| Passing `isExplicit` or `genre` to `MusicContent(...)` initializer | Construct the content struct with core arguments, then mutate `content.isExplicit` / `content.genre` before returning. |
| Calling `requestToBecomeSystemPrimary()` in the background | Call it only while the app is foregrounded because background calls have no effect. |
| Polling a timer every second to update `elapsedTime` | Update `elapsedTime` and `timestamp` only on play/pause, rate change, seek, buffering, or track change because the system extrapolates between snapshots. |
| Changing `attributes.id` in `RemoteMediaSession.update(_:)` | Keep `id` identical to the started session or `update(_:)` throws `RemoteMediaSessionError.invalidAttributes`. |
| Confusing `NowPlaying.MediaDevice` with the `MediaDevice` framework | Use `NowPlaying.MediaDevice` inside `RemoteMediaSessionRepresentable.devices`, and use `MediaDevice` (`media-device-routing`) to expose hardware in the system route picker. |
| Assuming `RemoteMediaSession` or `isSystemPrimary` works on macOS/Mac Catalyst/tvOS | Gate remote sessions and `requestToBecomeSystemPrimary()` to iOS/iPadOS 27+. |

## Review Checklist

- [ ] No `MPNowPlayingInfoCenter` or `MPRemoteCommandCenter` calls coexist with `NowPlaying` on local playback
- [ ] `AVPlayerViewController.updatesNowPlayingInfoCenter` is `false` if AVKit plays local media published via `NowPlaying`
- [ ] Configure `AVAudioSession` before requesting primary status. Enable the `audio` background mode if playback continues in the background.
- [ ] `MediaSessionRepresentable` model is `@Observable @MainActor`, and `MediaSession` is strongly retained until playback ends
- [ ] `MediaPlaybackSnapshot` supplies `elapsedTime` and matching `timestamp` without a 1-second polling timer
- [ ] Conditional commands use `.enabled(_:)` instead of dropping controls unpredictably
- [ ] `requestToBecomeSystemPrimary()` is invoked only in the foreground and gated to iOS/iPadOS 27+
- [ ] `appEntityIdentifiers` is set on `MediaContentRepresentable` when the app integrates with Siri / `MediaIntents`
- [ ] Remote extension `Info.plist` sets `EXExtensionPointIdentifier` to `com.apple.nowplaying.remote-media`
- [ ] Remote push flows observe both `pushToStartTokenUpdates` (app) and `pushTokenUpdates` (extension) and use `apns-push-type: nowplaying` + `<bundle-id>.push-type.nowplaying`

## References

- [Now Playing framework](https://sosumi.ai/documentation/nowplaying)
- [Publishing media sessions](https://sosumi.ai/documentation/nowplaying/publishing-media-sessions)
- [Publishing remote media sessions](https://sosumi.ai/documentation/nowplaying/publishing-remote-media-sessions)
- [Content types and metadata](https://sosumi.ai/documentation/nowplaying/content-types-and-metadata)
- [Playback commands](https://sosumi.ai/documentation/nowplaying/playback-commands)
- [MediaSession](https://sosumi.ai/documentation/nowplaying/mediasession)
- [MediaSessionRepresentable](https://sosumi.ai/documentation/nowplaying/mediasessionrepresentable)
- [RemoteMediaSession](https://sosumi.ai/documentation/nowplaying/remotemediasession)
- [RemoteMediaSessionExtension](https://sosumi.ai/documentation/nowplaying/remotemediasessionextension)
- [MediaContentRepresentable.appEntityIdentifiers](https://sosumi.ai/documentation/nowplaying/mediacontentrepresentable/appentityidentifiers)
