# Camera Capture

Use sections 1–3 together for still photos. Section 4 is an independent movie recorder. For a scanner, use sections 1, 2 and 7, keeping the controller extension in the same Swift file as the controller. These examples assume an iOS 26+ app with `NSCameraUsageDescription`. Test capture on a physical device.

## Contents

- [1. Complete Camera Manager with Photo Capture](#1-complete-camera-manager-with-photo-capture)
- [2. Camera Preview (UIViewRepresentable)](#2-camera-preview-uiviewrepresentable)
- [3. Complete Camera Screen in SwiftUI](#3-complete-camera-screen-in-swiftui)
- [4. Video Recording](#4-video-recording)
- [5. Flash and Torch Control](#5-flash-and-torch-control)
- [6. Focus and Exposure](#6-focus-and-exposure)
- [7. Barcode and QR Code Scanning](#7-barcode-and-qr-code-scanning)
- [8. Camera Preview Orientation](#8-camera-preview-orientation)
- [9. Dual Camera and Device Discovery](#9-dual-camera-and-device-discovery)
- [10. Restricting Scan Region](#10-restricting-scan-region)

## 1. Complete Camera Manager with Photo Capture

Give one screen visit one controller. It requests authorization, configures the graph and owns [session startup](https://sosumi.ai/documentation/avfoundation/avcapturesession/startrunning()) and teardown on its serial queue. No suspension occurs between `beginConfiguration()` and `commitConfiguration()`. Discard the controller on failure or dismissal.

Keep one shutter request in flight. The delegate stores processed bytes and delivers a single result at the [final capture callback](https://sosumi.ai/documentation/avfoundation/avcapturephotocapturedelegate/photooutput(_:didfinishcapturefor:error:)). Ending the view task stops the session and closes the stream. A late result cannot enter the next visit’s stream.

```swift
import AVFoundation
import Foundation
import Synchronization

nonisolated enum CameraError: LocalizedError {
    case denied, unavailable, configuration, failedToStart

    var errorDescription: String? {
        switch self {
        case .denied: "Camera access is unavailable. Check your privacy settings."
        case .unavailable: "No compatible camera is available."
        case .configuration: "The camera could not be configured."
        case .failedToStart: "The camera did not start."
        }
    }
}

actor CaptureSessionController {
    private let queue = DispatchSerialQueue(label: "camera.capture")
    private let session: AVCaptureSession
    private var videoInput: AVCaptureDeviceInput?
    private var photoOutput: AVCapturePhotoOutput?
    private var photoDelegate: PhotoCaptureDelegate?
    private var results: AsyncStream<Data?>.Continuation?
    private var used = false

    nonisolated var unownedExecutor: UnownedSerialExecutor {
        queue.asUnownedSerialExecutor()
    }

    init(session: sending AVCaptureSession) {
        self.session = session
    }

    private func configure(
        output: AVCaptureOutput, preset: AVCaptureSession.Preset
    ) async throws {
        guard !used else { throw CameraError.configuration }
        used = true
        try Task.checkCancellation()
        guard await AVCaptureDevice.requestAccess(for: .video) else {
            throw CameraError.denied
        }
        try Task.checkCancellation()
        guard let camera = AVCaptureDevice.default(
            .builtInWideAngleCamera, for: .video, position: .back
        ) else { throw CameraError.unavailable }
        let input = try AVCaptureDeviceInput(device: camera)

        session.beginConfiguration()
        defer { session.commitConfiguration() }
        guard session.canSetSessionPreset(preset) else { throw CameraError.configuration }
        session.sessionPreset = preset
        guard session.canAddInput(input) else { throw CameraError.configuration }
        session.addInput(input)
        guard session.canAddOutput(output) else {
            session.removeInput(input)
            throw CameraError.configuration
        }
        session.addOutput(output)
        videoInput = input
    }

    private func start() throws {
        try Task.checkCancellation()
        session.startRunning()
        guard session.isRunning else { throw CameraError.failedToStart }
    }

    func runPhotos(
        ready: @MainActor @Sendable () -> Void,
        receive: @MainActor @Sendable (Data?) -> Void
    ) async throws {
        let output = AVCapturePhotoOutput()
        try await configure(output: output, preset: .photo)
        output.maxPhotoQualityPrioritization = .quality
        photoOutput = output
        let (frames, sink) = AsyncStream<Data?>.makeStream(bufferingPolicy: .bufferingOldest(1))
        results = sink
        defer {
            session.stopRunning()
            sink.finish()
            results = nil
            photoDelegate = nil
            photoOutput = nil
        }
        try start()
        try Task.checkCancellation()
        await ready()
        for await data in frames {
            try Task.checkCancellation()
            photoDelegate = nil
            await receive(data)
        }
    }

    func capturePhoto(flashMode: AVCaptureDevice.FlashMode) -> Bool {
        guard session.isRunning, photoDelegate == nil,
              let output = photoOutput, let results,
              let connection = output.connection(with: .video),
              connection.isEnabled, connection.isActive else { return false }

        let settings = AVCapturePhotoSettings()
        if output.supportedFlashModes.contains(flashMode) {
            settings.flashMode = flashMode
        }
        settings.photoQualityPrioritization = .quality
        let delegate = PhotoCaptureDelegate { data in
            results.yield(data)
        }
        photoDelegate = delegate
        output.capturePhoto(with: settings, delegate: delegate)
        return true
    }

    func switchCamera() throws {
        guard session.isRunning, photoOutput != nil, photoDelegate == nil, let previous = videoInput else {
            throw CameraError.unavailable
        }
        let position: AVCaptureDevice.Position = previous.device.position == .back ? .front : .back
        guard let camera = AVCaptureDevice.default(
            .builtInWideAngleCamera, for: .video, position: position
        ) else { throw CameraError.unavailable }
        let input = try AVCaptureDeviceInput(device: camera)
        session.beginConfiguration()
        defer { session.commitConfiguration() }
        session.removeInput(previous)
        guard session.canAddInput(input) else {
            if session.canAddInput(previous) {
                session.addInput(previous)
            } else {
                videoInput = nil
                results?.finish()
            }
            throw CameraError.configuration
        }
        session.addInput(input)
        videoInput = input
    }
}

private nonisolated final class PhotoCaptureDelegate: NSObject, AVCapturePhotoCaptureDelegate, Sendable {
    private let onFinish: @Sendable (Data?) -> Void
    private let photoData = Mutex<Data?>(nil)

    init(onFinish: @escaping @Sendable (Data?) -> Void) {
        self.onFinish = onFinish
    }

    func photoOutput(
        _ output: AVCapturePhotoOutput,
        didFinishProcessingPhoto photo: AVCapturePhoto,
        error: (any Error)?
    ) {
        if error == nil, let data = photo.fileDataRepresentation() {
            photoData.withLock { $0 = data }
        }
    }

    func photoOutput(
        _ output: AVCapturePhotoOutput,
        didFinishCaptureFor resolvedSettings: AVCaptureResolvedPhotoSettings,
        error: (any Error)?
    ) {
        let data = photoData.withLock { current -> Data? in
            let value = current
            current = nil
            return value
        }
        onFinish(error == nil ? data : nil)
    }
}
```

For a specific resolution, choose a size from `device.activeFormat.supportedMaxPhotoDimensions`, set `output.maxPhotoDimensions` and choose a supported value within that limit on each `AVCapturePhotoSettings`. Recheck the size and flash mode after switching cameras.

---

## 2. Camera Preview (UIViewRepresentable)

[Apple’s AVCam sample](https://sosumi.ai/documentation/avfoundation/avcam-building-a-camera-app) uses a preview source and target to separate presentation from capture. The downloaded sample also uses `@preconcurrency import AVFoundation`. In the iOS 27.2 SDK, neither `AVCaptureSession` nor `AVCaptureVideoPreviewLayer` conforms to `Sendable`.

Here the main actor attaches an empty session once, before transferring control to the capture actor. The private view’s `layerClass` guarantees the cast. The layer retains the session, so `sending` alone cannot enforce exclusive access through Objective-C. Keep the layer private. Never retrieve its session to reconfigure, start or stop it. Mount each preview in one view hierarchy.

```swift
import AVFoundation
import SwiftUI
import UIKit

@MainActor
final class Camera {
    let controller: CaptureSessionController
    private let view: PreviewView

    init() {
        let view = PreviewView()
        let session = AVCaptureSession()
        let layer = view.layer as! AVCaptureVideoPreviewLayer
        layer.videoGravity = .resizeAspectFill
        layer.session = session
        self.view = view
        controller = CaptureSessionController(session: session)
    }

    var preview: some View {
        CameraPreview(view: view).id(ObjectIdentifier(self))
    }

    private final class PreviewView: UIView {
        override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
    }

    private struct CameraPreview: UIViewRepresentable {
        let view: PreviewView

        func makeUIView(context: Context) -> PreviewView { view }
        func updateUIView(_ uiView: PreviewView, context: Context) {}
    }
}
```

---

## 3. Complete Camera Screen in SwiftUI

Create the camera when a screen task begins. A fresh identity keeps the preview paired with its controller. If authorization finishes after dismissal, cancellation prevents startup. The capture loop owns cleanup even if cancellation arrives during the blocking start.

```swift
import SwiftUI
import UIKit
import AVFoundation

struct CameraScreen: View {
    @State private var camera: Camera?
    @State private var ready = false
    @State private var capturing = false
    @State private var flash: AVCaptureDevice.FlashMode = .off
    @State private var image: UIImage?
    @State private var failure: String?

    var body: some View {
        ZStack(alignment: .bottom) {
            if let camera {
                camera.preview
                HStack {
                    if let image {
                        Image(uiImage: image).resizable().scaledToFit().frame(width: 60)
                    }
                    Button("Switch") {
                        Task {
                            do { try await camera.controller.switchCamera() }
                            catch {
                                if self.camera === camera { failure = error.localizedDescription }
                            }
                        }
                    }
                    Button(flash == .off ? "Flash off" : "Flash auto") {
                        flash = flash == .off ? .auto : .off
                    }
                    Button("Capture") {
                        capturing = true
                        Task {
                            let accepted = await camera.controller.capturePhoto(flashMode: flash)
                            if !accepted, self.camera === camera {
                                capturing = false
                                failure = "Camera unavailable"
                            }
                        }
                    }
                }
                .disabled(!ready || capturing)
                .padding()
                .background(.regularMaterial)
            }
        }
        .overlay(alignment: .top) {
            if let failure { Text(failure).padding().background(.regularMaterial) }
        }
        .task {
            let current = Camera()
            camera = current
            ready = false
            capturing = false
            failure = nil
            do {
                try await current.controller.runPhotos {
                    if camera === current, !Task.isCancelled { ready = true }
                } receive: { data in
                    guard camera === current, !Task.isCancelled else { return }
                    capturing = false
                    image = data.flatMap { UIImage(data: $0) }
                    failure = image == nil ? "Photo failed" : nil
                }
            } catch {
                if camera === current, !Task.isCancelled { failure = error.localizedDescription }
            }
            if camera === current {
                camera = nil
                ready = false
            }
        }
    }
}
```

For a persistent camera, also monitor `AVCaptureSession.wasInterruptedNotification`, `interruptionEndedNotification` and `runtimeErrorNotification`. Disable controls during an interruption and let the session owner decide whether to resume or rebuild after checking authorization and the active screen.

---

## 4. Video Recording

Use this controller for a standalone recording. Stop any other session using the camera first. Supply a new local `.mov` URL, set `NSCameraUsageDescription` and add `NSMicrophoneUsageDescription` when requesting audio. Check cancellation after each prompt so a dismissed screen cannot start recording later.

Start `record(to:withAudio:)` in a task you retain. For a normal finish, call `await controller.stopRecording()` and await the recording task’s value. [Stopping the recording](https://sosumi.ai/documentation/avfoundation/avcapturefileoutput/stoprecording()) still leaves data to write. Only the [final delegate callback](https://sosumi.ai/documentation/avfoundation/avcapturefileoutputrecordingdelegate/fileoutput(_:didfinishrecordingto:from:error:)) settles the file result.

```swift
import AVFoundation
import Foundation

nonisolated enum VideoError: Error {
    case busy, invalidURL, accessDenied, configurationFailed, startFailed
}

actor VideoCaptureController {
    private let queue = DispatchSerialQueue(label: "camera.record")
    private var activeID: UUID?
    private var stopRequested = false
    private var output: AVCaptureMovieFileOutput?
    private var delegate: MovieRecordingDelegate?

    nonisolated var unownedExecutor: UnownedSerialExecutor {
        queue.asUnownedSerialExecutor()
    }

    func record(to url: URL, withAudio: Bool) async throws -> URL {
        guard activeID == nil else { throw VideoError.busy }
        guard url.isFileURL else { throw VideoError.invalidURL }
        let id = UUID()
        activeID = id
        defer {
            delegate = nil
            output = nil
            activeID = nil
            stopRequested = false
        }

        let types: [AVMediaType] = withAudio ? [.video, .audio] : [.video]
        for type in types {
            try Task.checkCancellation()
            guard !stopRequested else { throw CancellationError() }
            guard await AVCaptureDevice.requestAccess(for: type) else {
                throw VideoError.accessDenied
            }
        }
        try Task.checkCancellation()

        guard !stopRequested else { throw CancellationError() }
        let session = AVCaptureSession()
        let movie = AVCaptureMovieFileOutput()
        try configure(session, media: types, movie: movie)
        session.startRunning()
        guard session.isRunning else { throw VideoError.startFailed }
        defer { session.stopRunning() }
        try Task.checkCancellation()

        output = movie
        let finished = try await withTaskCancellationHandler {
            try await withCheckedThrowingContinuation { continuation in
                let recorder = MovieRecordingDelegate(completion: continuation)
                delegate = recorder
                movie.startRecording(to: url, recordingDelegate: recorder)
            }
        } onCancel: {
            Task { await self.stopIfCurrent(id) }
        }

        try Task.checkCancellation()
        return finished
    }

    func stopRecording() {
        guard activeID != nil, !stopRequested else { return }
        stopRequested = true
        output?.stopRecording()
    }

    private func stopIfCurrent(_ id: UUID) {
        if activeID == id { stopRecording() }
    }

    private func configure(
        _ session: AVCaptureSession,
        media: [AVMediaType],
        movie: AVCaptureMovieFileOutput
    ) throws {
        session.beginConfiguration()
        defer { session.commitConfiguration() }
        for type in media {
            guard let device = AVCaptureDevice.default(for: type) else {
                throw VideoError.configurationFailed
            }
            let input = try AVCaptureDeviceInput(device: device)
            guard session.canAddInput(input) else { throw VideoError.configurationFailed }
            session.addInput(input)
        }
        guard session.canAddOutput(movie) else { throw VideoError.configurationFailed }
        session.addOutput(movie)
    }
}

private nonisolated final class MovieRecordingDelegate: NSObject,
    AVCaptureFileOutputRecordingDelegate, Sendable
{
    private let completion: CheckedContinuation<URL, any Error>

    init(completion: CheckedContinuation<URL, any Error>) {
        self.completion = completion
    }

    func fileOutput(
        _ output: AVCaptureFileOutput,
        didFinishRecordingTo url: URL,
        from connections: [AVCaptureConnection],
        error: (any Error)?
    ) {
        if let error,
           (error as NSError).userInfo[AVErrorRecordingSuccessfullyFinishedKey] as? Bool != true {
            completion.resume(throwing: error)
        } else {
            completion.resume(returning: url)
        }
    }
}
```

Cancel the owning task when the feature goes away. Wait for it to finish before removing the temporary file. A cancelled request can leave a recording on disk. Keep or discard it according to the app’s policy. Test interruption, insufficient storage, denied audio, cancellation during each prompt and a second start while recording.

---

## 5. Flash and Torch Control

Flash belongs to a single photo’s settings. Check `supportedFlashModes` on the photo output before setting it. For continuous light, call this helper on the capture executor with the active input’s device. [Setting the level](https://sosumi.ai/documentation/avfoundation/avcapturedevice/settorchmodeon(level:)) also turns the torch on.

```swift
import AVFoundation

nonisolated func setTorch(on device: AVCaptureDevice, enabled: Bool) throws {
    let mode: AVCaptureDevice.TorchMode = enabled ? .on : .off
    guard device.hasTorch, device.isTorchAvailable,
          device.isTorchModeSupported(mode) else { return }

    try device.lockForConfiguration()
    defer { device.unlockForConfiguration() }
    if enabled {
        try device.setTorchModeOn(level: AVCaptureDevice.maxAvailableTorchLevel)
    } else {
        device.torchMode = .off
    }
}
```

---

## 6. Focus and Exposure

On the main actor, [convert a tap in the preview layer](https://sosumi.ai/documentation/avfoundation/avcapturevideopreviewlayer/capturedevicepointconverted(fromlayerpoint:)) with `previewLayer.captureDevicePointConverted(fromLayerPoint:)`. Pass only the resulting `CGPoint` to the capture controller. Use the active camera on its executor and set each supported [point of interest](https://sosumi.ai/documentation/avfoundation/avcapturedevice/focuspointofinterest) before selecting the mode.

```swift
import AVFoundation

nonisolated func setFocusAndExposure(
    at devicePoint: CGPoint, on device: AVCaptureDevice
) throws {
    try device.lockForConfiguration()
    defer { device.unlockForConfiguration() }

    if device.isFocusPointOfInterestSupported, device.isFocusModeSupported(.autoFocus) {
        device.focusPointOfInterest = devicePoint
        device.focusMode = .autoFocus
    }
    if device.isExposurePointOfInterestSupported, device.isExposureModeSupported(.autoExpose) {
        device.exposurePointOfInterest = devicePoint
        device.exposureMode = .autoExpose
    }
}
```

---

## 7. Barcode and QR Code Scanning

Reuse the controller and preview from sections 1 and 2. Assign [metadata types](https://sosumi.ai/documentation/avfoundation/avcapturemetadataoutput/metadataobjecttypes) after adding the output. Filter against `availableMetadataObjectTypes` because an unsupported type raises an exception.

```swift
import AVFoundation
import SwiftUI

extension CaptureSessionController {
    func scan() async throws -> String {
        let metadata = AVCaptureMetadataOutput()
        try await configure(output: metadata, preset: .high)
        let desired: [AVMetadataObject.ObjectType] = [.qr, .ean8, .ean13, .code128, .code39]
        let supported = desired.filter { metadata.availableMetadataObjectTypes.contains($0) }
        guard !supported.isEmpty else { throw CameraError.unavailable }
        metadata.metadataObjectTypes = supported

        let (codes, sink) = AsyncStream<String>.makeStream(bufferingPolicy: .bufferingOldest(1))
        let reader = MetadataObjectsDelegate { value in
            sink.yield(value)
            sink.finish()
        }
        metadata.setMetadataObjectsDelegate(reader, queue: queue)
        defer {
            metadata.setMetadataObjectsDelegate(nil, queue: nil)
            session.stopRunning()
            sink.finish()
            withExtendedLifetime(reader) {}
        }
        try start()
        for await code in codes {
            try Task.checkCancellation()
            return code
        }
        throw CancellationError()
    }
}

private nonisolated final class MetadataObjectsDelegate: NSObject, AVCaptureMetadataOutputObjectsDelegate, Sendable {
    private let onCode: @Sendable (String) -> Void

    init(onCode: @escaping @Sendable (String) -> Void) {
        self.onCode = onCode
    }

    func metadataOutput(
        _ output: AVCaptureMetadataOutput,
        didOutput metadataObjects: [AVMetadataObject],
        from connection: AVCaptureConnection
    ) {
        guard let object = metadataObjects.first as? AVMetadataMachineReadableCodeObject,
              let value = object.stringValue else {
            return
        }
        onCode(value)
    }
}
```

The delegate delivers the first readable code. Success, cancellation and failure detach the delegate and stop the session on the same executor. Treat scanned text as untrusted input and validate it before opening URLs or acting on it.

```swift
import SwiftUI

struct QRScannerView: View {
    @State private var camera: Camera?
    @State private var result: String?

    var body: some View {
        ZStack {
            if let camera { camera.preview }
            if let result { Text(result).padding().background(.regularMaterial) }
        }
        .task {
            let current = Camera()
            camera = current
            result = nil
            do {
                let code = try await current.controller.scan()
                if camera === current, !Task.isCancelled { result = code }
            } catch {
                if camera === current, !Task.isCancelled { result = error.localizedDescription }
            }
            if camera === current { camera = nil }
        }
    }
}
```

---

## 8. Camera Preview Orientation

Retain one [rotation coordinator](https://sosumi.ai/documentation/avfoundation/avcapturedevice/rotationcoordinator)
for the active camera and preview layer. Rebuild it when either changes.
Preview and capture angles can differ. Avoid inferring either from an
arbitrary window scene.

```swift
import AVFoundation

@MainActor
final class CameraRotation {
    private let coordinator: AVCaptureDevice.RotationCoordinator
    private var observation: NSKeyValueObservation?

    init(device: AVCaptureDevice, layer: AVCaptureVideoPreviewLayer) {
        coordinator = AVCaptureDevice.RotationCoordinator(device: device, previewLayer: layer)
        observation = coordinator.observe(
            \.videoRotationAngleForHorizonLevelPreview, options: [.initial, .new]
        ) { coordinator, _ in
            let angle = coordinator.videoRotationAngleForHorizonLevelPreview
            guard let layer = coordinator.previewLayer as? AVCaptureVideoPreviewLayer,
                  let connection = layer.connection,
                  connection.isVideoRotationAngleSupported(angle) else { return }
            connection.videoRotationAngle = angle
        }
    }

    var captureAngle: CGFloat {
        coordinator.videoRotationAngleForHorizonLevelCapture
    }
}

func preparePhotoRotation(_ angle: CGFloat, output: AVCapturePhotoOutput) {
    guard let connection = output.connection(with: .video),
          connection.isVideoRotationAngleSupported(angle) else { return }
    connection.videoRotationAngle = angle
}
```

The coordinator holds its preview layer weakly. Retain it in the view
hierarchy and attach it to the capture session before installing the observer.
Apple delivers rotation updates on the main queue. At shutter time, read
`captureAngle` on the main actor and pass the angle to the session owner.
Call `preparePhotoRotation` just before `capturePhoto(with:delegate:)`.
For a custom sample-buffer preview or an asset writer, convert degrees to
radians for a display or track transform to avoid rotating every frame.

---

## 9. Dual Camera and Device Discovery

Select specific camera hardware using `AVCaptureDevice.DiscoverySession`.

```swift
import AVFoundation

func availableCameras() -> [AVCaptureDevice] {
    let discoverySession = AVCaptureDevice.DiscoverySession(
        deviceTypes: [
            .builtInWideAngleCamera,
            .builtInUltraWideCamera,
            .builtInTelephotoCamera,
            .builtInDualCamera,
            .builtInTripleCamera
        ],
        mediaType: .video,
        position: .unspecified
    )
    return discoverySession.devices
}

func preferredBackCamera() -> AVCaptureDevice? {
    // Prefer triple > dual > wide angle
    let session = AVCaptureDevice.DiscoverySession(
        deviceTypes: [.builtInTripleCamera, .builtInDualCamera, .builtInWideAngleCamera],
        mediaType: .video,
        position: .back
    )
    return session.devices.first
}
```

---

## 10. Restricting Scan Region

For a visible scan box, use the preview layer’s [coordinate conversion](https://sosumi.ai/documentation/avfoundation/avcapturevideopreviewlayer/metadataoutputrectconverted(fromlayerrect:)) on the main actor after layout. Pass the resulting normalized `CGRect` to the session owner to set `metadataOutput.rectOfInterest`. Recompute it when the preview bounds, crop or orientation changes. A SwiftUI overlay alone leaves the entire frame eligible for detection.
