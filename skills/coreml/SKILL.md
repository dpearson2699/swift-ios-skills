---
name: coreml
description: "Run Core ML inference in Swift. Use when loading .mlmodel, .mlpackage or .mlmodelc models, making predictions, choosing CPU, GPU or Neural Engine compute units, profiling with MLComputePlan, working with MLTensor, or feeding images to Vision via CoreMLRequest. Use coreai for iOS 27+ .aimodel deployment."
---

# Core ML Swift Integration

Load, configure and profile Core ML models in Swift. Use the prediction and `MLTensor` examples when integrating a model into an iOS app.

- Python-side model conversion, optimization (quantization, palettization, pruning), and framework selection live in the `apple-on-device-ai` skill.
- Custom neural network models in `.aimodel`/`.aimodelc` format targeting iOS 27+ live in the `coreai` skill. Keep Core ML for `.mlpackage`/`.mlmodel`/`.mlmodelc` Swift integration, non-neural models (decision trees, tabular feature engineering), Create ML models, on-device personalization, Vision `CoreMLRequest`, and apps deploying before iOS 27.

See [references/coreml-swift-integration.md](references/coreml-swift-integration.md) for complete code patterns including
actor-based caching, batch inference, image preprocessing, and testing.

## Contents

- [Loading Models](#loading-models)
- [Model Configuration](#model-configuration)
- [Making Predictions](#making-predictions)
- [MLTensor (iOS 18+)](#mltensor-ios-18)
- [Working with MLMultiArray](#working-with-mlmultiarray)
- [Image Preprocessing](#image-preprocessing)
- [Multi-Model Pipelines](#multi-model-pipelines)
- [Vision Integration](#vision-integration)
- [Performance Profiling](#performance-profiling)
- [Model Deployment](#model-deployment)
- [Memory Management](#memory-management)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Loading Models

### Auto-Generated Classes

Add the `.mlmodel` or `.mlpackage` to the app target and load the generated class once. Its input and output types reflect the model’s feature names. In these examples, `MyImageClassifier` is the generated class for an image classifier.

```swift
import CoreML

let config = MLModelConfiguration()
config.computeUnits = .all
let classifier = try await MyImageClassifier.load(configuration: config)
```

### Async Loading (iOS 15+)

When the model is selected at runtime, pass its compiled `.mlmodelc` URL to `MLModel.load(contentsOf:configuration:)`. Keep the returned model with the code that runs inference.

```swift
let model = try await MLModel.load(contentsOf: modelURL, configuration: config)
```

### Compile at Runtime (iOS 16+)

Compile a downloaded `.mlpackage` or `.mlmodel` once per version. On a cache miss, install its temporary output at a stable, versioned URL in Application Support before loading it. Serialize installation so simultaneous requests share the work.

```swift
let compiledURL = try await MLModel.compileModel(at: packageURL)
try FileManager.default.moveItem(at: compiledURL, to: versionedURL)
```

Load [Actor-Based Model Loading and Caching](references/coreml-swift-integration.md#actor-based-model-loading-and-caching) for a Swift 6 cache that shares an in-flight load and keeps `MLModel` isolated.

## Model Configuration

`MLModelConfiguration` controls compute units, GPU access, and model parameters.

### Compute Units Decision Table

| Value | Uses | When to Choose |
|---|---|---|
| `.all` | CPU + GPU + Neural Engine | Default. Let the system decide. |
| `.cpuOnly` | CPU | CPU reference runs, accelerator contention or restricted background work. |
| `.cpuAndGPU` | CPU + GPU | Compare with `.all` when profiling device placement. |
| `.cpuAndNeuralEngine` (iOS 16+) | CPU + Neural Engine | Leave the GPU available for competing work. |

On iOS 27+, any Neural Engine inference while the app is in the background requires the `com.apple.developer.background-tasks.continued-processing.inference` entitlement. This includes `BGContinuedProcessingTask`. Obtain background runtime separately. When accelerator access is restricted, measure a `.cpuOnly` fallback or defer inference.

### Configuration Properties

Allow low-precision accumulation on GPU only after comparing the model’s outputs with representative fixtures. Set `config.allowLowPrecisionAccumulationOnGPU` before loading.

## Making Predictions

### With Auto-Generated Classes

Reuse the generated classifier and read its typed result in the same isolation domain. If generated types inherit `MainActor`, keep their async calls there. For an off-main worker, use a separate model target with nonisolated defaults or the `MLModel` actor pattern in the reference.

```swift
let input = MyImageClassifierInput(image: pixelBuffer)
let output = try await classifier.prediction(input: input)
print(output.classLabel)
```

### With MLDictionaryFeatureProvider

For a dynamically selected model, check its `modelDescription` for feature names, types and shapes. A classifier with one image input might use the following.

```swift
let inputFeatures = try MLDictionaryFeatureProvider(dictionary: [
    "image": MLFeatureValue(pixelBuffer: pixelBuffer)
])
```

### Prediction Inside Async Workflows

The iOS 17+ asynchronous `prediction(from:options:)` overload supplies default options. In an async function, use `await` even when omitting `options`.

```swift
let output = try await model.prediction(from: inputFeatures)
let label = output.featureValue(for: "classLabel")?.stringValue
```

- Concurrent stateless async predictions on one model are thread-safe. Bound in-flight inputs and discard stale results after cancellation. Core ML handles cancellation on a best-effort basis.
- Serialize synchronous calls on a shared model, or give each worker queue its own instance if memory allows. In Swift 6, keep the non-`Sendable` model in its owner and pass images or other transferable values across isolation boundaries.

See [Prediction in Async Workflows](references/coreml-swift-integration.md#prediction-in-async-workflows) for a live stream that limits outstanding work.

### Batch Prediction

For a known set of inputs, measure batch performance and limit batch size to fit the memory budget.

```swift
let batchInputs = try MLArrayBatchProvider(array: inputs.map { input in
    try MLDictionaryFeatureProvider(dictionary: ["image": MLFeatureValue(pixelBuffer: input)])
})
let batchOutput = try model.predictions(fromBatch: batchInputs)
for i in 0..<batchOutput.count {
    let result = batchOutput.features(at: i)
    print(result.featureValue(for: "classLabel")?.stringValue ?? "unknown")
}
```

Use `predictions(fromBatch:)` for the no-options batch path. Pass both arguments to `predictions(from:options:)` when supplying `MLPredictionOptions`.

Validate one input first, then verify batch count, order, feature types and agreement with individual predictions.

### Stateful Prediction (iOS 18+)

Create one `MLState` per independent stream. In an async loop, await each prediction before advancing the same state.

```swift
let state = model.makeState()
for frame in audioFrames {
    let input = try MLDictionaryFeatureProvider(dictionary: [
        "audio_features": MLFeatureValue(multiArray: frame)
    ])
    let output = try await model.prediction(from: input, using: state)
    print(output.featureValue(for: "label")?.stringValue ?? "unknown")
}
```

`MLState` conforms to `Sendable`. Only one prediction may use a given state at a time. Keep buffer reads and writes outside inference. Replace the state to start a fresh sequence. See [Stateful Predictions](references/coreml-swift-integration.md#stateful-predictions-with-mlstate-ios-18) for a synchronous actor method that prevents reentrancy.

## MLTensor (iOS 18+)

`MLTensor` is a Swift-native multidimensional array for pre/post-processing.
Operations run lazily -- call `await tensor.shapedArray(of:)` to materialize results.

```swift
import CoreML

// Creation
let tensor = MLTensor([1.0, 2.0, 3.0, 4.0])
let zeros = MLTensor(zeros: [3, 224, 224], scalarType: Float.self)

// Reshaping
let reshaped = tensor.reshaped(to: [2, 2])

// Math operations
let softmaxed = tensor.softmax(alongAxis: -1)
let centered = tensor - tensor.mean()

// Interop with MLShapedArray / MLMultiArray
let shaped = await tensor.shapedArray(of: Float.self)
let multiArray = MLMultiArray(shaped)
let shapedAgain = MLShapedArray<Float>(multiArray)
```

Do not invent `MLTensor` APIs for statistics or bridging. Avoid examples such as
`MLTensor(multiArray)`, `tensor.std()`, `tensor.standardDeviation()`, direct
lazy-buffer access, or synchronous extraction. Perform unsupported DSP/statistics
outside the tensor pipeline or with source-confirmed tensor operations.

## Working with MLMultiArray

`MLMultiArray` is the primary data exchange type for non-image model inputs and
outputs. Use it when the auto-generated class expects array-type features.

```swift
// Create a 3D array: [batch, sequence, features]
let array = try MLMultiArray(shape: [1, 128, 768], dataType: .float32)

// Write values
for i in 0..<128 {
    array[[0, i, 0] as [NSNumber]] = NSNumber(value: Float(i))
}

// Read values
let value = array[[0, 0, 0] as [NSNumber]].floatValue

let data: [Float] = [1.0, 2.0, 3.0]
let shaped = MLShapedArray(scalars: data, shape: [3])
let fromShaped = MLMultiArray(shaped)
```

See [MLMultiArray Creation and Manipulation](references/coreml-swift-integration.md#mlmultiarray-creation-and-manipulation) for shape, indexing and scalar extraction.

## Image Preprocessing

For image inputs, use Vision’s `CoreMLRequest` to handle image conversion,
orientation, cropping and scaling. For direct prediction, match the model’s
pixel format, dimensions and training-time preprocessing.

Load [Image Preprocessing](references/coreml-swift-integration.md#image-preprocessing)
for a checked `CVPixelBuffer` conversion from a `CGImage`.

## Multi-Model Pipelines

For a synchronous pipeline, run these steps serially on a worker that owns all three models.

```swift
let preprocessed = try preprocessor.prediction(from: rawInput)
let mainOutput = try mainModel.prediction(from: preprocessed)
let finalOutput = try postprocessor.prediction(from: mainOutput)
```

For Xcode-managed pipelines, use the pipeline model type in the `.mlpackage`.
Profile the complete pipeline on the target device before choosing compute units.

## Vision Integration

Use `CoreMLRequest` on iOS 18+ for Vision image preprocessing. Match the crop, scale and orientation to training. Prepare the model and container once, then perform the request with each image.

```swift
import Vision
import CoreML

let model = try await MLModel.load(contentsOf: modelURL, configuration: config)
let container = try CoreMLModelContainer(model: model)
let request = CoreMLRequest(model: container)
let results = try await request.perform(on: cgImage)
let labels = results.compactMap { $0 as? ClassificationObservation }
```

See [Vision and Core ML](references/coreml-swift-integration.md#vision--core-ml-pipelines) for a reusable request and the legacy `VNCoreMLRequest` path. Use the `vision-framework` skill for text, barcode and document requests.

## Performance Profiling

### MLComputePlan (iOS 17.4+)

Inspect the preferred compute device and estimated cost of each operation, then measure actual execution with Instruments.
Load [MLComputePlan Detailed Usage](references/coreml-swift-integration.md#mlcomputeplan-detailed-usage-ios-174)
for model-structure traversal, device usage, and estimated-cost inspection.

### Instruments

Use the **Core ML** instrument to compare uncached and cached model loads, first prediction and steady-state latency. Check device placement and peak memory on target hardware outside the debugger.

## Model Deployment

Bundle small offline-critical models. Prefer Background Assets for large or updateable model assets. Apple deprecated On-Demand Resources and `NSBundleResourceRequest` in iOS 27. Migrate the asset packs to Background Assets, remove ODR tags and requests, then disable On-Demand Resources in the target. Check current App Store Connect size limits for the delivery method.

For server delivery, verify the downloaded version, compile it once and keep the previous working version available until the new model passes a test prediction.

## Memory Management

- Retain the model for active work, including permitted background inference. Release idle models when a feature closes or the app receives `UIApplication.didReceiveMemoryWarningNotification`. Reload on demand.
- Count weights, activations and concurrent input and output buffers when profiling peak memory. Measure on the lowest-memory supported physical device.
- See [Background Model Loading and App Lifecycle](references/coreml-swift-integration.md#background-model-loading-and-app-lifecycle) for eviction and cancellation.

## Common Mistakes

| Symptom | Correction |
| --- | --- |
| The interface stalls on first use | Load asynchronously and move image conversion and synchronous prediction off the main actor. |
| Results differ from the training pipeline | Verify names, data types, shapes, orientation, crop and normalization against a known fixture. |
| Repeated load spikes | Share in-flight loads and reuse the loaded instance for the same version and configuration. |
| Ordered predictions corrupt state | Serialize the entire prediction for each state. An actor can accept another call while awaiting a result. |
| The model fails after an update | Keep a working fallback and distinguish a missing file, invalid input, load failure and cancellation. |
| Expected accelerator speedup is missing | Check `MLComputePlan`, profile actual dispatch and compare end-to-end latency. |

## Review Checklist

- [ ] Use generated types for a known model or verify dynamic inputs against the model description.
- [ ] Load asynchronously, persist runtime compilations by version and reuse the loaded model.
- [ ] Serialize synchronous access per instance and bound async work and batch size.
- [ ] Serialize all access to each `MLState` and reset it between independent sequences.
- [ ] Match preprocessing and compare single and batch predictions with known results.
- [ ] Verify background runtime and the iOS 27+ entitlement before using the Neural Engine in the background.
- [ ] Check asset delivery and migrate existing ODR use to Background Assets.
- [ ] Test failures, cancellation, idle eviction and measured performance on physical devices.

## References

- [Preprocess images, work with `MLMultiArray`, cache downloaded models or profile with `MLComputePlan`](references/coreml-swift-integration.md)
- Use `apple-on-device-ai` for Python model conversion and optimization.
- Use the `coreai` skill for custom neural network `.aimodel`/`.aimodelc` runtimes on iOS 27+
- See [Core ML](https://sosumi.ai/documentation/coreml) |
  [MLModel](https://sosumi.ai/documentation/coreml/mlmodel) |
  [Async prediction](https://sosumi.ai/documentation/coreml/mlmodel/prediction(from:options:)-3vg03) |
  [MLState](https://sosumi.ai/documentation/coreml/mlstate) |
  [Improve Core ML integration with async prediction](https://sosumi.ai/videos/play/wwdc2023/10049) |
  [MLTensor](https://sosumi.ai/documentation/coreml/mltensor) |
  [MLComputePlan](https://sosumi.ai/documentation/coreml/mlcomputeplan-1w21n) |
  [Background Assets](https://sosumi.ai/documentation/backgroundassets) |
  [Background Inference entitlement](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.background-tasks.continued-processing.inference)
