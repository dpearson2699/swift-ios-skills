# VisionKit Scanner Patterns

Complete implementation patterns for DataScannerViewController and
VNDocumentCameraViewController covering availability checking, configuration,
SwiftUI integration, delegate handling, custom overlays, and camera permissions.
All patterns target iOS 26+ with Swift 6.4 unless noted.

## Contents
- [Camera Permission Setup](#camera-permission-setup)
- [DataScannerViewController](#datascannerviewcontroller)
- [Delegate Methods](#delegate-methods)
- [SwiftUI Integration](#swiftui-integration)
- [Custom Overlay UI](#custom-overlay-ui)
- [VNDocumentCameraViewController](#vndocumentcameraviewcontroller)
- [Performance Considerations](#performance-considerations)

## Camera Permission Setup

Add the camera usage description to `Info.plist` before using any scanner.

```xml
<key>NSCameraUsageDescription</key>
<string>Camera access is needed to scan text and barcodes.</string>
```

Check the chosen scanner's hardware support first. Ask for access when the
person chooses to scan. Keep a text field or photo import available even
when scanning fails or permission is denied.

```swift
import AVFoundation

func requestCameraAccess() async -> Bool {
    let status = AVCaptureDevice.authorizationStatus(for: .video)
    switch status {
    case .authorized:
        return true
    case .notDetermined:
        return await AVCaptureDevice.requestAccess(for: .video)
    case .denied, .restricted:
        return false
    @unknown default:
        return false
    }
}
```

## DataScannerViewController

`DataScannerViewController` provides a full-screen live camera scanner for text
and barcodes with built-in highlighting and interaction. It requires
A12 Bionic or later. [`isSupported`](https://sosumi.ai/documentation/visionkit/datascannerviewcontroller/issupported)
returns `false` on visionOS.

### Availability Checking

[`isAvailable`](https://sosumi.ai/documentation/visionkit/datascannerviewcontroller/isavailable)
accounts for camera authorization and restrictions such as Screen Time.
Repeat the check each time the user requests a live scan.

```swift
import VisionKit

@MainActor
func canUseDataScanner() async -> Bool {
    guard DataScannerViewController.isSupported,
          await requestCameraAccess() else { return false }
    return DataScannerViewController.isAvailable
}
```

For barcode scanner configuration, pass `VNBarcodeSymbology` values to
`DataScannerViewController.RecognizedDataType.barcode(symbologies:)`. Modern
Vision's `DetectBarcodesRequest` uses `BarcodeSymbology`.

### Configuration and Initialization

```swift
import Vision
import VisionKit

@MainActor
func createTextScanner() -> DataScannerViewController {
    DataScannerViewController(
        recognizedDataTypes: [.text(languages: ["en"])],
        recognizesMultipleItems: true,
        isHighlightingEnabled: true
    )
}

@MainActor
func createBarcodeScanner() -> DataScannerViewController {
    let codes: [VNBarcodeSymbology] = [.qr, .ean13, .code128]
    return DataScannerViewController(
        recognizedDataTypes: [.barcode(symbologies: codes)],
        qualityLevel: .fast,
        isHighFrameRateTrackingEnabled: false,
        isHighlightingEnabled: true
    )
}

@MainActor
func createMixedScanner() -> DataScannerViewController {
    let codes: [VNBarcodeSymbology] = [.qr]
    return DataScannerViewController(
        recognizedDataTypes: [.text(languages: ["en"]), .barcode(symbologies: codes)],
        recognizesMultipleItems: true,
        isHighlightingEnabled: true
    )
}
```

### Recognized Data Types

```swift
import Vision
import VisionKit

@MainActor
enum ScannerDataTypes {
    static let textType: DataScannerViewController.RecognizedDataType =
        .text(languages: ["en", "fr", "de"])
    static let emailType: DataScannerViewController.RecognizedDataType =
        .text(textContentType: .emailAddress)
    static let urlType: DataScannerViewController.RecognizedDataType =
        .text(textContentType: .URL)
    static let phoneType: DataScannerViewController.RecognizedDataType =
        .text(textContentType: .telephoneNumber)
    static let addressType: DataScannerViewController.RecognizedDataType =
        .text(textContentType: .fullStreetAddress)
    static let flightType: DataScannerViewController.RecognizedDataType =
        .text(textContentType: .flightNumber)
    static let trackingType: DataScannerViewController.RecognizedDataType =
        .text(textContentType: .shipmentTrackingNumber)
    static let qrOnly: DataScannerViewController.RecognizedDataType =
        .barcode(symbologies: [.qr])
    static let retailBarcodes: DataScannerViewController.RecognizedDataType =
        .barcode(symbologies: [.ean8, .ean13, .upce, .code128])
}
```

### Quality Levels

| Level | Use Case | Notes |
|---|---|---|
| `.fast` | Barcode scanning, quick text grab | Lowest latency |
| `.balanced` | General purpose text + barcode | Default choice |
| `.accurate` | Detailed OCR, small text | Higher latency |

### Starting and Stopping

In UIKit, keep a strong reference to `ScannerCoordinator` on the presenter
because the scanner's delegate is weak. Capture the presenter weakly in its
callbacks. Dismiss on the first selection and use the same close path for
Cancel. If the sheet supports interactive dismissal, stop the scanner in
`presentationControllerWillDismiss(_:)` and resume if dismissal is cancelled.

```swift
import UIKit
import VisionKit

@MainActor
func presentScanner(
    from presenter: UIViewController,
    coordinator: ScannerCoordinator,
    makeScanner: () -> DataScannerViewController,
    onValue: @escaping (String) -> Void,
    onFallback: @escaping ((any Error)?) -> Void
) async {
    let available = await canUseDataScanner()
    guard !Task.isCancelled, presenter.viewIfLoaded?.window != nil,
          presenter.presentedViewController == nil else { return }
    guard available else {
        onFallback(nil)
        return
    }

    let scanner = makeScanner()
    scanner.delegate = coordinator
    coordinator.onValue = { [weak scanner] value in
        guard let scanner else { return }
        dismissScanner(scanner) { onValue(value) }
    }
    coordinator.onFailure = { [weak scanner] error in
        guard let scanner else { return }
        dismissScanner(scanner) { onFallback(error) }
    }
    presenter.present(scanner, animated: true) { [weak scanner] in
        guard let scanner else { return }
        do {
            try scanner.startScanning()
        } catch {
            coordinator.onFailure?(error)
        }
    }
}

@MainActor
func dismissScanner(
    _ scanner: DataScannerViewController,
    completion: @escaping @MainActor () -> Void
) {
    guard !scanner.isBeingDismissed else { return }
    scanner.delegate = nil
    scanner.stopScanning()
    scanner.dismiss(animated: true, completion: completion)
}
```

## Delegate Methods

Use the exact [unavailability callback](https://sosumi.ai/documentation/visionkit/datascannerviewcontrollerdelegate/datascanner(_:becameunavailablewitherror:)).
A differently named method leaves the protocol's default implementation in
place. Keep scanned text and barcode payloads out of logs.

```swift
import VisionKit

@MainActor
final class ScannerCoordinator: NSObject, DataScannerViewControllerDelegate {
    var onValue: ((String) -> Void)?
    var onFailure: ((any Error) -> Void)?
    var onItemsChanged: (([RecognizedItem]) -> Void)?

    func dataScanner(_ dataScanner: DataScannerViewController, didTapOn item: RecognizedItem) {
        switch item {
        case .text(let text):
            onValue?(text.transcript)
        case .barcode(let barcode):
            if let payload = barcode.payloadStringValue { onValue?(payload) }
        @unknown default:
            break
        }
    }

    func dataScanner(
        _ dataScanner: DataScannerViewController,
        becameUnavailableWithError error: DataScannerViewController.ScanningUnavailable
    ) {
        onFailure?(error)
    }

    func dataScanner(
        _ dataScanner: DataScannerViewController,
        didAdd addedItems: [RecognizedItem],
        allItems: [RecognizedItem]
    ) {
        onItemsChanged?(allItems)
    }

    func dataScanner(
        _ dataScanner: DataScannerViewController,
        didUpdate updatedItems: [RecognizedItem],
        allItems: [RecognizedItem]
    ) {
        onItemsChanged?(allItems)
    }

    func dataScanner(
        _ dataScanner: DataScannerViewController,
        didRemove removedItems: [RecognizedItem],
        allItems: [RecognizedItem]
    ) {
        onItemsChanged?(allItems)
    }
}
```

### Async Sequence for Recognized Items

Use `recognizedItems` for a reactive stream of all currently visible items.

```swift
import VisionKit

@MainActor
func observeRecognizedItems(
    _ scanner: DataScannerViewController,
    onUpdate: @MainActor ([String], [String]) -> Void
) async {
    for await items in scanner.recognizedItems {
        let texts = items.compactMap { item -> String? in
            guard case .text(let text) = item else { return nil }
            return text.transcript
        }
        let barcodes = items.compactMap { item -> String? in
            guard case .barcode(let barcode) = item else { return nil }
            return barcode.payloadStringValue
        }
        onUpdate(texts, barcodes)
    }
}
```

### Capturing a Photo

Capture a still image from the scanner for further Vision processing.

```swift
import UIKit
import VisionKit

@MainActor
func capturePhoto(from scanner: DataScannerViewController) async throws -> UIImage {
    try await scanner.capturePhoto()
}
```

## SwiftUI Integration

Embed the scanner as a child. Its class cannot be subclassed. Use the host's
appearance callbacks for the camera lifecycle. SwiftUI may call
`updateUIViewController` before presentation and on every state change.

### Container and DataScanner Representable

```swift
import SwiftUI
import UIKit
import VisionKit

@MainActor
final class ScannerContainerViewController: UIViewController {
    let scanner = createMixedScanner()
    var onStartError: ((any Error) -> Void)?
    var regionOfInterest: CGRect? {
        didSet { applyRegion() }
    }

    override func viewDidLoad() {
        super.viewDidLoad()
        addChild(scanner)
        scanner.view.frame = view.bounds
        scanner.view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        view.addSubview(scanner.view)
        scanner.didMove(toParent: self)
    }

    override func viewDidLayoutSubviews() {
        super.viewDidLayoutSubviews()
        applyRegion()
    }

    private func applyRegion() {
        guard scanner.isViewLoaded, !scanner.view.bounds.isEmpty else { return }
        let region = regionOfInterest?.intersection(scanner.view.bounds)
        scanner.regionOfInterest = region?.isEmpty == false ? region : nil
    }

    override func viewDidAppear(_ animated: Bool) {
        super.viewDidAppear(animated)
        guard !scanner.isScanning else { return }
        do {
            try scanner.startScanning()
        } catch {
            onStartError?(error)
        }
    }

    override func viewWillDisappear(_ animated: Bool) {
        super.viewWillDisappear(animated)
        scanner.stopScanning()
    }
}

struct DataScannerRepresentable: UIViewControllerRepresentable {
    var regionOfInterest: CGRect?
    let onValue: (String) -> Void
    let onFailure: (any Error) -> Void

    func makeCoordinator() -> ScannerCoordinator { ScannerCoordinator() }

    func makeUIViewController(context: Context) -> ScannerContainerViewController {
        let host = ScannerContainerViewController()
        host.scanner.delegate = context.coordinator
        return host
    }

    func updateUIViewController(_ host: ScannerContainerViewController, context: Context) {
        context.coordinator.onValue = onValue
        context.coordinator.onFailure = onFailure
        host.onStartError = onFailure
        host.regionOfInterest = regionOfInterest
    }

    static func dismantleUIViewController(
        _ host: ScannerContainerViewController,
        coordinator: ScannerCoordinator
    ) {
        host.scanner.delegate = nil
        host.scanner.stopScanning()
        host.onStartError = nil
    }
}
```

### SwiftUI Scanner View

Keep manual entry visible after dismissal. Use the same recovery path for
startup errors and lost camera access.

```swift
import SwiftUI
import VisionKit

struct ScannerView: View {
    @State private var value = ""
    @State private var requestingScan = false
    @State private var showingScanner = false
    @State private var notice: String?

    var body: some View {
        Form {
            TextField("Enter text or code", text: $value)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Button("Scan") { requestingScan = true }
                .disabled(requestingScan)
            if let notice { Text(notice) }
        }
        .task(id: requestingScan) {
            guard requestingScan else { return }
            let available = await canUseDataScanner()
            guard !Task.isCancelled else { return }
            requestingScan = false
            notice = available ? nil : "Camera unavailable. Enter the value by hand."
            showingScanner = available
        }
        .fullScreenCover(isPresented: $showingScanner) {
            NavigationStack {
                ScannerWithOverlay { result in
                    value = result
                    showingScanner = false
                } onFailure: { error in
                    notice = "Scanning stopped. \(error.localizedDescription) Enter the value by hand."
                    showingScanner = false
                }
                .toolbar {
                    ToolbarItem(placement: .cancellationAction) {
                        Button("Cancel") { showingScanner = false }
                    }
                }
            }
        }
    }
}
```

## Custom Overlay UI

VisionKit expects [`regionOfInterest`](https://sosumi.ai/documentation/visionkit/datascannerviewcontroller/regionofinterest)
in scanner view points. Keep the scanner and its overlay in the same coordinate
space. Update the region when the guide moves or resizes, including on rotation.

```swift
import SwiftUI

struct ScannerWithOverlay: View {
    let onValue: (String) -> Void
    let onFailure: (any Error) -> Void
    @State private var region: CGRect?

    var body: some View {
        DataScannerRepresentable(regionOfInterest: region, onValue: onValue, onFailure: onFailure)
            .overlay {
                RoundedRectangle(cornerRadius: 16)
                    .strokeBorder(.white, lineWidth: 3)
                    .onGeometryChange(for: CGRect.self) { proxy in
                        proxy.frame(in: .named("scanner"))
                    } action: { frame in
                        region = frame
                    }
                    .padding(32)
                    .allowsHitTesting(false)
                    .accessibilityHidden(true)
            }
            .coordinateSpace(.named("scanner"))
    }
}
```

## VNDocumentCameraViewController

`VNDocumentCameraViewController` provides a full-screen document camera with
auto-capture, perspective correction, and multi-page scanning. Check
[`VNDocumentCameraViewController.isSupported`](https://sosumi.ai/documentation/visionkit/vndocumentcameraviewcontroller/issupported) before requesting camera access or
presenting the controller, and keep a still-photo picker fallback ready for
unsupported hardware, denied camera access, or runtime scan errors.

### UIKit Presentation

Keep the presenter alive for the scan. Wait for dismissal to complete before
presenting a fallback picker.

```swift
import UIKit
import VisionKit

@MainActor
final class DocumentScannerPresenter: NSObject,
    @MainActor VNDocumentCameraViewControllerDelegate
{
    weak var presenter: UIViewController?
    var onPagesScanned: (([UIImage]) -> Void)?
    var onError: ((any Error) -> Void)?
    var onFallbackRequired: (() -> Void)?

    func showDocumentScanner() async {
        guard VNDocumentCameraViewController.isSupported else {
            onFallbackRequired?()
            return
        }
        guard await requestCameraAccess() else {
            onFallbackRequired?()
            return
        }

        guard !Task.isCancelled, let presenter, presenter.viewIfLoaded?.window != nil,
              presenter.presentedViewController == nil else { return }
        let scanner = VNDocumentCameraViewController()
        scanner.delegate = self
        presenter.present(scanner, animated: true)
    }

    func documentCameraViewController(
        _ controller: VNDocumentCameraViewController,
        didFinishWith scan: VNDocumentCameraScan
    ) {
        let pages = (0..<scan.pageCount).map { scan.imageOfPage(at: $0) }
        controller.dismiss(animated: true) { [onPagesScanned] in
            onPagesScanned?(pages)
        }
    }

    func documentCameraViewControllerDidCancel(
        _ controller: VNDocumentCameraViewController
    ) {
        controller.dismiss(animated: true)
    }

    func documentCameraViewController(
        _ controller: VNDocumentCameraViewController,
        didFailWithError error: any Error
    ) {
        controller.dismiss(animated: true) { [onError, onFallbackRequired] in
            onError?(error)
            onFallbackRequired?()
        }
    }
}
```

### SwiftUI Document Scanner

```swift
import SwiftUI
import VisionKit

struct DocumentScannerRepresentable: UIViewControllerRepresentable {
    let onScan: (VNDocumentCameraScan) -> Void
    let onError: (any Error) -> Void
    @Environment(\.dismiss) private var dismiss

    func makeUIViewController(context: Context) -> VNDocumentCameraViewController {
        let scanner = VNDocumentCameraViewController()
        scanner.delegate = context.coordinator
        return scanner
    }

    func updateUIViewController(
        _ controller: VNDocumentCameraViewController,
        context: Context
    ) {
        context.coordinator.parent = self
    }

    func makeCoordinator() -> Coordinator {
        Coordinator(parent: self)
    }

    @MainActor
    final class Coordinator: NSObject, @MainActor VNDocumentCameraViewControllerDelegate {
        var parent: DocumentScannerRepresentable

        init(parent: DocumentScannerRepresentable) {
            self.parent = parent
        }

        func documentCameraViewController(
            _ controller: VNDocumentCameraViewController,
            didFinishWith scan: VNDocumentCameraScan
        ) {
            parent.onScan(scan)
            parent.dismiss()
        }

        func documentCameraViewControllerDidCancel(
            _ controller: VNDocumentCameraViewController
        ) {
            parent.dismiss()
        }

        func documentCameraViewController(
            _ controller: VNDocumentCameraViewController,
            didFailWithError error: any Error
        ) {
            parent.onError(error)
            parent.dismiss()
        }
    }
}
```

### Document Scanner with OCR Pipeline

Use one task for the selected scan or photo. Load document pages one at a
time and pass their orientation to Vision. For a library photo, pass the
[encoded data](https://sosumi.ai/documentation/vision/imageprocessingrequest/perform(on:orientation:)-3f3f1)
directly. Check cancellation before publishing so a slow result cannot
overwrite a newer selection.

```swift
import PhotosUI
import SwiftUI
import Vision
import VisionKit

private enum OCRInput: Equatable {
    case scan(VNDocumentCameraScan)
    case photo(PhotosPickerItem)
}

private extension UIImage {
    var visionOrientation: CGImagePropertyOrientation {
        switch imageOrientation {
        case .up: .up
        case .upMirrored: .upMirrored
        case .down: .down
        case .downMirrored: .downMirrored
        case .left: .left
        case .leftMirrored: .leftMirrored
        case .right: .right
        case .rightMirrored: .rightMirrored
        @unknown default: .up
        }
    }
}

@MainActor
private func readPages(_ input: OCRInput) async throws -> [String] {
    var request = RecognizeTextRequest()
    request.recognitionLevel = .accurate

    func text(_ results: [RecognizedTextObservation]) -> String {
        results.compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
    }

    switch input {
    case .photo(let item):
        guard let data = try await item.loadTransferable(type: Data.self) else {
            throw CocoaError(.fileReadCorruptFile)
        }
        try Task.checkCancellation()
        return [text(try await request.perform(on: data))]
    case .scan(let scan):
        var pages: [String] = []
        for index in 0..<scan.pageCount {
            try Task.checkCancellation()
            let page = scan.imageOfPage(at: index)
            guard let image = page.cgImage else { throw CocoaError(.fileReadCorruptFile) }
            let results = try await request.perform(on: image, orientation: page.visionOrientation)
            pages.append(text(results))
        }
        return pages
    }
}

struct DocumentOCRView: View {
    @State private var input: OCRInput?
    @State private var photo: PhotosPickerItem?
    @State private var pages: [String] = []
    @State private var notice: String?
    @State private var requestingScan = false
    @State private var showingScanner = false

    var body: some View {
        List {
            if VNDocumentCameraViewController.isSupported {
                Button("Scan document") { requestingScan = true }
                    .disabled(requestingScan)
            }
            PhotosPicker("Import photo", selection: $photo, matching: .images)
                .disabled(requestingScan)
            if let notice { Text(notice) }
            ForEach(pages.indices, id: \.self) { index in
                Section("Page \(index + 1)") {
                    Text(pages[index].isEmpty ? "No text found" : pages[index])
                        .textSelection(.enabled)
                }
            }
        }
        .task(id: requestingScan) {
            guard requestingScan else { return }
            guard VNDocumentCameraViewController.isSupported,
                  await requestCameraAccess() else {
                guard !Task.isCancelled else { return }
                requestingScan = false
                notice = "Camera unavailable. Import a photo to continue."
                return
            }
            guard !Task.isCancelled else { return }
            requestingScan = false
            showingScanner = true
        }
        .fullScreenCover(isPresented: $showingScanner) {
            DocumentScannerRepresentable { scan in
                input = .scan(scan)
            } onError: { error in
                notice = "Scan failed. \(error.localizedDescription) Import a photo to continue."
            }
        }
        .onChange(of: photo) {
            guard let photo else { return }
            input = .photo(photo)
            self.photo = nil
        }
        .task(id: input) {
            guard let input else { return }
            pages = []
            notice = "Recognizing text…"
            do {
                let results = try await readPages(input)
                try Task.checkCancellation()
                pages = results
                notice = nil
            } catch {
                guard !Task.isCancelled else { return }
                notice = "Could not read the document. \(error.localizedDescription)"
            }
            self.input = nil
        }
    }
}
```

## Performance Considerations

### DataScannerViewController

- Use `.fast` quality for barcode-only scanning
- Set `recognizesMultipleItems = false` when only one result is needed
- Disable `isHighFrameRateTrackingEnabled` for barcode scanning to save power
- Limit `recognizedDataTypes` to only what you need
- Stop scanning when processing results to avoid wasted CPU cycles

### VNDocumentCameraViewController

- Pages are returned as `UIImage` at full resolution -- resize before
  processing if memory is a concern
- Process pages sequentially to avoid memory spikes
- Use `autoreleasepool` when processing many pages in a loop
