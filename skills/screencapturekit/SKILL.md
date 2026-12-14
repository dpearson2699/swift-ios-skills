---
name: screencapturekit
description: "Capture, stream, record, and clip iOS and iPadOS screen content and audio with ScreenCaptureKit on iOS 27+. Use when presenting SCContentSharingPicker, streaming frames with SCStream, recording with SCRecordingOutput or SCClipBufferingOutput, adding SCVideoEffectOutput camera overlays, or migrating deprecated ReplayKit code."
---

# ScreenCaptureKit (iOS 27+)

Capture and record screen video, system audio, and microphone audio on iOS and iPadOS 27+ without a ReplayKit broadcast upload extension. ScreenCaptureKit replaces ReplayKit (`RPScreenRecorder`, `RPPreviewViewController`, `RPBroadcast*`), which is deprecated in iOS 27.0.

Load [references/ios-capture-recipes.md](references/ios-capture-recipes.md) for complete `SCRecordingOutput`, `SCClipBufferingOutput`, `SCRecordingEditor`, and full iOS vs. macOS API availability tables.

## Contents

- [Platform Model and iOS Capabilities](#platform-model-and-ios-capabilities)
- [Privacy, Background Modes, and Entitlements](#privacy-background-modes-and-entitlements)
- [Presenting SCContentSharingPicker](#presenting-sccontentsharingpicker)
- [Starting and Managing SCStream](#starting-and-managing-scstream)
- [Recording, Rolling Clips, and Camera Overlay](#recording-rolling-clips-and-camera-overlay)
- [Migrating from ReplayKit and Sibling Boundaries](#migrating-from-replaykit-and-sibling-boundaries)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Platform Model and iOS Capabilities

ScreenCaptureKit is available on iOS 27.0+, iPadOS 27.0+, tvOS 27.0+, visionOS 27.0+, Mac Catalyst 18.2+, and macOS 12.3+, but the iOS surface is strictly consent-driven and narrower than macOS.

Xcode 27.2 omits `ScreenCaptureKit` from the iOS Simulator SDK. Wrap imports and capture types in `#if canImport(ScreenCaptureKit)`, then use `#available(iOS 27, *)` for runtime selection. Keep the capture UI testable with an injected stream in Simulator.

**Capture sources on iOS 27**
- **Full display** via `SCContentSharingPicker.shared.present()` (requires user confirmation in the system picker each session).
- **Current app only** via `SCContentSharingPicker.shared.presentForCurrentApplication()`, limiting capture to windows and layers owned by your app.
- **System/app audio** (`SCStreamConfiguration.capturesAudio`, `excludesCurrentProcessAudio`, `sampleRate`, `channelCount`) and **microphone audio** only when the user enables the picker's microphone toggle (`filter.isMicrophoneEnabled`).
- **In-app camera overlay** via `SCVideoEffectOutput` when capturing the current application and `filter.isCameraEnabled` is `true`.

**Features limited to macOS and Mac Catalyst**
- `SCShareableContent`, `SCDisplay`, `SCWindow`, `SCRunningApplication`, and `SCShareableContentInfo` (iOS apps cannot enumerate windows, displays, or other apps).
- All manual `SCContentFilter` initializers (`init(desktopIndependentWindow:)`, `init(display:...)`). Filters on iOS come exclusively from `SCContentSharingPickerObserver`.
- `SCScreenshotManager`, `SCScreenshotConfiguration`, and `SCScreenshotOutput`.
- `SCStream.updateContentFilter(_:)` and `SCStream.updateConfiguration(_:)` (tear down and create a new `SCStream` instead).
- `SCContentSharingPickerMode`, `SCContentSharingPicker.maximumStreamCount`, `present(for:)`, and `present(for:using:)`.
- `SCStreamConfiguration.captureMicrophone` and most desktop properties (`minimumFrameInterval`, `pixelFormat`, `queueDepth`, `sourceRect`, `destinationRect`, `showsCursor`, `captureResolution`, `scalesToFit`, `colorSpaceName`).

## Privacy, Background Modes, and Entitlements

Provision the iOS app for **Screen Recording**. The [Apple sample](https://sosumi.ai/documentation/screencapturekit/capturing-screen-content-on-ios) sets `com.apple.developer.screen-recording` to `true` and its README calls for a signing team. Verify that the provisioning profile and the signed app include it on a physical device. Check signing first for [`SCStreamError.missingEntitlements`](https://sosumi.ai/documentation/screencapturekit/scstreamerror/code/missingentitlements) (`-3803`). The separate `com.apple.developer.persistent-content-capture` entitlement is for approved VNC apps on macOS 14.4+.

Configure `Info.plist` for the capture paths the app offers. Verify prompts on device, since the downloadable sample omits some keys described in Apple’s documentation.

| Key or mode | When to include it |
|---|---|
| `NSScreenCaptureUsageDescription` | Explain why the app captures content, as the [framework overview](https://sosumi.ai/documentation/screencapturekit) directs |
| `UIBackgroundModes` (`screen-capture`) | For full-display capture across app switches. Missing it stops the stream with `SCStreamError.missingBackgroundMode` (`-3824`) |
| `UIBackgroundModes` (`audio`) | For background microphone samples, paired with an active `AVAudioSession` in `.playAndRecord` |
| `NSMicrophoneUsageDescription` | When the app uses microphone input, including background narration |
| `NSCameraUsageDescription` | For the in-app `SCVideoEffectOutput` camera overlay |
| `NSPhotoLibraryAddUsageDescription` | When the app writes completed recordings or clips directly to Photos with `.addOnly` access |

Before presenting the picker, verify `SCContentSharingPicker.shared.isAvailable` is `true`.

## Presenting SCContentSharingPicker

Use one owner for the shared picker and present one request at a time.
Keep the observer alive and give each presentation its own observer or ID
so stale callbacks cannot close a newer session. A false return here means
capture is unavailable. Let the user continue without recording.

```swift
import ScreenCaptureKit

enum CaptureScope: Sendable {
    case fullDisplay
    case currentApplication
}

@MainActor
func presentSharingPicker(
    scope: CaptureScope,
    allowMicrophone: Bool,
    allowCamera: Bool,
    observer: any SCContentSharingPickerObserver
) -> Bool {
    let picker = SCContentSharingPicker.shared
    guard picker.isAvailable else { return false }

    var pickerConfig = SCContentSharingPickerConfiguration()
    pickerConfig.showsMicrophoneControl = allowMicrophone
    if scope == .currentApplication {
        pickerConfig.showsCameraControl = allowCamera
    }

    picker.defaultConfiguration = pickerConfig
    picker.add(observer)
    picker.isActive = true

    switch scope {
    case .fullDisplay:
        picker.present()
    case .currentApplication:
        picker.presentForCurrentApplication()
    }
    return true
}

@MainActor
func releaseSharingPicker(observer: any SCContentSharingPickerObserver) {
    let picker = SCContentSharingPicker.shared
    picker.remove(observer)
    picker.isActive = false
}
```

Handle `didUpdateWith`, `didCancelFor`, and
`contentSharingPickerStartDidFailWithError(_:)` on the main actor.
Cancel and failure both end the request. Release the picker only if this
presentation still owns it.

## Starting and Managing SCStream

For each accepted filter, stop the previous stream before starting a new one.
For background microphone capture, first activate `AVAudioSession` with
`.playAndRecord`. Respect both the app’s requested scope and the person’s
microphone choice. Here is the sample-buffer path for streaming.

```swift
import CoreMedia
import ScreenCaptureKit

@MainActor
func makeStream(
    filter: SCContentFilter,
    delegate: any SCStreamDelegate,
    output: any SCStreamOutput,
    queue: DispatchQueue,
    systemAudio: Bool,
    allowMicrophone: Bool
) throws -> SCStream {
    let config = SCStreamConfiguration()
    config.capturesAudio = systemAudio
    let stream = SCStream(filter: filter, configuration: config, delegate: delegate)
    try stream.addStreamOutput(output, type: .screen, sampleHandlerQueue: queue)
    if systemAudio {
        try stream.addStreamOutput(output, type: .audio, sampleHandlerQueue: queue)
    }
    if allowMicrophone && filter.isMicrophoneEnabled {
        try stream.addStreamOutput(output, type: .microphone, sampleHandlerQueue: queue)
    }
    return stream
}
```

1. Retain the delegate and stream before `try await stream.startCapture()`.
   Serialize start and stop. After each suspension verify that the session
   is still current. Stop a late successful start if its request was cancelled.
2. In `stream(_:didOutputSampleBuffer:of:)` forward audio tracks separately.
   Ignore stale streams and process only complete screen frames.
3. On normal stop, await `stream.stopCapture()`. In `stream(_:didStopWithError:)`,
   verify `activeStream === stream` before clearing state. On every exit,
   including failed setup, release the observer and stream, deactivate audio
   only if this session activated it, and surface errors to the caller.

```swift
nonisolated func isCompleteScreenFrame(_ sampleBuffer: CMSampleBuffer) -> Bool {
    guard sampleBuffer.isValid,
          let attachments = CMSampleBufferGetSampleAttachmentsArray(
              sampleBuffer,
              createIfNecessary: false
          ) as? [[SCStreamFrameInfo: Any]],
          let rawStatus = attachments.first?[.status] as? Int else {
        return false
    }
    return SCFrameStatus(rawValue: rawStatus) == .complete
}
```

On iOS 27, `SCStreamConfiguration` defaults `width` and `height` to the captured content's native resolution (values above native are capped). Check `SCStreamFrameInfo.videoOrientation` (new in iOS 27) when orientation matters, and avoid `.dirtyRects`, `.boundingRect`, and `.presenterOverlayContentRect`, which are unavailable on iOS.

## Recording, Rolling Clips, and Camera Overlay

- **Record to a file.** Configure `SCRecordingOutputConfiguration.outputURL` and check `availableVideoCodecTypes` and `availableOutputFileTypes` before choosing a codec and container. `mixesAudioWithMicrophone` defaults to `true`. Set it to `false` for separate tracks. [Attach one recording output](https://sosumi.ai/documentation/screencapturekit/scstream/addrecordingoutput(_:)) before `startCapture()` to include the first sample, or attach it to a running stream to begin a segment on demand.
- **Finish the recording.** Remove the output or stop capture. Wait for `recordingOutputDidFinishRecording(_:)` before previewing, moving or sharing the file. Handle recording and stream failures so no caller waits indefinitely.
- **Keep a rolling clip.** Attach one `SCClipBufferingOutput` after capture starts. Export up to 15 seconds with `exportClip(to:duration:completionHandler:)` while buffering continues.
- **Overlay the front camera.** Use `SCVideoEffectOutput(cameraDevice:)` with `stream.addVideoEffectOutput(_:)` only for `presentForCurrentApplication()` and `filter.isCameraEnabled`. The framework manages the preview in the key window. Observe `outputVideoEffectDidStart(for:)`, `outputVideoEffectDidStop(for:)` and `outputVideoEffectDidFail(for:withError:)` on the stream delegate.
- **Review the result.** Import `SwiftUI` and `ScreenCaptureKit` and present `.recordingEditor($recordingURL)` with an optional file URL. In UIKit, retain `SCRecordingEditor(url:)` through dismissal or failure. `SCRecordingEditor.Mode` is tvOS-only. Keep the source file in place while the editor is open.

Load [references/ios-capture-recipes.md](references/ios-capture-recipes.md) for complete Swift snippets covering `SCRecordingOutput` finalization, `SCClipBufferingOutput`, `SCVideoEffectOutput`, and `SCRecordingEditor`.

## Migrating from ReplayKit and Sibling Boundaries

In iOS 27.0, `RPScreenRecorder`, `RPPreviewViewController`, and `RPBroadcast*` are deprecated in favor of ScreenCaptureKit.

| Deprecated ReplayKit API | iOS 27 ScreenCaptureKit Replacement |
|---|---|
| `RPSystemBroadcastPickerView` + Broadcast Upload Extension | `SCContentSharingPicker.shared.present()` + `UIBackgroundModes` (`screen-capture`) in the main app |
| `RPScreenRecorder.startRecording` / `stopRecording` | `SCStream` + `SCRecordingOutput` |
| `RPScreenRecorder.startCapture` | `SCStream` + `SCStreamOutput` |
| `RPScreenRecorder.startClipBuffering` / `exportClip` | `SCStream` + `SCClipBufferingOutput` |
| `RPPreviewViewController` | `SCRecordingEditor` or SwiftUI `.recordingEditor(_:)` |
| `RPScreenRecorder.cameraPreviewView` / `cameraPosition` | `SCVideoEffectOutput(cameraDevice:)` (in-app capture only) |

Use ReplayKit only inside `#available` fallback paths when your deployment target still supports iOS 26 or earlier.

- Hand off standalone camera capture (`AVCaptureSession`), Photos library browsing, and `PhotosPicker` workflows to `photokit`. Only request `PHPhotoLibrary.requestAuthorization(for: .addOnly)` when saving finished recordings or clips to Photos.
- Hand off custom video playback UI, Picture-in-Picture, and AirPlay routing of exported files to `avkit`.

## Common Mistakes

- **Calling `SCShareableContent` or manual `SCContentFilter` initializers on iOS.** They are `API_UNAVAILABLE(ios)`. Obtain filters solely through `SCContentSharingPicker.shared` and `SCContentSharingPickerObserver`.
- **Setting `SCStreamConfiguration.captureMicrophone` on iOS.** That property is macOS/Mac Catalyst only. Enable `pickerConfig.showsMicrophoneControl = true` and inspect `filter.isMicrophoneEnabled`.
- **Calling `updateContentFilter(_:)` or `updateConfiguration(_:)` on iOS.** Both are unavailable on iOS. Stop the current stream and construct a new `SCStream`.
- **Omitting `screen-capture` in `UIBackgroundModes` for full-display capture.** Backgrounding the app terminates capture with `SCStreamError.missingBackgroundMode` (`-3824`).
- **Attaching `SCVideoEffectOutput` to a full-display stream.** Camera overlay is restricted to `presentForCurrentApplication()` streams and fails with `SCStreamError.notSupported` otherwise.
- **Starting a rolling buffer before capture.** Wait for `startCapture()` to succeed. A file recording can start with the stream or later, but it cannot recover frames from before attachment.
- **Treating every `CMSampleBuffer` callback as a renderable frame.** Check `SCStreamFrameInfo.status` equals `.complete` before processing `.screen` buffers (`.idle`, `.blank`, `.suspended`, and `.stopped` carry no new frame).
- **Forgetting `picker.isActive = true` before `present()`.** The system picker will silently refuse to appear when inactive.

## Review Checklist

- [ ] Check `com.apple.developer.screen-recording` in the signed app and profile. Test consent, capture, errors and teardown on an iOS 27 device and the fallback UI in Simulator.
- [ ] `SCContentSharingPicker.shared.isAvailable` checked before offering capture UI
- [ ] `picker.add(observer)` and `picker.isActive = true` set before `present()` or `presentForCurrentApplication()`
- [ ] No macOS-only APIs (`SCShareableContent`, `SCScreenshotManager`, `captureMicrophone`, `updateConfiguration`, manual `SCContentFilter` inits) compiled into iOS paths
- [ ] `UIBackgroundModes` includes `screen-capture` for full-display capture, plus `audio` and active `.playAndRecord` `AVAudioSession` for background microphone capture
- [ ] Include `NSScreenCaptureUsageDescription` and usage descriptions for the requested microphone, camera and Photos access.
- [ ] Microphone output attached only when `filter.isMicrophoneEnabled` is `true`
- [ ] `SCVideoEffectOutput` used only on in-app (`presentForCurrentApplication()`) streams when `filter.isCameraEnabled` is `true`
- [ ] Attach `SCRecordingOutput` before `startCapture()` if the first frame matters. Wait for `recordingOutputDidFinishRecording(_:)` before use.
- [ ] `SCClipBufferingOutput` added only after capture starts, with export duration capped at 15 seconds
- [ ] Handle `.missingEntitlements`, `.missingBackgroundMode` and `.insufficientStorage` on failure. Handle `.userStopped` and `.systemStoppedStream` in `stream(_:didStopWithError:)`.
- [ ] `.screen` sample buffers filtered for `SCFrameStatus.complete`
- [ ] Singleton picker observer removed (`picker.remove(observer)` and `isActive = false`) and `activeStream` released on cancel, stop, and errors
- [ ] `.audio` output attached when streaming system audio buffers, setup errors surfaced without `try?`, and stale picker/stream callbacks ignored
- [ ] Direct Photos writes use `.addOnly`. Move or delete a temporary file only after all consumers finish.

## References

- Read [references/ios-capture-recipes.md](references/ios-capture-recipes.md) for iOS capture recipes and the full iOS vs. macOS API availability matrix.
- [ScreenCaptureKit](https://sosumi.ai/documentation/screencapturekit)
- [Capturing screen content on iOS](https://sosumi.ai/documentation/screencapturekit/capturing-screen-content-on-ios)
- [SCContentSharingPicker](https://sosumi.ai/documentation/screencapturekit/sccontentsharingpicker)
- [SCContentSharingPickerConfiguration](https://sosumi.ai/documentation/screencapturekit/sccontentsharingpickerconfiguration-swift.struct)
- [SCContentSharingPickerObserver](https://sosumi.ai/documentation/screencapturekit/sccontentsharingpickerobserver)
- [SCContentFilter](https://sosumi.ai/documentation/screencapturekit/sccontentfilter)
- [SCStream](https://sosumi.ai/documentation/screencapturekit/scstream)
- [SCStreamConfiguration](https://sosumi.ai/documentation/screencapturekit/scstreamconfiguration)
- [SCRecordingOutput](https://sosumi.ai/documentation/screencapturekit/screcordingoutput)
- [SCClipBufferingOutput](https://sosumi.ai/documentation/screencapturekit/scclipbufferingoutput)
- [SCVideoEffectOutput](https://sosumi.ai/documentation/screencapturekit/scvideoeffectoutput)
- [SCRecordingEditor](https://sosumi.ai/documentation/screencapturekit/screcordingeditor)
- [View.recordingEditor(_:)](https://sosumi.ai/documentation/swiftui/view/recordingeditor(_:))
- [SCStreamError](https://sosumi.ai/documentation/screencapturekit/scstreamerror)
