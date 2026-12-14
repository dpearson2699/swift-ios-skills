---
name: musicunderstanding
description: "Analyze non-DRM local audio files and live PCM buffers on-device with MusicUnderstanding on iOS 27+. Use when extracting beats, BPM, musical key, LUFS loudness, pace, song structure, or vocal, drum, and bass activity with MusicUnderstandingSession and loudnessResults for beat sync, meters, or audio editors."
---

# Music Understanding

Analyze non-DRM audio assets and streaming PCM buffers on-device to extract rhythm, musical key, perceptual loudness, pace, song structure, and instrument activity using the `MusicUnderstanding` framework. Targets Swift 6.4 / iOS 27+.

`MusicUnderstanding` is available on iOS 27.0+, iPadOS 27.0+, Mac Catalyst 27.0+, macOS 27.0+, tvOS 27.0+, visionOS 27.0+, and watchOS 27.0+.

For iOS 26, keep playback available and hide analysis features or use an existing signal-processing pipeline. `MusicUnderstanding` requires access to unprotected audio and reports `MusicUnderstandingError.hasProtectedContent` for DRM assets. An Apple Music subscription does not unlock those samples. Use `musickit` for the catalog and library and `nowplaying` for playback controls.

## Contents

- [Workflow](#workflow)
- [File-Based Asset Analysis](#file-based-asset-analysis)
- [Streaming Buffer Analysis and Live Loudness](#streaming-buffer-analysis-and-live-loudness)
- [Interpreting Result Types](#interpreting-result-types)
- [Cancellation and Error Handling](#cancellation-and-error-handling)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Workflow

1. Choose an `AVURLAsset` (any `AVAsset & Sendable`) for complete files, or an `AsyncSequence` of `AVReadOnlyAudioPCMBuffer` with `Failure == Never` for live or streaming audio.
2. Request only the `Set<AnalysisType>` values your feature actually consumes (`.rhythm`, `.key`, `.loudness`, `.pace`, `.structure`, `.instrumentActivity`), or call `analyze()` when you need all six.
3. If displaying live loudness meters, iterate `session.loudnessResults` concurrently with `analyze(for:)` — do not await `analyze` first.
4. Use each `MusicUnderstandingSession` for one analysis. Combine the requested types in one call. Create a fresh session for another pass, including after cancellation.
5. Handle all five `MusicUnderstandingError` cases explicitly, especially `.hasProtectedContent` and `.invalidAsset`.

## File-Based Asset Analysis

`MusicUnderstandingSession` is an `actor` (`Sendable`). Pass a concrete `Sendable` asset such as `AVURLAsset` to `init(asset:)`.

```swift
import AVFoundation
import CoreMedia
import MusicUnderstanding

func analyzeTrack(at url: URL) async throws -> MusicUnderstandingSession.SessionResult {
    let asset = AVURLAsset(url: url)
    let session = try await MusicUnderstandingSession(asset: asset)
    return try await session.analyze(for: [.rhythm, .key, .loudness, .structure])
}
```

- Calling `analyze()` with no arguments runs all six analyses, whereas calling `analyze(for:)` populates only the requested properties on `SessionResult` and leaves unrequested properties `nil`.
- Passing an empty `Set<AnalysisType>` throws `MusicUnderstandingError.emptyAnalysisSet`.
- All result types (`SessionResult`, `RhythmResult`, `KeyResult`, `LoudnessResult`, `PaceResult`, `StructureResult`, `InstrumentActivityResult`, `TimedValue`, `RangedValue`) conform to `Codable` and `Sendable` so you can cache computed analysis results on disk alongside user media.

## Streaming Buffer Analysis and Live Loudness

For a live microphone tap on `AVAudioEngine.inputNode`, supply `NSMicrophoneUsageDescription` and [request recording permission](https://sosumi.ai/documentation/avfaudio/avaudioapplication/requestrecordpermission(completionhandler:)) with `await AVAudioApplication.requestRecordPermission()`. On iOS, configure and activate `AVAudioSession` with `.record` or `.playAndRecord` before starting the engine. A file or player-node tap alone needs no microphone permission.

`MusicUnderstandingSession(audioProvider:)` takes an `AsyncSequence` with `Element == AVReadOnlyAudioPCMBuffer` and `Failure == Never`. The audio owner can feed an `AsyncStream` from `AVAudioNode.installAudioTap(onBus:bufferSize:format:tapProvider:)` or `AVAudioFile.read(frameCount:)`. Propagate setup errors before starting analysis. End the stream when recording stops and remove the tap on every exit. Report a producer failure separately so a partial result cannot look like a complete recording.

Consume `loudnessResults` while the analysis runs. The owner of a live source must stop it on cancellation so the child tasks can finish.

```swift
import AVFAudio
import MusicUnderstanding

func meterLiveAudio(
    buffers: AsyncStream<AVReadOnlyAudioPCMBuffer>,
    onLoudness: @escaping @Sendable (Float) -> Void
) async throws -> MusicUnderstandingSession.SessionResult {
    let session = MusicUnderstandingSession(audioProvider: buffers)
    return try await withTaskCancellationHandler {
        async let result = session.analyze(for: [.loudness])
        for try await measurement in session.loudnessResults {
            if let value = measurement.momentary.first?.value {
                onLoudness(value)
            }
        }
        return try await result
    } onCancel: {
        Task { await session.cancel() }
    }
}
```

Streaming and aggregated `LoudnessResult` values carry different shapes.
- Each `LoudnessResult` yielded by `session.loudnessResults` has `momentary` and `shortTerm` arrays containing **only one** `TimedValue<Float>` representing the measurement at that moment. The sequence finishes when analysis ends or cancels.
- The aggregated `SessionResult.loudness` holds a single `LoudnessResult` with full-track `integrated` (LUFS), `peak` (dB), and the complete `momentary` and `shortTerm` arrays across the track duration.

## Interpreting Result Types

| `AnalysisType` | `SessionResult` property | Fields and semantics |
|---|---|---|
| `.rhythm` | `rhythm: RhythmResult?` | `beats: [CMTime]`, `bars: [CMTime]`, `beatsPerMinute: Float?` (may be `nil` for beatless or ambient audio). |
| `.key` | `key: KeyResult?` | `ranges: [RangedValue<KeyResult.KeySignature>]` with `tonic: KeyResult.Tonic` (17 cases preserving enharmonic spellings like `.cSharp` vs `.dFlat`) and `mode: KeyResult.Mode` (`.major`, `.minor`). |
| `.loudness` | `loudness: LoudnessResult?` | ITU-R BS.1770 LUFS perceptual loudness with `integrated: TimedValue<Float>`, `momentary: [TimedValue<Float>]`, `shortTerm: [TimedValue<Float>]`, and `peak: TimedValue<Float>` (dB). |
| `.pace` | `pace: PaceResult?` | `ranges: [RangedValue<Double>]` — perceptual events-per-minute energy/momentum over time, distinct from fixed BPM tempo (e.g., a sparse breakdown in a fast track yields lower pace). |
| `.structure` | `structure: StructureResult?` | Hierarchical boundaries across `sections: [CMTimeRange]` (intro/verse/chorus), `segments: [CMTimeRange]`, and `phrases: [CMTimeRange]`. |
| `.instrumentActivity` | `instrumentActivity: InstrumentActivityResult?` | `ranges: [Instrument: [CMTimeRange]]` and `activity: [Instrument: [TimedValue<Float>]]` (`0.0...1.0`) for the four fixed categories `.vocal`, `.drum`, `.bass`, and `.other`. |

`TimedValue<Value>` exposes `time: CMTime` and `value: Value`, while `RangedValue<Value>` exposes `range: CMTimeRange` and `value: Value`.

## Cancellation and Error Handling

- [Cancel the session](https://sosumi.ai/documentation/musicunderstanding/musicunderstandingsession/cancel()) when the view disappears or the input changes. Stop the producer and discard the session. Supply a fresh source for the next streaming run.
- Handle every `MusicUnderstandingError` case.
  - `.hasProtectedContent` indicates a DRM-protected `AVAsset` that cannot be decoded for analysis.
  - `.invalidAsset` indicates an asset that is unreadable, missing audio tracks, or malformed.
  - `.emptyAnalysisSet` occurs when `analyze(for: [])` is called with no analysis types.
  - `.sessionInProgress` occurs when `analyze` is called while the same session is already running.
  - `.internalError` indicates an unexpected analysis failure.

## Common Mistakes

| Mistake | Fix |
|---|---|
| Treating `MusicUnderstanding` as part of `MusicKit` or analyzing FairPlay Apple Music catalog tracks | Analyze only non-DRM `AVAsset` files or app-owned PCM streams. Handle `MusicUnderstandingError.hasProtectedContent` and keep `MusicKit` setup out of `MusicUnderstanding` code. |
| Passing `AsyncThrowingStream<AVReadOnlyAudioPCMBuffer, Error>` to `init(audioProvider:)` | `audioProvider` requires `Provider.Failure == Never`, so use `AsyncStream<AVReadOnlyAudioPCMBuffer>` and finish the stream on producer errors. |
| Iterating `session.loudnessResults` after awaiting `session.analyze(...)` | Iterate `session.loudnessResults` concurrently with `analyze(for:)` in a task group or child task to receive live updates. |
| Passing plain `AVAsset` to `init(asset:)` under Swift 6 concurrency | Use a `Sendable` subclass such as `AVURLAsset` to satisfy `any AVAsset & Sendable`. |
| Assuming `rhythm.beatsPerMinute` is always non-nil or confusing `PaceResult` with BPM | Unwrap `beatsPerMinute` safely and use `PaceResult` for perceptual energy and momentum instead of fixed tempo. |
| Reusing a session | Choose [`analyze(for:)`](https://sosumi.ai/documentation/musicunderstanding/musicunderstandingsession/analyze(for:)) or `analyze()` once. Overlap throws `.sessionInProgress`. Waiting for completion or cancelling still requires a new session for another analysis. |
| Running `analyze()` when only beats or loudness are needed | Pass a targeted `Set<AnalysisType>` to `analyze(for:)` and cache the `Codable` `SessionResult` to avoid redundant compute. |

## Review Checklist

- [ ] No unnecessary `MusicKit` App Service, subscription check, or `NSAppleMusicUsageDescription` added solely for `MusicUnderstanding`
- [ ] Asset-based sessions pass a `Sendable` `AVAsset` (such as `AVURLAsset`) and handle `.hasProtectedContent` and `.invalidAsset`
- [ ] Microphone input has a purpose string, recording authorization and an active recording session. Denial leaves file analysis available.
- [ ] Streaming sessions pass a non-throwing `AsyncSequence` (`Failure == Never`) of `AVReadOnlyAudioPCMBuffer` and clean up audio taps on termination
- [ ] `analyze(for:)` passes a non-empty `Set<AnalysisType>` scoped to required features
- [ ] Live metering consumes `session.loudnessResults` concurrently with `analyze(for:)` and reads `momentary.first` / `shortTerm.first` per update
- [ ] `beatsPerMinute` is unwrapped safely, and `KeyResult.Tonic` enharmonic spellings and `InstrumentActivityResult.Instrument` fixed categories (`.vocal`, `.drum`, `.bass`, `.other`) are handled accurately
- [ ] Each session runs one analysis. Cancellation calls `await session.cancel()` and stops the source.

## References

- [Music Understanding framework](https://sosumi.ai/documentation/musicunderstanding)
- [MusicUnderstandingSession](https://sosumi.ai/documentation/musicunderstanding/musicunderstandingsession)
- [MusicUnderstandingSession.loudnessResults](https://sosumi.ai/documentation/musicunderstanding/musicunderstandingsession/loudnessresults)
- [MusicUnderstandingSession.SessionResult](https://sosumi.ai/documentation/musicunderstanding/musicunderstandingsession/sessionresult)
- [MusicUnderstandingError](https://sosumi.ai/documentation/musicunderstanding/musicunderstandingerror)
- [Creating visuals with Music Understanding analysis results](https://sosumi.ai/documentation/musicunderstanding/create-visuals-using-musicunderstanding-analysis-results)
