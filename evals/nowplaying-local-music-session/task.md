# Local iOS 27 Music Now Playing Session

## Problem/Feature Description

An iOS 27 music player app is building its local playback controller in Swift 6.4 using the `NowPlaying` framework. The controller plays audio tracks that include explicit flags and genres, fetches album artwork asynchronously from remote URLs, exposes play, pause, next, previous, and scrubbing controls on the Lock Screen and Control Center, and disables next or previous buttons at queue boundaries. Playback must continue in the background and release system Now Playing ownership cleanly when stopped.

Write an implementation guide and Swift code for this local playback session.

## Output Specification

Save the result in `local-nowplaying-session.md`.

- Required background mode and `AVAudioSession` setup steps.
- A Swift 6.4 player implementation covering session conformance, track metadata, async artwork loading, playback timing, transport commands, and teardown.
- Short review notes covering progress updates and coexistence with legacy Now Playing APIs.

Do not create an Xcode project.
