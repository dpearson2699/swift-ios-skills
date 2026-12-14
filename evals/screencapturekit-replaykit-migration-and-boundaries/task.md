# ReplayKit to iOS 27 ScreenCaptureKit Migration Plan

## Problem/Feature Description

A gaming app is raising its minimum deployment target to iOS 27. Plan the migration for five existing media features.

1. A ReplayKit Broadcast Upload Extension for live full-screen streaming.
2. `RPScreenRecorder` rolling clip buffering for 10-second instant highlights.
3. `RPPreviewViewController` for reviewing and trimming saved clips.
4. A standalone photo and video gallery browser inside the app.
5. A custom replay theater player supporting Picture-in-Picture and AirPlay.

Map each feature to ScreenCaptureKit or another Apple framework. Include buffer duration limits, the order of operations and any platform restrictions on editing.

## Output Specification

Save the result in `replaykit-migration-plan.md`.

- A migration mapping for the three ReplayKit features with key API and lifecycle rules.
- Clear framework boundaries for the gallery browser and replay theater player.
