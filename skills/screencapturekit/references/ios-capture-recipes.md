# ScreenCaptureKit iOS 27 Recipes and Availability Matrix

Focused recipes and platform availability reference for iOS and iPadOS 27+ ScreenCaptureKit integrations.

## Contents

- [Recording to File with SCRecordingOutput](#recording-to-file-with-screcordingoutput)
- [Rolling Clip Buffering with SCClipBufferingOutput](#rolling-clip-buffering-with-scclipbufferingoutput)
- [In-App Camera Overlay with SCVideoEffectOutput](#in-app-camera-overlay-with-scvideoeffectoutput)
- [Presenting SCRecordingEditor and Saving to Photos](#presenting-screcordingeditor-and-saving-to-photos)
- [iOS 27 vs. macOS API Availability Matrix](#ios-27-vs-macos-api-availability-matrix)

## Recording to File with SCRecordingOutput

Attach `SCRecordingOutput` before `startCapture()` to include the first frame. For a Record button on an active stream, attach it when the user taps the button. Remove it to end this segment or stop the whole stream. Wait for `recordingOutputDidFinishRecording(_:)` before reading final duration or size, presenting the editor or saving the file.

```swift
import AVFoundation
import ScreenCaptureKit

@MainActor
final class RecordingController: NSObject, SCRecordingOutputDelegate {
    private var recordingOutput: SCRecordingOutput?
    private var outputURL: URL?
    private let onFinish: (Result<URL, any Error>) -> Void

    init(onFinish: @escaping (Result<URL, any Error>) -> Void) {
        self.onFinish = onFinish
    }

    func attachRecording(to stream: SCStream, fileURL: URL, mixMicWithSystemAudio: Bool = true) throws {
        guard recordingOutput == nil else { throw SCStreamError(.invalidParameter) }
        let config = SCRecordingOutputConfiguration()
        config.outputURL = fileURL
        guard config.availableOutputFileTypes.contains(.mp4) else {
            throw SCStreamError(.notSupported)
        }
        config.outputFileType = .mp4
        if config.availableVideoCodecTypes.contains(.hevc) {
            config.videoCodecType = .hevc
        }
        config.mixesAudioWithMicrophone = mixMicWithSystemAudio

        let output = SCRecordingOutput(configuration: config, delegate: self)
        try stream.addRecordingOutput(output)
        recordingOutput = output
        outputURL = fileURL
    }

    func finishRecording(on stream: SCStream) throws {
        guard let output = recordingOutput else {
            throw SCStreamError(.attemptToStopStreamState)
        }
        try stream.removeRecordingOutput(output)
    }

    nonisolated func recordingOutputDidFinishRecording(_ output: SCRecordingOutput) {
        let id = ObjectIdentifier(output)
        Task { @MainActor in self.finish(id: id, error: nil) }
    }

    nonisolated func recordingOutput(_ output: SCRecordingOutput, didFailWithError error: any Error) {
        let id = ObjectIdentifier(output)
        Task { @MainActor in self.finish(id: id, error: error) }
    }

    private func finish(id: ObjectIdentifier, error: (any Error)?) {
        guard let output = recordingOutput, ObjectIdentifier(output) == id,
              let url = outputURL else { return }
        recordingOutput = nil
        outputURL = nil
        if let error {
            onFinish(.failure(error))
        } else {
            onFinish(.success(url))
        }
    }
}
```

Retain the controller until `onFinish`, including when the stream ends
without an explicit stop request. Disable repeated stops during finalization.
A failed attachment or removal throws to the caller. If starting the stream
fails, discard that recording controller and handle the failed start directly.
Keep the file in place until every consumer releases it.

For HDR recording on iOS 27, initialize `SCStreamConfiguration(preset: .captureHDRRecordingPreservedSDRHDR10)` instead of manually combining raw HDR dynamic range flags with `SCRecordingOutput`.

## Rolling Clip Buffering with SCClipBufferingOutput

Attach `SCClipBufferingOutput` only after `startCapture()` succeeds. Exports run asynchronously without interrupting buffering, and export duration is capped at 15 seconds.

```swift
import ScreenCaptureKit

final class ClipBufferController: NSObject, SCClipBufferingOutputDelegate {
    private var clipOutput: SCClipBufferingOutput?

    func startBuffering(on stream: SCStream) throws {
        guard stream.isCapturing else {
            throw SCStreamError(.attemptToStartStreamState)
        }
        let output = SCClipBufferingOutput(delegate: self)
        try stream.addClipBufferingOutput(output)
        clipOutput = output
    }

    func exportRecentClip(to destinationURL: URL, seconds: TimeInterval) async throws {
        guard let output = clipOutput else {
            throw SCStreamError(.invalidParameter)
        }
        let clampedDuration = min(max(seconds, 1), 15)
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, any Error>) in
            output.exportClip(to: destinationURL, duration: clampedDuration) { error in
                if let error {
                    continuation.resume(throwing: error)
                } else {
                    continuation.resume()
                }
            }
        }
    }

    func stopBuffering(on stream: SCStream) throws {
        guard let output = clipOutput else { return }
        try stream.removeClipBufferingOutput(output)
        clipOutput = nil
    }
}
```

## In-App Camera Overlay with SCVideoEffectOutput

`SCVideoEffectOutput` is available only on iOS 27+ and only for streams started via `presentForCurrentApplication()` when `filter.isCameraEnabled` is `true`. The framework manages the preview overlay on the app's key window, and you can switch cameras while active by assigning `effectOutput.cameraDevice`.

```swift
import AVFoundation
import ScreenCaptureKit

func attachInAppCameraOverlay(to stream: SCStream, filter: SCContentFilter) throws -> SCVideoEffectOutput? {
    guard filter.isCameraEnabled,
          let frontCamera = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .front) else {
        return nil
    }
    let effectOutput = SCVideoEffectOutput(cameraDevice: frontCamera)
    try stream.addVideoEffectOutput(effectOutput)
    return effectOutput
}
```

Ensure `NSCameraUsageDescription` is in `Info.plist` and handle `outputVideoEffectDidStart(for:)`, `outputVideoEffectDidStop(for:)`, and `outputVideoEffectDidFail(for:withError:)` on `SCStreamDelegate`.

## Presenting SCRecordingEditor and Saving to Photos

Bind a completed file URL to [`.recordingEditor(_:)`](https://sosumi.ai/documentation/swiftui/view/recordingeditor(_:)). The system editor offers preview, editing and saving to Photos. SwiftUI resets the binding to `nil` on dismissal. Keep the source URL separately. The editor does not return an edited file URL. If the app needs its own copy of a chosen range, export that range separately.

```swift
import ScreenCaptureKit
import SwiftUI

struct RecordingScreen: View {
    let recordingURL: URL
    @State private var finishedRecordingURL: URL?

    var body: some View {
        Button("Review Last Recording") { finishedRecordingURL = recordingURL }
            .recordingEditor($finishedRecordingURL)
    }
}
```

In UIKit, retain the presenter for the scene. The editor’s [delegate](https://sosumi.ai/documentation/screencapturekit/screcordingeditor/delegate) is weak. Keep one editor until dismissal or failure and ignore callbacks from older presentations.

```swift
import ScreenCaptureKit
import UIKit

@MainActor
final class EditorPresenter: NSObject, SCRecordingEditorDelegate {
    private var editor: SCRecordingEditor?
    private let onError: @MainActor (any Error) -> Void

    init(onError: @escaping @MainActor (any Error) -> Void) {
        self.onError = onError
    }

    func present(url: URL, in windowScene: UIWindowScene) {
        guard editor == nil else { return }
        let editor = SCRecordingEditor(url: url)
        editor.delegate = self
        self.editor = editor
        let id = ObjectIdentifier(editor)
        editor.present(from: windowScene) { [weak self] error in
            guard let error else { return }
            Task { @MainActor in self?.finish(id, error: error) }
        }
    }

    nonisolated func recordingEditorDidDismiss(_ editor: SCRecordingEditor) {
        let id = ObjectIdentifier(editor)
        Task { @MainActor in self.finish(id, error: nil) }
    }

    nonisolated func recordingEditor(_ editor: SCRecordingEditor, didFailWithError error: any Error) {
        let id = ObjectIdentifier(editor)
        Task { @MainActor in self.finish(id, error: error) }
    }

    private func finish(_ id: ObjectIdentifier, error: (any Error)?) {
        guard let active = editor, ObjectIdentifier(active) == id else { return }
        editor = nil
        if let error { onError(error) }
    }
}
```

Offer a direct app save only if needed. Declare `NSPhotoLibraryAddUsageDescription` and request `.addOnly`. Wait for the editor to dismiss before moving the file. Use `shouldMoveFile = true` only when transferring a temporary file that no other consumer needs. If access is denied or the write fails, let the user retry or discard it.

```swift
import Photos

func saveRecordingToPhotos(at fileURL: URL) async throws {
    let status = await PHPhotoLibrary.requestAuthorization(for: .addOnly)
    guard status == .authorized || status == .limited else { throw CocoaError(.fileWriteNoPermission) }

    try await PHPhotoLibrary.shared().performChanges {
        let options = PHAssetResourceCreationOptions()
        options.shouldMoveFile = true
        let request = PHAssetCreationRequest.forAsset()
        request.addResource(with: .video, fileURL: fileURL, options: options)
    }
}
```

## iOS 27 vs. macOS API Availability Matrix

The iOS column reflects the iPhoneOS 27.2 SDK headers.

| Symbol / Member | iOS 27 | macOS | Notes |
|---|---|---|---|
| `SCContentSharingPicker.shared` | Yes | 14.0+ | Sole way to obtain `SCContentFilter` on iOS |
| `SCContentSharingPicker.isAvailable` | Yes | 27.0+ | Check before offering capture controls |
| `SCContentSharingPicker.present()` | Yes | 14.0+ | Full-display capture on iOS (unavailable on tvOS) |
| `SCContentSharingPicker.presentForCurrentApplication()` | Yes | Unavailable | In-app capture only (iOS, visionOS, tvOS 27+) |
| `SCContentSharingPicker.present(for:)` / `maximumStreamCount` | Unavailable | 14.0+ | macOS / Mac Catalyst only |
| `SCContentSharingPickerConfiguration.showsMicrophoneControl` | Yes | Unavailable | iOS 27+, visionOS 27+ |
| `SCContentSharingPickerConfiguration.showsCameraControl` | Yes | Unavailable | iOS 27+ only and limited to the in-app picker |
| `SCContentSharingPickerConfiguration.allowedPickerModes` / `excluded*` | Unavailable | 14.0+ | macOS / Mac Catalyst only |
| `SCShareableContent`, `SCDisplay`, `SCWindow`, `SCRunningApplication` | Unavailable | 12.3+ | macOS / Mac Catalyst only |
| `SCContentFilter` manual `init(...)` / `included*` / `includeMenuBar` | Unavailable | 12.3+ / 14.2+ / 15.2+ | macOS / Mac Catalyst only |
| `SCContentFilter.isMicrophoneEnabled` | Yes | 27.0+ | Read-only state chosen in picker (unavailable on tvOS) |
| `SCContentFilter.isCameraEnabled` | Yes | Unavailable | iOS 27+ only |
| `SCStream.updateContentFilter(_:)` / `updateConfiguration(_:)` | Unavailable | 12.3+ | Recreate `SCStream` on iOS |
| `SCStreamConfiguration.width` / `height` | Yes | 12.3+ | Defaults to and caps at native resolution on iOS |
| `SCStreamConfiguration.capturesAudio` / `sampleRate` / `channelCount` / `excludesCurrentProcessAudio` | Yes | 13.0+ | Available across iOS, macOS, tvOS, visionOS |
| `SCStreamConfiguration.captureDynamicRange` | Yes (`.sdr`, `.hdrCanonicalDisplay`) | 15.0+ | `.hdrLocalDisplay` is macOS / Mac Catalyst only |
| `SCStreamConfiguration.Preset.captureHDRRecordingPreservedSDRHDR10` | Yes | 26.0+ | Only `Preset` case available on iOS |
| `SCStreamConfiguration.captureMicrophone` / `minimumFrameInterval` / `pixelFormat` / `queueDepth` / `sourceRect` | Unavailable | 12.3+ / 15.0+ | macOS / Mac Catalyst only |
| `SCScreenshotManager` / `SCScreenshotConfiguration` / `SCScreenshotOutput` | Unavailable | 14.0+ / 26.0+ | macOS / Mac Catalyst only |
| `SCRecordingOutput` / `SCRecordingOutputConfiguration.mixesAudioWithMicrophone` | Yes | 15.0+ / 27.0+ | One active recording output per stream |
| `SCClipBufferingOutput` | Yes | 27.0+ | Max 15s rolling buffer. Attach after `startCapture()` |
| `SCVideoEffectOutput` | Yes | Unavailable | iOS 27+ only and limited to in-app capture streams |
| `SCRecordingEditor` / `.recordingEditor(_:)` | Yes | 27.0+ | `SCRecordingEditor.Mode` is tvOS 27+ only |
| `SCStreamFrameInfo.videoOrientation` | Yes | 27.0+ | Follows `CGImagePropertyOrientation` |
| `SCStreamError.missingEntitlements` (`-3803`) | Yes | 12.3+ | Check signing and provisioning |
| `SCStreamError.missingBackgroundMode` (`-3824`) | Yes | Unavailable | iOS / visionOS / tvOS 27+ |
