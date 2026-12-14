---
name: photokit
description: "Implement photo picking, camera capture, image loading, and media permissions with PhotoKit and AVFoundation. Use when integrating PhotosPicker, PHPickerViewController, PHPhotoLibrary access, AVCaptureSession photo or video capture, or cached image loading. Use mediaintelligence for iOS 27+ video highlights or person clustering and screencapturekit for screen recording."
---

# PhotoKit

Use [picker recipes](references/photokit-patterns.md) for selection and access, [camera capture](references/camera-capture.md) for `AVCaptureSession`, and [AV playback](references/av-playback.md) for streaming and audio interruptions.

For iOS 27+ highlights or face grouping, copy a picker’s temporary file to an
app-owned URL before handing it to `mediaintelligence`. Use `screencapturekit`
for recording the display and migrating ReplayKit. Request Photos add-only
access if the user saves a recording to their library.

## Contents

- [PhotosPicker (SwiftUI, iOS 16+)](#photospicker-swiftui-ios-16)
- [Privacy and Permissions](#privacy-and-permissions)
- [Camera Capture Basics](#camera-capture-basics)
- [Image Loading and Display](#image-loading-and-display)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## PhotosPicker (SwiftUI, iOS 16+)

`PhotosPicker` is the native SwiftUI replacement for `UIImagePickerController`. It runs out-of-process, requires no photo library permission for browsing, and supports single or multi-selection with media type filtering.

### Single Selection

```swift
import SwiftUI
import PhotosUI

struct SinglePhotoPicker: View {
    @State private var selectedItem: PhotosPickerItem?
    @State private var selectedImage: Image?

    var body: some View {
        VStack {
            if let selectedImage {
                selectedImage
                    .resizable()
                    .scaledToFit()
                    .frame(maxHeight: 300)
            }

            PhotosPicker("Select Photo", selection: $selectedItem, matching: .images)
        }
        .onChange(of: selectedItem) { _, newItem in
            Task {
                if let data = try? await newItem?.loadTransferable(type: Data.self),
                   let uiImage = UIImage(data: data) {
                    selectedImage = Image(uiImage: uiImage)
                }
            }
        }
    }
}
```

### Multi-Selection

```swift
struct MultiPhotoPicker: View {
    @State private var selectedItems: [PhotosPickerItem] = []
    @State private var selectedImages: [Image] = []

    var body: some View {
        VStack {
            ScrollView(.horizontal) {
                HStack {
                    ForEach(selectedImages.indices, id: \.self) { index in
                        selectedImages[index]
                            .resizable()
                            .scaledToFill()
                            .frame(width: 100, height: 100)
                            .clipShape(.rect(cornerRadius: 8))
                    }
                }
            }

            PhotosPicker(
                "Select Photos",
                selection: $selectedItems,
                maxSelectionCount: 5,
                matching: .images
            )
        }
        .onChange(of: selectedItems) { _, newItems in
            Task {
                selectedImages = []
                for item in newItems {
                    if let data = try? await item.loadTransferable(type: Data.self),
                       let uiImage = UIImage(data: data) {
                        selectedImages.append(Image(uiImage: uiImage))
                    }
                }
            }
        }
    }
}
```

### Media Type Filtering

Filter with `PHPickerFilter` composites to restrict selectable media:

```swift
// Images only
PhotosPicker(selection: $items, matching: .images)

// Videos only
PhotosPicker(selection: $items, matching: .videos)

// Live Photos only
PhotosPicker(selection: $items, matching: .livePhotos)

// Screenshots only
PhotosPicker(selection: $items, matching: .screenshots)

// Images and videos combined
PhotosPicker(selection: $items, matching: .any(of: [.images, .videos]))

// Images excluding screenshots
PhotosPicker(selection: $items, matching: .all(of: [.images, .not(.screenshots)]))
```

### Loading Selected Items with Transferable

`PhotosPickerItem` loads content asynchronously via `loadTransferable(type:)`. Define a `Transferable` type for automatic decoding:

```swift
struct PickedImage: Transferable {
    let data: Data
    let image: Image

    static var transferRepresentation: some TransferRepresentation {
        DataRepresentation(importedContentType: .image) { data in
            guard let uiImage = UIImage(data: data) else {
                throw TransferError.importFailed
            }
            return PickedImage(data: data, image: Image(uiImage: uiImage))
        }
    }
}

enum TransferError: Error {
    case importFailed
}

// Usage
if let picked = try? await item.loadTransferable(type: PickedImage.self) {
    selectedImage = picked.image
}
```

Always load in a `Task` to avoid blocking the main thread. Handle `nil` returns and thrown errors -- the user may select a format that cannot be decoded.

## Privacy and Permissions

### Photo Library Access Levels

iOS provides two access levels for the photo library. The system automatically presents the limited-library picker when an app requests `.readWrite` access -- users choose which photos to share.

| Access Level | Description | Info.plist Key |
|-------------|-------------|----------------|
| Add-only | Write photos to the library without reading | `NSPhotoLibraryAddUsageDescription` |
| Read-write | Full or limited read access plus write | `NSPhotoLibraryUsageDescription` |

`PhotosPicker` requires no permission to browse -- it runs out-of-process and only grants access to selected items. Request explicit permission only when you need to read the full library (e.g., a custom gallery) or save photos.

### Checking and Requesting Photo Library Permission

```swift
import Photos

func requestPhotoLibraryAccess() async -> PHAuthorizationStatus {
    let status = PHPhotoLibrary.authorizationStatus(for: .readWrite)

    switch status {
    case .notDetermined:
        return await PHPhotoLibrary.requestAuthorization(for: .readWrite)
    case .authorized, .limited:
        return status
    case .denied, .restricted:
        return status
    @unknown default:
        return status
    }
}
```

### Camera Permission

Add `NSCameraUsageDescription` to Info.plist. Check and request access before configuring a capture session:

```swift
import AVFoundation

func requestCameraAccess() async -> Bool {
    let status = AVCaptureDevice.authorizationStatus(for: .video)

    switch status {
    case .notDetermined:
        return await AVCaptureDevice.requestAccess(for: .video)
    case .authorized:
        return true
    case .denied, .restricted:
        return false
    @unknown default:
        return false
    }
}
```

### Handling Denied Permissions

When the user denies access, guide them to Settings. Never repeatedly prompt or hide functionality silently.

```swift
struct PermissionDeniedView: View {
    let message: String
    @Environment(\.openURL) private var openURL

    var body: some View {
        ContentUnavailableView {
            Label("Access Denied", systemImage: "lock.shield")
        } description: {
            Text(message)
        } actions: {
            Button("Open Settings") {
                if let url = URL(string: UIApplication.openSettingsURLString) {
                    openURL(url)
                }
            }
        }
    }
}
```

### Required Info.plist Keys

| Key | When Required |
|-----|--------------|
| `NSPhotoLibraryUsageDescription` | Reading photos from the library |
| `NSPhotoLibraryAddUsageDescription` | Saving photos/videos to the library |
| `NSCameraUsageDescription` | Accessing the camera |
| `NSMicrophoneUsageDescription` | Recording audio (video with sound) |

Omitting a required key causes a runtime crash when the permission dialog would appear.

## Camera Capture Basics

Use [Camera Capture](references/camera-capture.md) for photo, video and barcode examples, preview assembly, focus and rotation. Keep each `AVCaptureSession` under one controller on a dedicated serial executor off the main actor. [Starting a session](https://sosumi.ai/documentation/avfoundation/avcapturesession/startrunning()) blocks until it starts or fails.

1. Attach a preview once during setup. Keep `UIViewRepresentable` limited to displaying the preview. The controller owns all subsequent session changes.
2. Request access to each required media type before configuration. Check cancellation after every permission prompt and before starting.
3. Pair `session.beginConfiguration()` immediately with `defer { session.commitConfiguration() }`. Check `canAddInput` and `canAddOutput` before adding either. Finish configuration before calling `startRunning()` or `stopRunning()` on the same executor.
4. Tie the running session to the feature’s lifetime. In SwiftUI, keep the view’s `.task` alive while consuming results. Stop on the capture executor when the task ends, including on cancellation and errors. Publish readiness and results on `@MainActor` only for the current session.
5. Run on a device. Test dismissal during authorization, denial, repeated presentation, capture interruption and camera switching. Rebuild a failed session before retrying.

## Image Loading and Display

### AsyncImage for Remote Images

```swift
AsyncImage(url: imageURL) { phase in
    switch phase {
    case .empty:
        ProgressView()
    case .success(let image):
        image
            .resizable()
            .scaledToFill()
    case .failure:
        Image(systemName: "photo")
            .foregroundStyle(.secondary)
    @unknown default:
        EmptyView()
    }
}
.frame(width: 200, height: 200)
.clipShape(.rect(cornerRadius: 12))
```

On iOS 27+, `AsyncImage` follows HTTP cache policy. For request headers, custom
sessions, decoded thumbnails, prefetching or explicit caching on iOS 26, see
[image loading and caching](references/image-loading-caching.md).

### Downsampling Large Images

Load full-resolution photos from the library into a display-sized `CGImage` to avoid memory spikes. A 48MP photo can consume over 200 MB uncompressed.

```swift
import ImageIO
import UIKit

func downsample(data: Data, to pointSize: CGSize, scale: CGFloat = UITraitCollection.current.displayScale) -> UIImage? {
    let maxDimensionInPixels = max(pointSize.width, pointSize.height) * scale

    let options: [CFString: Any] = [
        kCGImageSourceCreateThumbnailFromImageAlways: true,
        kCGImageSourceShouldCacheImmediately: true,
        kCGImageSourceCreateThumbnailWithTransform: true,
        kCGImageSourceThumbnailMaxPixelSize: maxDimensionInPixels
    ]

    guard let source = CGImageSourceCreateWithData(data as CFData, nil),
          let cgImage = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
        return nil
    }

    return UIImage(cgImage: cgImage)
}
```

Use this whenever displaying user-selected photos in lists, grids, or thumbnails. Pass the raw `Data` from `PhotosPickerItem` directly to the downsampler before creating a `UIImage`.

### Image Rendering Modes

```swift
// Original: display the image as-is with its original colors
Image("photo")
    .renderingMode(.original)

// Template: treat the image as a mask, colored by foregroundStyle
Image(systemName: "heart.fill")
    .renderingMode(.template)
    .foregroundStyle(.red)
```

Use `.original` for photos and artwork. Use `.template` for icons that should adopt the current tint color.

## Common Mistakes

**DON'T:** Use `UIImagePickerController` for photo picking.
**DO:** Use `PhotosPicker` (SwiftUI) or `PHPickerViewController` (UIKit).
*Why:* `UIImagePickerController` is legacy API with limited functionality. `PhotosPicker` runs out-of-process, supports multi-selection, and requires no library permission for browsing.

**DON'T:** Request full photo library access when you only need the user to pick photos.
**DO:** Use `PhotosPicker` which requires no permission, or request `.readWrite` and let the system handle limited access.
*Why:* Full access is unnecessary for most pick-and-use workflows. The system's limited-library picker respects user privacy and still grants access to selected items.

**DON'T:** Load full-resolution images into memory for thumbnails.
**DO:** Use `CGImageSource` with `kCGImageSourceThumbnailMaxPixelSize` to downsample. A 48MP image is over 200 MB uncompressed.

**DON'T:** Block the main thread loading `PhotosPickerItem` data.
**DO:** Use `async loadTransferable(type:)` in a `Task`.

**Camera session lifetime**

- Cancel capture work when the view disappears. The controller stops the session as it unwinds. Starting and stopping in unrelated tasks can leave the camera active after dismissal.
- Check `AVCaptureDevice.authorizationStatus(for: .video)` and handle `.denied` and `.restricted`. A system prompt can outlive the view that requested it.
- Keep camera configuration and session control off the main actor. Never drive the session from `updateUIView` or `dismantleUIView`.

## Review Checklist

- [ ] `PhotosPicker` used instead of deprecated `UIImagePickerController`
- [ ] Privacy descriptions in Info.plist for camera/photo library
- [ ] Loading states handled for async image/video loading
- [ ] Large images downsampled with `CGImageSource` before display
- [ ] One serial executor configures, starts and stops the session, including on cancellation
- [ ] Permission denial handled with Settings deep link
- [ ] Preview displays the session without configuring it or controlling its lifetime
- [ ] Media asset types and picker results are `Sendable` across concurrency boundaries

## References

- [references/photokit-patterns.md](references/photokit-patterns.md) — Picker patterns, media loading, HEIC handling
- [references/camera-capture.md](references/camera-capture.md) — AVCaptureSession, photo/video capture, QR scanning
- [references/image-loading-caching.md](references/image-loading-caching.md) — AsyncImage, caching, downsampling
- [references/av-playback.md](references/av-playback.md) — AVPlayer, streaming, audio
