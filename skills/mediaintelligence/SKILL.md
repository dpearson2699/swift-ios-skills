---
name: mediaintelligence
description: "Find video highlights and representative keyframes or cluster faces by person across photo collections on-device with MediaIntelligence on iOS 27+. Use when running VideoAnalyzer with HighlightAnalysisRequest and KeyFrameAnalysisRequest, or managing persistent person grouping and gallery matching with FaceGroupAnalyzer."
---

# MediaIntelligence (iOS 27+)

Find video highlights and keyframes or group faces across photos with `MediaIntelligence` (iOS 27.0+, iPadOS 27.0+, Mac Catalyst 27.0+, macOS 27.0+, tvOS 27.0+, visionOS 27.0+). `VideoAnalyzer` runs highlight and keyframe requests in the app’s process. `FaceGroupAnalyzer` groups faces on the device without requiring a network connection.

For iOS 26, keep browsing available and gate highlight extraction and persistent face grouping with `#available(iOS 27, *)`. Vision can detect faces in individual images, but a detection does not identify the person across a library.

## Contents

- [Framework Boundaries (vs. Vision and PhotoKit)](#framework-boundaries-vs-vision-and-photokit)
- [Privacy, Storage, and Asset Inputs](#privacy-storage-and-asset-inputs)
- [Video Highlights and Keyframes (VideoAnalyzer)](#video-highlights-and-keyframes-videoanalyzer)
- [Person Grouping and Identification (FaceGroupAnalyzer)](#person-grouping-and-identification-facegroupanalyzer)
- [Coordinate System and Deletion Lifecycle](#coordinate-system-and-deletion-lifecycle)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Framework Boundaries (vs. Vision and PhotoKit)

| Task | Use | Why |
|---|---|---|
| Video highlight ranges & engagement curve | `mediaintelligence` (`VideoAnalyzer` + `HighlightAnalysisRequest`) | Built-in engagement scoring across a video file |
| Best representative frame / thumbnail timestamp | `mediaintelligence` (`VideoAnalyzer` + `KeyFrameAnalysisRequest`) | Returns `CMTime` for `AVAssetImageGenerator` or player seeking |
| Group photos by person across a collection / match against gallery | `mediaintelligence` (`FaceGroupAnalyzer`) | Persistent on-device face embeddings and entity clustering |
| Face landmarks, roll/yaw, capture quality, OCR, barcodes, segmentation, poses, live camera buffers | `vision-framework` | Vision operates per-frame on `CGImage`/`CVPixelBuffer`/`CMSampleBuffer` |
| Picking user photos/videos, `PHPhotoLibrary` permissions, camera capture, thumbnail downsampling | `photokit` | PhotoKit owns library access and exports local file URLs |
| Video playback UI, PiP, AirPlay for highlight clips | `avkit` | AVKit owns player presentation and transport controls |

## Privacy, Storage, and Asset Inputs

- Apple documents no `MediaIntelligence`-specific entitlement or Info.plist usage key. The source of the files determines access requirements. Obtaining an iCloud asset can still require a download.
- Handle Photos permissions through PhotoKit. Prefer `PhotosPicker` (which requires no library permission) and stage selected media as local files via `FileRepresentation`. Request `PHPhotoLibrary` `.readWrite` with `NSPhotoLibraryUsageDescription` only when building a full-library browser, and hand off permission and asset-fetching patterns to `photokit`.
- Stage every input as a local file URL before analysis. Both `MediaIntelligenceImageAsset.Kind` and `MediaIntelligenceVideoAsset.Kind` currently support only `.url(URL)`, so export or copy `PhotosPickerItem`, `PHAsset`, or in-memory images to a readable local file first.
- Treat the `workingDirectory` you supply to `FaceGroupAnalyzer` as sensitive biometric and person-cluster data because it persists face embeddings and cluster mappings. Delete removed assets promptly and expose a way to purge the store with `FaceGroupAnalyzer.purge(workingDirectory:)`.

## Video Highlights and Keyframes (VideoAnalyzer)

Use `VideoAnalyzer.shared` (a `Sendable` singleton). Combine `HighlightAnalysisRequest` and `KeyFrameAnalysisRequest` in one `analyze(_:for:)` call whenever you need both so the framework decodes the video only once. Each request returns an independent `Result` in the returned tuple.

`VideoAnalyzer.shared` queues concurrent calls and runs them serially with no built-in queue-depth limit or timeout. Limit concurrency in your own coordinator and cancel obsolete `Task`s when the user navigates away or changes selection.

```swift
import AVFoundation
import CoreMedia
import MediaIntelligence

struct VideoSummary: Sendable {
    let keyframeTime: CMTime?
    let highlightRanges: [CMTimeRange]
    let engagementLevels: [(timeRange: CMTimeRange, level: Float)]
}

func analyzeVideo(at fileURL: URL, assetIdentifier: String) async throws -> VideoSummary {
    let asset = MediaIntelligenceVideoAsset(
        id: MediaIntelligenceVideoAsset.ID(assetIdentifier),
        kind: .url(fileURL)
    )

    let (highlightResult, keyframeResult) = try await VideoAnalyzer.shared.analyze(
        asset,
        for: HighlightAnalysisRequest(),
             KeyFrameAnalysisRequest()
    )

    let keyframeTime: CMTime? = switch keyframeResult {
    case .success(let keyframe):
        keyframe.timestamp
    case .failure:
        nil
    }

    let highlights: [CMTimeRange]
    let levels: [(timeRange: CMTimeRange, level: Float)]
    switch highlightResult {
    case .success(let analysis):
        highlights = analysis.highlights
        levels = analysis.levels
    case .failure:
        highlights = []
        levels = []
    }

    return VideoSummary(
        keyframeTime: keyframeTime,
        highlightRanges: highlights,
        engagementLevels: levels
    )
}
```

Cancel in-progress analysis cooperatively by cancelling the owning `Task` (for example via SwiftUI `.task(id:)`). Because Neural Engine work cancels asynchronously, expect a short delay before `analyze(_:for:)` unwinds. Extract the thumbnail image from `keyframe.timestamp` using `AVAssetImageGenerator` instead of re-analyzing the video.

## Person Grouping and Identification (FaceGroupAnalyzer)

`FaceGroupAnalyzer` is `Sendable` and persists its own database inside an exclusive writable `workingDirectory`. Create the directory before calling `try FaceGroupAnalyzer(workingDirectory:)` and never inspect, edit, or delete files inside it directly.

1. **Insert or update assets** with stable `MediaIntelligenceImageAsset.ID` values. `insertOrUpdateAssets(_:)` detects faces and streams `(assetID, faces)` pairs where each `Face.entityID` is initially `nil`.
2. **Cluster into person entities** by checking `await analyzer.state` (`.ready`, `.stale`, `.updating`) and calling `try await analyzer.update()` when `.stale`. If the app terminates mid-update, previously detected faces stay persisted and `state` returns to `.stale` on next launch, so calling `update()` resumes grouping.
3. **Query entities and faces** using async sequences (`allEntities`, `allFacesByEntityID`, `allAssetIDsByEntityID`) or targeted fetchers (`try analyzer.fetchFaces(for:)`, `try analyzer.fetchFaces(in:)`, `try analyzer.fetchAssetIDs(for:)`). The targeted `fetch*` calls throw synchronously (no `await` on the call itself) and return an `AsyncSequence` iterated with `for try await`.

```swift
import Foundation
import MediaIntelligence

actor FaceLibraryCoordinator {
    private let analyzer: FaceGroupAnalyzer

    init(workingDirectory: URL) throws {
        try FileManager.default.createDirectory(
            at: workingDirectory,
            withIntermediateDirectories: true
        )
        self.analyzer = try FaceGroupAnalyzer(workingDirectory: workingDirectory)
    }

    func indexAndGroup(images: [(id: String, url: URL)]) async throws -> [FaceGroupAnalyzer.Entity.ID: [MediaIntelligenceImageAsset.ID]] {
        let assets = images.map { item in
            MediaIntelligenceImageAsset(
                id: MediaIntelligenceImageAsset.ID(item.id),
                kind: .url(item.url)
            )
        }

        let detectionStream = try await analyzer.insertOrUpdateAssets(assets)
        for try await _ in detectionStream {}

        if await analyzer.state == .stale {
            try await analyzer.update()
        }

        var assetsByPerson: [FaceGroupAnalyzer.Entity.ID: [MediaIntelligenceImageAsset.ID]] = [:]
        for try await (entityID, assetIDs) in analyzer.allAssetIDsByEntityID {
            assetsByPerson[entityID] = assetIDs
        }
        return assetsByPerson
    }

    func fetchFacesForPerson(_ entityID: FaceGroupAnalyzer.Entity.ID) async throws -> [FaceGroupAnalyzer.Face] {
        var collected: [FaceGroupAnalyzer.Face] = []
        let stream = try analyzer.fetchFaces(for: [entityID])
        for try await (_, faces) in stream {
            collected.append(contentsOf: faces)
        }
        return collected
    }
}
```

### Ephemeral Matching Without Persisting

To recognize people in newly captured or previewed photos without adding them to the persistent gallery, call `try await analyzer.identifyFaces(in: assets)`. Returned `Face` values carry a non-nil `entityID` when matched against known people. Call `update()` first when `state == .stale` for best accuracy.

```swift
func matchKnownPeople(in imageURL: URL, analyzer: FaceGroupAnalyzer) async throws -> [FaceGroupAnalyzer.Face] {
    if await analyzer.state == .stale {
        try await analyzer.update()
    }
    let probe = MediaIntelligenceImageAsset(
        id: MediaIntelligenceImageAsset.ID(imageURL.lastPathComponent),
        kind: .url(imageURL)
    )
    var matches: [FaceGroupAnalyzer.Face] = []
    let stream = try await analyzer.identifyFaces(in: [probe])
    for try await (_, faces) in stream {
        matches.append(contentsOf: faces.filter { $0.entityID != nil })
    }
    return matches
}
```

## Coordinate System and Deletion Lifecycle

### Face Bounds Origin (Opposite of Vision)

`FaceGroupAnalyzer.Face.bounds` is a normalized `CGRect` (`0.0...1.0`) with its origin at the **top-left** corner (`0.0` top-left, `1.0` bottom-right). Unlike Vision's bottom-left `NormalizedRect`, do **not** flip the Y axis when mapping to UIKit or SwiftUI coordinates.

```swift
import CoreGraphics

func displayRect(for normalizedFaceBounds: CGRect, imageSize: CGSize) -> CGRect {
    CGRect(
        x: normalizedFaceBounds.origin.x * imageSize.width,
        y: normalizedFaceBounds.origin.y * imageSize.height,
        width: normalizedFaceBounds.size.width * imageSize.width,
        height: normalizedFaceBounds.size.height * imageSize.height
    )
}
```

### Deleting Assets and Purging the Store

Keep the store synchronized with user deletions and handle `MediaIntelligenceError` (`.workingDirectory`, `.mediaProcessing`, `.faceGroupProcessing`, `.resultFetching`).

- `try await analyzer.deleteAssets([assetID])` removes specific assets and transitions `state` to `.stale` if faces remain. Call `update()` afterward to refresh clusters.
- `try await analyzer.deleteAllAssets()` clears all stored assets from the analyzer.
- `try await FaceGroupAnalyzer.purge(workingDirectory: workingDirectory)` permanently wipes all stored face data, group assignments, and metadata from disk.

## Common Mistakes

- **Flipping Y coordinates on `FaceGroupAnalyzer.Face.bounds` as if it were Vision.** MediaIntelligence uses a normalized top-left origin (`0,0` top-left), so flipping Y places boxes upside down.
- **Expecting `face.entityID` to be populated immediately by `insertOrUpdateAssets(_:)`.** Detection leaves `entityID` as `nil`. Call `try await analyzer.update()` when `state == .stale` to assign person entities.
- **Running `HighlightAnalysisRequest` and `KeyFrameAnalysisRequest` in two separate `analyze(_:for:)` calls.** Passing both requests in a single call decodes the video once instead of twice.
- **Firing unbounded parallel `VideoAnalyzer.shared.analyze(_:for:)` tasks.** `VideoAnalyzer.shared` serializes all work with no max queue depth or timeout, so bound queues and cancel superseded tasks.
- **Using unstable asset IDs across launches.** Passing temporary paths or random UUIDs as `MediaIntelligenceImageAsset.ID` causes `FaceGroupAnalyzer` to treat re-submitted photos as duplicates instead of updating existing entries.
- **Trying to pass `PHAsset`, `CGImage`, or `CVPixelBuffer` directly.** Both `MediaIntelligenceImageAsset.Kind` and `MediaIntelligenceVideoAsset.Kind` accept only `.url(URL)` local files. Stage Photos assets to local files first, or use `vision-framework` for in-memory buffers.
- **Manipulating files inside `workingDirectory` with `FileManager`.** The framework exclusively owns that directory, so manage its lifecycle only through `FaceGroupAnalyzer` methods and `purge(workingDirectory:)`.
- **Reaching for `MediaIntelligence` for OCR, barcodes, landmarks, or segmentation.** Those belong to `vision-framework`.

## Review Checklist

- [ ] Task genuinely needs video highlights/keyframes or cross-photo person clustering (not single-frame Vision or PhotoKit-only work)
- [ ] Media inputs staged as local file URLs via `.url(URL)` with stable `MediaIntelligenceImageAsset.ID` / `MediaIntelligenceVideoAsset.ID`
- [ ] `HighlightAnalysisRequest` and `KeyFrameAnalysisRequest` combined in one `VideoAnalyzer.shared.analyze(_:for:)` call when both are needed
- [ ] Video analysis tasks bounded and cooperatively cancelled when UI navigates away
- [ ] `FaceGroupAnalyzer` working directory created before init and never modified directly outside the API
- [ ] `await analyzer.state == .stale` checked and `try await analyzer.update()` called before reading entity clusters or running high-accuracy `identifyFaces(in:)`
- [ ] `FaceGroupAnalyzer.Face.bounds` converted using top-left normalized coordinates (no Vision bottom-left Y-flip)
- [ ] User asset deletions call `deleteAssets(_:)`, `deleteAllAssets()`, or `FaceGroupAnalyzer.purge(workingDirectory:)`
- [ ] `MediaIntelligenceError` cases handled (`.workingDirectory`, `.mediaProcessing`, `.faceGroupProcessing`, `.resultFetching`)

## References

- [Media Intelligence](https://sosumi.ai/documentation/mediaintelligence)
- [Finding the best moments in a video](https://sosumi.ai/documentation/mediaintelligence/finding-the-best-moments-in-a-video)
- [Detecting and grouping faces in images](https://sosumi.ai/documentation/mediaintelligence/detecting-and-grouping-faces-in-images)
- [VideoAnalyzer](https://sosumi.ai/documentation/mediaintelligence/videoanalyzer)
- [HighlightAnalysisRequest](https://sosumi.ai/documentation/mediaintelligence/highlightanalysisrequest)
- [KeyFrameAnalysisRequest](https://sosumi.ai/documentation/mediaintelligence/keyframeanalysisrequest)
- [FaceGroupAnalyzer](https://sosumi.ai/documentation/mediaintelligence/facegroupanalyzer)
- [FaceGroupAnalyzer.Face.bounds](https://sosumi.ai/documentation/mediaintelligence/facegroupanalyzer/face/bounds)
- [MediaIntelligenceImageAsset](https://sosumi.ai/documentation/mediaintelligence/mediaintelligenceimageasset)
- [MediaIntelligenceVideoAsset](https://sosumi.ai/documentation/mediaintelligence/mediaintelligencevideoasset)
- [MediaIntelligenceError](https://sosumi.ai/documentation/mediaintelligence/mediaintelligenceerror)
