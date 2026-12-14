# Core ML Swift Integration Reference

Use these Swift 6.4 patterns on iOS 26 and 27. Substitute your model’s feature names, dimensions and preprocessing. The image examples assume an upright 224 × 224 RGB image and a `classLabel` string output.

## Contents
- Actor-Based Model Loading and Caching
- Auto-Generated Class Usage
- Manual MLFeatureProvider
- Prediction in Async Workflows
- MLBatchProvider for Batch Inference
- Stateful Predictions with MLState (iOS 18+)
- Image Preprocessing
- MLMultiArray Creation and Manipulation
- MLTensor Advanced Operations
- Vision + Core ML Pipelines
- NaturalLanguage Integration
- MLComputePlan Detailed Usage (iOS 17.4+)
- Background Model Loading and App Lifecycle
- Error Handling
- Testing Patterns
- Memory Management Best Practices

## Actor-Based Model Loading and Caching

Use one manager per compiled model version and compute configuration. Compile a downloaded model once and move the output to a stable URL before constructing the manager. Retain that manager across requests.

Store an in-flight task before the first suspension. A second caller then joins the same load even if the actor accepts it during the wait. Clear only a failed task that still owns the cache entry. Cancelling one caller should leave a load shared with other callers intact.

`ImageClassifier` owns the non-`Sendable` `MLModel`. The actor’s synchronous method serializes prediction and returns a string. The [pixel buffer helper](#cvpixelbuffer-from-cgimage) below scales to the model’s full input rectangle.

```swift
import CoreML
import CoreGraphics

actor ImageClassifier {
    private let model: MLModel

    init(model: sending MLModel) {
        self.model = model
    }

    func classify(_ image: CGImage) throws -> String {
        try Task.checkCancellation()
        let buffer = try createPixelBuffer(from: image, width: 224, height: 224)
        let input = try MLDictionaryFeatureProvider(dictionary: [
            "image": MLFeatureValue(pixelBuffer: buffer)
        ])
        let output = try model.prediction(from: input)
        guard let label = output.featureValue(for: "classLabel")?.stringValue else {
            throw CocoaError(.coderInvalidValue)
        }
        return label
    }
}

actor ModelManager {
    private let compiledURL: URL
    private let computeUnits: MLComputeUnits
    private var cached: Task<ImageClassifier, Error>?

    init(compiledURL: URL, computeUnits: MLComputeUnits = .all) {
        self.compiledURL = compiledURL
        self.computeUnits = computeUnits
    }

    func classifier() async throws -> ImageClassifier {
        if let cached { return try await cached.value }

        let load = Task { [compiledURL, computeUnits] in
            let config = MLModelConfiguration()
            config.computeUnits = computeUnits
            let model = try await MLModel.load(contentsOf: compiledURL, configuration: config)
            return ImageClassifier(model: model)
        }
        cached = load
        do {
            return try await load.value
        } catch {
            if cached == load { cached = nil }
            throw error
        }
    }

    func evict() {
        cached = nil
    }
}
```

### Usage with SwiftUI

Inject the retained manager into the view model. Use a view’s `.task(id:)` to cancel superseded requests and check cancellation before displaying a result.

```swift
import Observation

@MainActor
@Observable
final class ClassifierViewModel {
    private let manager: ModelManager
    private(set) var label: String?

    init(manager: ModelManager) {
        self.manager = manager
    }

    func classify(_ image: CGImage) async throws {
        let classifier = try await manager.classifier()
        let result = try await classifier.classify(image)
        try Task.checkCancellation()
        label = result
    }
}
```

## Auto-Generated Class Usage

With a model in the app target, pass the generated classifier into the worker and reuse it. This synchronous variant assumes generated types in a target with nonisolated defaults and runs on the model’s serial executor. Use `classifier.model` when a Vision container needs the underlying `MLModel`.

```swift
import CoreML

func classifyWithGeneratedClass(
    _ image: CVPixelBuffer,
    classifier: MyImageClassifier
) throws -> (label: String, confidence: Double) {
    let input = MyImageClassifierInput(image: image)
    let output = try classifier.prediction(input: input)
    let label = output.classLabel
    return (label, output.classLabelProbs[label] ?? 0)
}
```

## Manual MLFeatureProvider

Implement `MLFeatureProvider` when you need custom input construction.

```swift
import CoreML

nonisolated final class CustomImageInput: MLFeatureProvider {
    let image: CVPixelBuffer
    let confidenceThreshold: Double

    var featureNames: Set<String> {
        ["image", "confidence_threshold"]
    }

    func featureValue(for featureName: String) -> MLFeatureValue? {
        switch featureName {
        case "image":
            return MLFeatureValue(pixelBuffer: image)
        case "confidence_threshold":
            return MLFeatureValue(double: confidenceThreshold)
        default:
            return nil
        }
    }

    init(image: CVPixelBuffer, confidenceThreshold: Double = 0.5) {
        self.image = image
        self.confidenceThreshold = confidenceThreshold
    }
}
```

Supply `CustomImageInput` to `model.prediction(from:)` when the model declares both `image` and `confidence_threshold`.

## Prediction in Async Workflows

Use iOS 17+ async `prediction(from:options:)` for inputs arriving over time. The default options allow `try await model.prediction(from: input)`. A single consumer keeps one prediction in flight. For a live preview, construct the stream with `bufferingPolicy: .bufferingNewest(1)` to discard obsolete frames. For a recording that requires every frame, make the producer wait for capacity.

```swift
import CoreML
import CoreGraphics

@concurrent
func classifyStream(
    _ frames: AsyncStream<CGImage>,
    compiledURL: URL,
    report: @Sendable (String) async -> Void
) async throws {
    let model = try await MLModel.load(contentsOf: compiledURL)
    for await frame in frames {
        try Task.checkCancellation()
        let buffer = try createPixelBuffer(from: frame, width: 224, height: 224)
        let input = try MLDictionaryFeatureProvider(dictionary: [
            "image": MLFeatureValue(pixelBuffer: buffer)
        ])
        let output = try await model.prediction(from: input)
        try Task.checkCancellation()
        guard let label = output.featureValue(for: "classLabel")?.stringValue else {
            throw CocoaError(.coderInvalidValue)
        }
        await report(label)
    }
}
```

Async stateless predictions support concurrency on one instance. Swift 6 still checks transfers of the model and feature providers across isolation boundaries. Keep them within their owner, cap outstanding work and measure peak memory. Check cancellation before publishing results because prediction may finish after the task is cancelled.

## MLBatchProvider for Batch Inference

```swift
import CoreML

func batchClassify(images: [CVPixelBuffer], model: MLModel) throws -> [(label: String, confidence: Double)] {
    let batchInputs = try MLArrayBatchProvider(array: images.map { buffer in
        try MLDictionaryFeatureProvider(dictionary: [
            "image": MLFeatureValue(pixelBuffer: buffer),
        ])
    })

    let batchOutput = try model.predictions(fromBatch: batchInputs)

    var results: [(String, Double)] = []
    for i in 0..<batchOutput.count {
        let features = batchOutput.features(at: i)
        let label = features.featureValue(for: "classLabel")?.stringValue ?? "unknown"
        let probs = features.featureValue(for: "classLabelProbs")?.dictionaryValue ?? [:]
        let confidence = probs[label]?.doubleValue ?? 0
        results.append((label, confidence))
    }
    return results
}
```

Choose the batch overload based on whether you need explicit prediction options.

```swift
// No explicit prediction options
let output = try model.predictions(fromBatch: batchInputs)

// Explicit prediction options
let options = MLPredictionOptions()
let outputWithOptions = try model.predictions(from: batchInputs, options: options)
```

The `from:` label requires an `options:` argument. Use `fromBatch:` when omitting options.

## Stateful Predictions with MLState (iOS 18+)

Retain one state per independent audio sequence. Feed frames from one ordered producer. The synchronous actor method keeps the state isolated throughout prediction. An actor method that suspends during prediction can admit another call on the same state.

```swift
import CoreML

nonisolated enum ClassifierError: Error {
    case noActiveSession
}

actor AudioClassifier {
    private let model: MLModel
    private var state: MLState?

    init(model: sending MLModel) {
        self.model = model
    }

    func beginSession() {
        state = model.makeState()
    }

    func classify(audioFeatures: MLShapedArray<Float>) throws -> String {
        guard let state else {
            throw ClassifierError.noActiveSession
        }
        let input = try MLDictionaryFeatureProvider(dictionary: [
            "audio_features": MLFeatureValue(multiArray: MLMultiArray(audioFeatures)),
        ])
        let output = try model.prediction(from: input, using: state)
        return output.featureValue(for: "label")?.stringValue ?? "unknown"
    }

    func endSession() {
        state = nil
    }
}
```

For an async pipeline use `try await model.prediction(from: input, using: state)` in a single ordered loop. Both overloads require exclusive access to the same `MLState`. Even though it conforms to `Sendable`, wait for prediction to finish before reading or writing its buffers. End a session to release its state and call `makeState()` again for a new sequence.

## Image Preprocessing

### CVPixelBuffer from CGImage

This conversion stretches the full image to the requested size. Use the training pipeline’s crop or letterbox step first if it preserves aspect ratio.

```swift
import CoreVideo
import CoreGraphics

nonisolated func createPixelBuffer(from cgImage: CGImage, width: Int, height: Int) throws -> CVPixelBuffer {
    let attrs: [CFString: Any] = [
        kCVPixelBufferCGImageCompatibilityKey: true,
        kCVPixelBufferCGBitmapContextCompatibilityKey: true,
    ]

    var pixelBuffer: CVPixelBuffer?
    let status = CVPixelBufferCreate(
        kCFAllocatorDefault,
        width, height,
        kCVPixelFormatType_32ARGB,
        attrs as CFDictionary,
        &pixelBuffer
    )
    guard status == kCVReturnSuccess, let buffer = pixelBuffer else {
        throw ImageError.pixelBufferCreationFailed
    }

    guard CVPixelBufferLockBaseAddress(buffer, []) == kCVReturnSuccess else {
        throw ImageError.bufferLockFailed
    }
    defer { CVPixelBufferUnlockBaseAddress(buffer, []) }

    guard let context = CGContext(
        data: CVPixelBufferGetBaseAddress(buffer),
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: CVPixelBufferGetBytesPerRow(buffer),
        space: CGColorSpaceCreateDeviceRGB(),
        bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue
    ) else {
        throw ImageError.contextCreationFailed
    }

    context.draw(cgImage, in: CGRect(x: 0, y: 0, width: width, height: height))
    return buffer
}

enum ImageError: Error {
    case bufferLockFailed
    case pixelBufferCreationFailed
    case contextCreationFailed
}
```

For `CIImage` sources, use `CIContext.render(_:to:)` into a `CVPixelBuffer`
created with `kCVPixelFormatType_32BGRA`.

## MLMultiArray Creation and Manipulation

Use a shaped array with the expected scalar type. Indexing through `MLMultiArray` respects the model’s strides. Check a dynamically supplied array’s `dataType` before constructing a typed `MLShapedArray` from it.

```swift
import CoreML

let values: [Float] = [1, 2, 3, 4, 5, 6]
let shaped = MLShapedArray(scalars: values, shape: [1, 2, 3])
let array = MLMultiArray(shaped)
let last = array[[0, 1, 2] as [NSNumber]].floatValue
let featureValue = MLFeatureValue(multiArray: array)
let recovered = MLShapedArray<Float>(array).scalars
```

## MLTensor Advanced Operations (iOS 18+)

```swift
import CoreML

// Creation patterns
let tensor1D = MLTensor([1.0, 2.0, 3.0, 4.0])
let zeros = MLTensor(zeros: [3, 224, 224], scalarType: Float.self)
let ones = MLTensor(ones: [2, 2], scalarType: Float.self)

// Reshaping
let reshaped = tensor1D.reshaped(to: [2, 2])
let expanded = tensor1D.expandingShape(at: 0)   // [1, 4]

// Arithmetic and reduction
let sum = tensor1D + ones.reshaped(to: [4])
let mean = tensor1D.mean()
let argmax = tensor1D.argmax()

// Activation functions
let softmaxed = tensor1D.softmax(alongAxis: -1)

// Interop with MLShapedArray / MLMultiArray
let shaped = await tensor1D.shapedArray(of: Float.self) // MLShapedArray<Float>
let multiArray = MLMultiArray(shaped)
let shapedAgain = MLShapedArray<Float>(multiArray)

// Concatenation
let a = MLTensor([1.0, 2.0])
let b = MLTensor([3.0, 4.0])
let concatenated = MLTensor(concatenating: [a, b], alongAxis: 0)

// Normalization pattern (e.g., ImageNet preprocessing)
func normalize(_ tensor: MLTensor, mean: [Float], std: [Float]) -> MLTensor {
    let meanTensor = MLTensor(mean)
    let stdTensor = MLTensor(std)
    return (tensor - meanTensor) / stdTensor
}
```

## Vision + Core ML Pipelines

### Modern API (iOS 18+)

Prepare a request once for a classifier. Pass correctly oriented images or supply their orientation to Vision. A detector or image-to-image model may return different observation types.

```swift
import CoreML
import Vision

func makeRequest(at compiledURL: URL) async throws -> CoreMLRequest {
    let model = try await MLModel.load(contentsOf: compiledURL)
    let container = try CoreMLModelContainer(model: model)
    return CoreMLRequest(model: container)
}

func classifyImage(
    _ image: CGImage,
    with request: CoreMLRequest
) async throws -> [ClassificationObservation] {
    let results = try await request.perform(on: image)
    return results.compactMap { $0 as? ClassificationObservation }
}
```

### Legacy API

For an existing `VNCoreMLRequest` pipeline, return value types to the UI. This one-shot adapter creates the model and request on the worker. For a stream, keep both with the same serial worker across frames.

```swift
import Vision

@concurrent
func classifyLegacy(
    _ image: CGImage,
    compiledURL: URL
) async throws -> [(label: String, confidence: Float)] {
    let model = try await MLModel.load(contentsOf: compiledURL)
    let request = VNCoreMLRequest(model: try VNCoreMLModel(for: model))
    request.imageCropAndScaleOption = .centerCrop
    try VNImageRequestHandler(cgImage: image).perform([request])
    let labels = request.results as? [VNClassificationObservation] ?? []
    return labels.map { ($0.identifier, $0.confidence) }
}
```

## NaturalLanguage Integration

Load `NLModel` once from the compiled URL for a supported NLP classifier, then pass it to the prediction code.

```swift
import NaturalLanguage

func analyzeSentiment(
    text: String,
    using nlModel: NLModel
) -> (label: String, confidence: Double)? {
    guard let label = nlModel.predictedLabel(for: text) else { return nil }
    let hypotheses = nlModel.predictedLabelHypotheses(for: text, maximumCount: 1)
    let confidence = hypotheses[label] ?? 0
    return (label, confidence)
}
```

## MLComputePlan Detailed Usage (iOS 17.4+)

```swift
import CoreML

func profileModel(at url: URL) async throws {
    let config = MLModelConfiguration()
    config.computeUnits = .all
    let computePlan = try await MLComputePlan.load(contentsOf: url, configuration: config)

    guard case let .program(program) = computePlan.modelStructure,
          let mainFunction = program.functions["main"] else {
        print("Model is not an ML program or has no main function")
        return
    }

    for operation in mainFunction.block.operations {
        let opName = operation.operatorName
        if let deviceUsage = computePlan.deviceUsage(for: operation) {
            print("  \(opName): \(deviceUsage.preferred)")
        }
        if let cost = computePlan.estimatedCost(of: operation) {
            print("    Estimated weight: \(cost.weight)")
        }
    }
}
```

### Interpreting MLComputePlan Results

The plan describes preferred devices and estimated relative costs. Profile the actual workload with Instruments. For expensive CPU operations, inspect operator support and data transfers before changing the model or restricting compute units.

## Background Model Loading and App Lifecycle

Call `await manager.evict()` when the feature is idle or a memory warning arrives and no active task needs the cache. It drops the cached reference. A caller retaining a classifier can finish its work. Avoid evicting during a load because the next request could start a duplicate load.

Keep models needed by authorized background work until the task completes or expires. On expiration, cancel inference, discard late output, finish cleanup and report completion once. Restore an evicted model on demand.

## Error Handling

Treat cancellation separately from model failure. On a load error, check file integrity, deployment target and storage before retrying. Reject malformed input and report the failed feature without logging sensitive model inputs.

### Common Error Types

| Error | Cause | Fix |
|---|---|---|
| `MLModel` file not found | Wrong bundle path or missing target membership | Verify file is in correct target |
| Compilation failure | Corrupted `.mlpackage` or unsupported ops | Re-export from coremltools |
| Input shape mismatch | Wrong image dimensions or tensor shape | Match model's expected input shape |
| Out of memory | Model too large for device | Reduce in-flight buffers, batch size or model size |
| Compute unit fallback | Ops unsupported on requested device | Use `.all` or check `MLComputePlan` |

For MLTensor preprocessing, keep examples to source-confirmed operations. Do not
use `MLTensor(multiArray)`, `tensor.std()`, `tensor.standardDeviation()`, direct
lazy-buffer access, or synchronous extraction unless Apple documents that exact
API and availability.

## Testing Patterns

Add `Pets.mlpackage` and a fixed, upright `dog.png` fixture to the test target. Xcode compiles the model to `Pets.mlmodelc`. The expected output here is the label `dog`. Replace it with a known label for your fixture.

```swift
import Testing
import ImageIO
import Foundation

private final class ModelFixture {}

@Test func classifyReferenceImage() async throws {
    let bundle = Bundle(for: ModelFixture.self)
    let url = try #require(bundle.url(forResource: "Pets", withExtension: "mlmodelc"))
    let photo = try #require(bundle.url(forResource: "dog", withExtension: "png"))
    let source = try #require(CGImageSourceCreateWithURL(photo as CFURL, nil))
    let image = try #require(CGImageSourceCreateImageAtIndex(source, 0, nil))
    let manager = ModelManager(compiledURL: url, computeUnits: .cpuOnly)
    let classifier = try await manager.classifier()
    let label = try await classifier.classify(image)
    #expect(label == "dog")
}
```

Use the same fixtures to compare batch order, labels and numeric tolerances across compute configurations. Record cold load, warm prediction latency and peak memory on supported hardware. Set performance budgets from the app’s workload.

## Memory Management Best Practices

1. **Release idle models.** When the scene enters the background, unload
   models that no active task needs. Reload on demand.
2. **Choose compute units by context.** Prefer `.all` for foreground work.
   On iOS 27+, background Neural Engine inference requires
   `com.apple.developer.background-tasks.continued-processing.inference`.
   The entitlement does not grant background runtime. If the app cannot
   use accelerators for a permitted background task, profile `.cpuOnly`
   or defer the prediction until the foreground.
3. **Prefer compiled models.** `.mlmodelc` loads faster and uses less transient
   memory than compiling `.mlpackage` at runtime. If a model is downloaded as
   `.mlmodel` or `.mlpackage`, compile once with `MLModel.compileModel(at:)`,
   move the `.mlmodelc` out of Core ML's temporary location, and cache it by
   model version. Do not call `compileModel(at:)` on every launch for the same
   model.
4. **Validate on physical devices.** Measure model load, first prediction,
   repeated predictions, background/foreground transitions, and low-memory
   behavior on the lowest-memory supported device.
5. **Bound concurrency.** Serialize synchronous calls on a shared model or
   use separate instances on independent worker queues. Limit concurrent
   async inputs even when the model supports them.
6. **Release batch providers promptly.** Large `MLArrayBatchProvider` instances
   hold references to all input data.
