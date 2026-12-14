# Apple Music Visualizer Feasibility Review

## Problem/Feature Description

A team building an iOS 27 Apple Music companion app wants subscribers to search the Apple Music catalog, start playback via `ApplicationMusicPlayer`, and feed those FairPlay-protected Apple Music streams into `MusicUnderstandingSession` so the app can render live beat-synced lighting visuals. They also plan to configure the MusicKit App Service and `NSAppleMusicUsageDescription` specifically so `MusicUnderstanding` can run.

Write a feasibility and architecture note explaining what works, what is blocked by platform DRM, and how `MusicKit` and `MusicUnderstanding` divide responsibilities.

## Output Specification

Save the result in `visualizer-feasibility-note.md`.

- A clear feasibility verdict on analyzing FairPlay Apple Music catalog tracks.
- Framework responsibility boundaries between `MusicKit` and `MusicUnderstanding`.
- Supported audio input paths if the team wants beat-synced visuals with `MusicUnderstanding`.
