---
name: coreai
description: "Integrate, specialize, cache, and run custom neural network models (.aimodel and .aimodelc) on Apple silicon with Core AI on iOS 27+. Use when preparing .aimodel assets, running ahead-of-time compilation with coreai-build, managing AIModelCache and bookmarks, running NDArray or ComputeStream inference, or choosing Core AI over Core ML."
---

# Core AI

Integrate, specialize, cache, and run custom neural network models (`.aimodel` and `.aimodelc`) on Apple silicon using the Core AI framework (iOS 27+, iPadOS 27+, Mac Catalyst 27+, macOS 27+, tvOS 27+, visionOS 27+, watchOS 27+).

- Use `coreai` for custom neural network models in `.aimodel` or `.aimodelc` format targeting OS 27+.
- Use `coreml` for non-neural models (decision trees, tabular feature engineering, Create ML models), on-device personalization, Vision `CoreMLRequest`, or apps deploying before iOS 27.
- Use `apple-on-device-ai` for `FoundationModels` sessions, `SystemLanguageModel`, `PrivateCloudComputeLanguageModel`, MLX Swift, llama.cpp, and Core ML Python conversion. To run a Core AI language model through `LanguageModelSession`, export with `coreai-models` and bridge via `CoreAILanguageModel`.
- Use `evaluations` to measure task and product quality on datasets. Reserve Core AI Debugger for checking numerical parity against a reference run.

## Contents

