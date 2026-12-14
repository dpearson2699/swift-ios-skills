# Now Playing Migration and Hardware Routing Architecture

## Problem/Feature Description

An audio and hardware company ships a podcast app on iOS 27 that currently publishes Lock Screen metadata with `MPNowPlayingInfoCenter` and plays video episodes inside `AVPlayerViewController`. Assess both proposals for the upcoming release.

1. Adopt `NowPlaying.MediaSession` incrementally for new audio screens while leaving `MPNowPlayingInfoCenter` active on the same local playback engine during rollout.
2. Use `NowPlaying.MediaDevice` to register their Wi-Fi smart speaker inside the iOS system AirPlay and media route picker so any third-party app on the iPhone can discover and stream to it.

Evaluate both proposals, explain what breaks or belongs elsewhere, and outline the right Apple framework boundaries.

## Output Specification

Save the result in `nowplaying-architecture-boundaries.md`.

- A direct decision on each proposal with technical rationale.
- Guidance for hosting `AVPlayerViewController` alongside `NowPlaying`.
- Clear framework ownership separating local/remote Now Playing controls from system route-picker hardware discovery.
