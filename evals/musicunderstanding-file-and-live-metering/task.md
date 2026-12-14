# On-Device Audio Analysis and Live Loudness Metering

## Problem/Feature Description

An iOS 27 DJ and rehearsal app uses Swift 6.4 and MusicUnderstanding for two audio features.

1. Analyze a user-imported local audio file to extract BPM, beat timestamps, musical key, and song sections, then cache the computed results to disk so reopening the project skips recomputation.
2. Display a live momentary LUFS loudness meter from a microphone input tap on `AVAudioEngine` during live rehearsal, stopping cleanly when the user leaves the screen.

Design and write the Swift 6.4 implementation for both flows, including error handling and any permission or Info.plist requirements.

## Output Specification

Save the result in `music-analysis-pipeline.md`.

- Swift code for file-based analysis with disk caching and live PCM loudness streaming.
- Short notes on cancellation, error handling, and whether MusicKit authorization or usage descriptions are required.

Do not create an Xcode project.