- [Platform Availability and Toolchain Prerequisites](#platform-availability-and-toolchain-prerequisites)
- [Preparing `.aimodel` Assets](#preparing-aimodel-assets)
- [Specialization and Cache Lifetime](#specialization-and-cache-lifetime)
- [Ahead-of-Time Compilation (`coreai-build`)](#ahead-of-time-compilation-coreai-build)
- [Loading Functions and Running Inference](#loading-functions-and-running-inference)
- [Background Inference Entitlement](#background-inference-entitlement)
- [Debugging and Profiling](#debugging-and-profiling)
- [Core AI vs Core ML Decision Boundary](#core-ai-vs-core-ml-decision-boundary)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Platform Availability and Toolchain Prerequisites

- Core AI requires iOS 27.0+, iPadOS 27.0+, Mac Catalyst 27.0+, macOS 27.0+, tvOS 27.0+, visionOS 27.0+, or watchOS 27.0+.
- Guard Simulator-compiled targets with `#if canImport(CoreAI)` and run validation on physical Apple silicon hardware or macOS, because `CoreAI.framework` ships only in device SDKs (`iPhoneOS`, `MacOSX`, `AppleTVOS`, `WatchOS`, `XROS`) and is absent from Simulator SDKs (`iPhoneSimulator`, `AppleTVSimulator`, `WatchSimulator`, `XRSimulator`).
- Install the Metal Toolchain before building targets with `.aimodel` files or invoking `xcrun coreai-build`, because Xcode omits it by default and builds fail with a missing Metal compiler error. Install it via **Xcode > Settings > Components > Other Components > Metal Toolchain** or run the command below.

```bash
xcodebuild -downloadComponent MetalToolchain
```

## Preparing `.aimodel` Assets

1. Optimize weights and graph structure with [Core AI Optimization](https://apple.github.io/coreai-optimization).
2. Export from PyTorch to `.aimodel` using [Core AI PyTorch Extensions](https://apple.github.io/coreai-torch), or export a ready-made model from [Core AI Models](https://github.com/apple/coreai-models).
3. Add the `.aimodel` file to the target in Xcode (confirm it appears in the target's **Compile Sources** build phase), or host it remotely and download at runtime (prefer Background Assets for large or updateable models).
4. Inspect the `.aimodel` in Xcode's model viewer. Check the General tab for parameter count, disk size, compute/storage types, operation distribution, and metadata, and check the Functions tab for exact input/state/output names, shapes, and `?` dynamic dimensions.
5. When validating downloaded assets at runtime, check `AIModelAsset.isValid(at:)` and inspect `AIModelAsset(contentsOf:)` metadata or `summary(includingStatistics:)` before specializing.

## Specialization and Cache Lifetime

A `.aimodel` file is portable across Apple devices. Before inference runs, Core AI specializes it into device- and OS-version-specific executable artifacts stored in `AIModelCache`.

### Cache-First Loading

`AIModel(contentsOf:options:)` specializes automatically on first load and reads from `AIModelCache.default` on later calls with matching URL and `SpecializationOptions`. Check `AIModelCache.default.model(for:options:)` first when you need to show progress UI before a cold specialization.

```swift
import CoreAI
import Foundation

func loadModel(
    from modelURL: URL,
    options: SpecializationOptions = .default,
    onColdStart: @Sendable () async -> Void
) async throws -> AIModel {
    let cache = AIModelCache.default
    if let cached = try cache.model(for: modelURL, options: options) {
        return cached
    }
    await onColdStart()
    return try await AIModel(contentsOf: modelURL, options: options)
}
```

### Specialization Options

- Prefer `SpecializationOptions.default` unless profiling proves an override helps, because the runtime selects CPU, GPU, and Neural Engine placement to minimize latency.
- Use `.cpuOnly` or `SpecializationOptions(preferredComputeUnitKind:)` only when hardware contention or thermal/policy profiling warrants it. Query `ComputeUnitKind.availableKinds` before assuming a specific unit exists.
- Set `options.expectFrequentReshapes = true` for dynamic-shape models whose input dimensions change frequently (such as token-by-token language models) so Core AI skips repeated per-shape specialization overhead and runs the generic dynamic path.

### Pre-Specialization, Persistence, and Bookmarks

- Call `AIModel.specialize(contentsOf:options:cache:cachePolicy:)` after download or feature opt-in to pre-specialize ahead of use. Repeating the call for the same URL and options returns the cached model without re-specializing. Pre-specialization moves *when* device work occurs without shrinking the work itself.
- Choose `AIModelCache.Policy.default` to permit purging under `.storagePressure` and `.sourceAssetChangedOrDeleted`, or use `.persistent` when the app deletes the source `.aimodel` after specializing. `.persistent` is **unavailable on tvOS**, where all cache entries must remain purgeable.
- Persist `model.bookmarkData` before deleting a source `.aimodel` to reclaim storage, because Core AI indexes cache entries by source `.aimodel` URL plus `SpecializationOptions`. Reload via `try AIModel(resolvingBookmark: bookmarkData)` and implement a re-download and re-specialize fallback, since a bookmark does **not** prevent system eviction or OS-update invalidation. `init?(resolvingBookmark:)` returns `nil` when evicted or invalidated and throws on corrupt data.
- Delete obsolete cache entries on model updates with `cache.deleteEntries(for:)`, `cache.deleteEntry(for:options:)`, `AIModelCache.deleteEntry(referencedBy:)`, or `cache.deleteAll()`. If a live `AIModel` still references an entry, deletion is deferred until that instance deallocates.
- Share one specialized cache across an app and its extensions using `AIModelCache(appGroup:)` with the `com.apple.security.application-groups` entitlement.

Load [references/specialization-and-inference.md](references/specialization-and-inference.md) for bookmark recovery, App Group cache wiring, `AIModelAsset` inspection, and `coreai-build` distribution code.

## Ahead-of-Time Compilation (`coreai-build`)

Move the heaviest compilation work off the user's device by compiling `.aimodel` to per-architecture `.aimodelc` files at build time.

```bash
xcrun coreai-build compile MyModel.aimodel \
  --platform iOS \
  --min-deployment-version 27.0 \
  --output compiled/
```

- Output files follow `MyModel.<arch>.aimodelc`, where `<arch>` matches `AIModel.deviceArchitectureName` at runtime.
- Host compiled `.aimodelc` variants remotely (for example with Background Assets), download only the variant matching `AIModel.deviceArchitectureName`, and pass the downloaded URL directly to `AIModel(contentsOf:options:)`.
- Account for AOT platform limits because AOT compilation targets Apple Intelligence-class hardware (A17 Pro+, M1+, Vision Pro M2+) and is **not supported on tvOS or watchOS**. Even with `.aimodelc`, some final on-device specialization still runs.

## Loading Functions and Running Inference

Resolve each named function once. `loadFunction(named:)` returns `nil` for a
missing name and throws for load failures. Retain the model and reuse the
Sendable function across requests. This example expects one row of Float32
features and a contiguous Float32 prediction. Adapt names and dimensions to
the exported signature.

```swift
import CoreAI

struct Classifier {
    enum Failure: Error { case missingFunction, incompatibleInput, incompatibleOutput }

    let model: AIModel
    let function: InferenceFunction

    init(model: AIModel) throws {
        guard let function = try model.loadFunction(named: "main") else {
            throw Failure.missingFunction
        }
        self.model = model
        self.function = function
    }

    func predict(_ values: [Float]) async throws -> [Float] {
        let shape = [1, values.count]
        guard !values.isEmpty,
              case .ndArray(let descriptor) = function.descriptor.inputDescriptor(of: "input"),
              descriptor.scalarType == .float32,
              descriptor.rank == shape.count,
              zip(descriptor.shape, shape).allSatisfy({ $0 == -1 || $0 == $1 }) else {
            throw Failure.incompatibleInput
        }

        let resolved = descriptor.hasDynamicShape
            ? descriptor.resolvingDynamicDimensions(shape)
            : descriptor
        var input = NDArray(descriptor: resolved)
        var writable = input.mutableView(as: Float.self)
        writable.copyElements(fromContentsOf: values)

        var outputs = try await function.run(inputs: ["input": input])
        guard let prediction = outputs.remove("prediction")?.ndArray,
              prediction.scalarType == .float32 else {
            throw Failure.incompatibleOutput
        }
        let view = prediction.view(as: Float.self)
        guard let elements = view.contiguousElements else {
            throw Failure.incompatibleOutput
        }
        return (0..<elements.count).map { elements[$0] }
    }
}
```

Only [dynamic dimensions](https://sosumi.ai/documentation/coreai/ndarraydescriptor/resolvingdynamicdimensions(_:))
marked `-1` can change. For strided output, read indexed elements or copy
them into the required layout. An absent contiguous span does not imply
an empty prediction.

- `NDArray` is read-only by default. Write through `mutableView(as:)` (`NDArray.MutableView`, `~Copyable` and `~Escapable`) and read through `view(as:)` (`NDArray.View`, `~Escapable`).
- Extract outputs from the `~Copyable` `InferenceFunction.Outputs` container with `outputs.remove("name")` and read `.ndArray` or `.pixelBuffer`.
- For image inputs/outputs, inspect `ImageDescriptor` (`width` or `height` of `-1` marks a dynamic dimension) and pass `CVMutablePixelBuffer` / `CVReadOnlyPixelBuffer` via `InferenceFunction.Inputs`.
- For pipelined async execution, Metal `MTLCommandQueue` interoperability, or stateful recurrent/KV-cache models, use `ComputeStream` with `encode(inputs:states:outputViews:to:)`. Load [references/specialization-and-inference.md](references/specialization-and-inference.md) for full `CVMutablePixelBuffer`, `ComputeStream`, and stateful patterns.

## Background Inference Entitlement

On iOS 27+, any Neural Engine inference while the app is in the background—including continued work under `BGContinuedProcessingTask`—requires the `com.apple.developer.background-tasks.continued-processing.inference` entitlement. Without it, background Neural Engine access is disallowed.

## Debugging and Profiling

- Use **Core AI Debugger** (standalone macOS app) to inspect the `.aimodel` operation graph, map ops back to Python source, run on a connected device or Mac, and validate numerical parity against a reference run.
- Use the **Core AI debug gauge** in Xcode to observe live model load, specialization, and inference events during a debug session and hand off captured events to Core AI Debugger or Instruments.
- Use the **Core AI instrument** in Instruments to profile per-op timing and CPU/GPU/Neural Engine dispatch outside the debugger.
- Measure task-level quality and prompt/model regressions with the `evaluations` skill instead of Core AI Debugger.

## Core AI vs Core ML Decision Boundary

| Criterion | Core AI (`coreai`) | Core ML (`coreml`) |
|---|---|---|
| Minimum OS | iOS 27+ (all Apple OS 27+) | iOS 11+ (`.mlpackage` iOS 15+) |
| Model format | `.aimodel` / `.aimodelc` | `.mlpackage` / `.mlmodel` / `.mlmodelc` |
| Best fit | Custom neural networks using latest architectures and Apple silicon inference | Non-neural models (trees, tabular pipelines), Create ML models, on-device personalization, Vision `CoreMLRequest`, pre-iOS 27 targets |
| Simulator build | No Simulator SDK module (device/macOS only) | Supported in Simulator SDK |
| Language models in `LanguageModelSession` | `CoreAILanguageModel` from the separate `coreai-models` package (iOS 27+ target) | Not a `LanguageModel` provider |

## Common Mistakes

1. **Missing Metal Toolchain in Xcode.** Building a target with `.aimodel` files or running `xcrun coreai-build` fails until `MetalToolchain` is installed.
2. **Importing `CoreAI` unconditionally in Simulator builds.** `CoreAI` is absent from Simulator SDKs. Guard Simulator-compiled code with `#if canImport(CoreAI)` and test on physical devices or macOS.
3. **Reloading `AIModel` or calling `loadFunction(named:)` per request.** Both specialization and function loading allocate resources. Cache the `AIModel` and `InferenceFunction` and reuse them across concurrent tasks.
4. **Deleting the source `.aimodel` without saving `bookmarkData` and using `.persistent`.** `AIModel(contentsOf:options:)` requires the source file to index the cache. Without a saved bookmark and fallback re-download path, later launches fail.
5. **Using `AIModelCache.Policy.persistent` on tvOS.** `.persistent` is unavailable on tvOS. Use `.default` on tvOS instead.
6. **Leaving `expectFrequentReshapes` false on token-by-token dynamic models.** Repeated per-shape specialization stalls inference. Enable `expectFrequentReshapes = true` for frequently changing shapes.
7. **Shipping all `.aimodelc` variants inside the app bundle.** AOT builds emit one `.aimodelc` per architecture. Host them remotely and fetch only the file matching `AIModel.deviceArchitectureName`.
8. **Assuming AOT compilation covers tvOS, watchOS, or older chips.** `coreai-build` targets Apple Intelligence-class silicon (A17 Pro+, M1+, Vision Pro M2+) and still performs final on-device specialization.
9. **Running background Neural Engine inference without the Background Inference entitlement.** Add `com.apple.developer.background-tasks.continued-processing.inference` on iOS 27+ when background tasks use the Neural Engine.

## Review Checklist

- [ ] Target OS is 27+ and custom model is a neural network (otherwise route to `coreml`)
- [ ] Metal Toolchain prerequisite documented for build machines and CI
- [ ] Simulator builds guarded with `#if canImport(CoreAI)` if the target compiles for Simulator
- [ ] `AIModel` and `InferenceFunction` loaded once and reused across requests
- [ ] Cold specialization checked via `AIModelCache.default.model(for:options:)` or pre-specialized ahead of user interaction
- [ ] `expectFrequentReshapes = true` set for dynamic-shape models whose input shapes change frequently
- [ ] When deleting source `.aimodel` files, use `.persistent` (excluding tvOS), store `bookmarkData`, and implement `nil`/error re-download recovery
- [ ] Obsolete cache entries deleted via `AIModelCache` when updating models
- [ ] Fetch AOT `.aimodelc` assets per `AIModel.deviceArchitectureName` instead of bundling every architecture
- [ ] `com.apple.developer.background-tasks.continued-processing.inference` added if background Neural Engine inference is required
- [ ] Numerical parity checked in Core AI Debugger and runtime profiled in Core AI instrument on physical hardware

## References

- [Inspect `AIModelAsset`, persist bookmarks, share an App Group cache, and use `CVMutablePixelBuffer`, `ComputeStream` or `CoreAILanguageModel`](references/specialization-and-inference.md)
- See Apple docs for [Core AI](https://sosumi.ai/documentation/coreai) |
  [Integrating on-device AI models in your app with Core AI](https://sosumi.ai/documentation/coreai/integrating-on-device-ai-models-in-your-app-with-core-ai) |
  [Managing model specialization and caching](https://sosumi.ai/documentation/coreai/managing-model-specialization-and-caching) |
  [Compiling Core AI models ahead of time](https://sosumi.ai/documentation/coreai/compiling-core-ai-models-ahead-of-time) |
  [Inspecting, debugging, and profiling Core AI models](https://sosumi.ai/documentation/coreai/inspecting-debugging-and-profiling-core-ai-models) |
  [AIModelCache](https://sosumi.ai/documentation/coreai/aimodelcache) |
  [ComputeStream](https://sosumi.ai/documentation/coreai/computestream) |
  [Background Inference entitlement](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.background-tasks.continued-processing.inference) |
  [Running a Core AI model in a Foundation Models session](https://sosumi.ai/documentation/foundationmodels/running-a-core-ai-model-in-a-foundation-models-session)
- Use official tools and packages from [Core AI Optimization](https://apple.github.io/coreai-optimization) |
  [Core AI PyTorch Extensions](https://apple.github.io/coreai-torch) |
  [Core AI Models](https://github.com/apple/coreai-models) |
  [Core AI Debugger](https://developer.apple.com/core-ai-debugger/)
