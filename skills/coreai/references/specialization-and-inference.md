# Core AI Specialization, Caching, and Inference Reference

Detailed Swift patterns for `AIModelAsset` inspection, `AIModelCache` lifetime management, ahead-of-time `.aimodelc` resolution, image and stateful inference, `ComputeStream` pipelining, and bridging Core AI language models into `FoundationModels`. All APIs require iOS 27.0+ / macOS 27.0+ unless noted.

## Contents

- [Validating and Inspecting `AIModelAsset`](#validating-and-inspecting-aimodelasset)
- [Cache Policies, Bookmarks, and Source Deletion](#cache-policies-bookmarks-and-source-deletion)
- [Sharing Specializations Across App Groups](#sharing-specializations-across-app-groups)
- [Updating Models and Evicting Stale Entries](#updating-models-and-evicting-stale-entries)
- [Ahead-of-Time `.aimodelc` Asset Selection](#ahead-of-time-aimodelc-asset-selection)
- [Image Inference with `CVMutablePixelBuffer`](#image-inference-with-cvmutablepixelbuffer)
- [Stateful Inference and `ComputeStream` Pipelining](#stateful-inference-and-computestream-pipelining)
- [Running a Core AI LLM in `LanguageModelSession`](#running-a-core-ai-llm-in-languagemodelsession)

## Validating and Inspecting `AIModelAsset`

Validate downloaded `.aimodel` bundles before specializing and inspect their function signatures, storage types, and compute types via `AIModelAsset`.

```swift
import CoreAI
import Foundation

struct AssetInspection: Sendable {
    let functionNames: [String]
    let computeTypes: [String]
    let storageTypes: [String]
}

func inspectAsset(at url: URL) throws -> AssetInspection {
    guard AIModelAsset.isValid(at: url) else {
        throw AssetError(kind: .corruptedMetadata, debugMessage: "Invalid .aimodel at \(url.lastPathComponent)")
    }
    let asset = try AIModelAsset(contentsOf: url)
    let summary = try asset.summary(includingStatistics: true)
    return AssetInspection(
        functionNames: summary?.functions.map(\.name) ?? [],
        computeTypes: summary?.computeTypes ?? [],
        storageTypes: summary?.storageTypes.map(\.typeName) ?? []
    )
}
```

Use `asset.updateMetadata { ... }` during build or asset-prep tooling to write standard fields (`author`, `license`, `description`, `creationDate`) or typed `creatorDefinedMetadata` values, and `asset.removeDerivedArtifacts()` to strip derived files from an unspecialized asset.

## Cache Policies, Bookmarks, and Source Deletion

Reserve a stable source URL and a separate bookmark file for each model
revision and options combination. Use an app-owned, replaceable download.
Keep bundled assets intact. Share one store across concurrent callers, then
retain the loaded model and function for repeated inference.

Have `installSource` validate the download and install it atomically. Clean up
partial downloads there. A missing or invalid specialization triggers a
retry from the local source if it still exists. Persist the new bookmark
before deleting the source. Storage cleanup errors must leave a usable
model available to the caller.

```swift
import CoreAI
import Foundation

#if !os(tvOS)
actor BookmarkModelStore {
    private let bookmarkURL: URL
    private let sourceURL: URL
    private let files: FileManager
    private let installSource: @Sendable (URL) async throws -> Void
    private let reportStorageError: @Sendable (any Error) -> Void
    private var loading: Task<AIModel, any Error>?

    init(
        bookmarkURL: URL,
        sourceURL: URL,
        files: FileManager,
        installSource: @escaping @Sendable (URL) async throws -> Void,
        reportStorageError: @escaping @Sendable (any Error) -> Void
    ) {
        self.bookmarkURL = bookmarkURL
        self.sourceURL = sourceURL
        self.files = files
        self.installSource = installSource
        self.reportStorageError = reportStorageError
    }

    func loadModel() async throws -> AIModel {
        if let loading { return try await loading.value }
        let task = Task { try await restoreOrDownload() }
        loading = task
        defer { loading = nil }
        return try await task.value
    }

    private func restoreOrDownload() async throws -> AIModel {
        if files.fileExists(atPath: bookmarkURL.path) {
            let bookmark = try Data(contentsOf: bookmarkURL)
            if let model = try? AIModel(resolvingBookmark: bookmark) {
                return model
            }
        }
        if !files.fileExists(atPath: sourceURL.path) {
            try await installSource(sourceURL)
        }
        let model = try await AIModel.specialize(
            contentsOf: sourceURL,
            options: .default,
            cache: .default,
            cachePolicy: .persistent
        )
        do {
            try model.bookmarkData.write(to: bookmarkURL, options: .atomic)
            try files.removeItem(at: sourceURL)
        } catch {
            reportStorageError(error)
        }
        return model
    }
}
#endif
```

On tvOS, keep the source in purgeable storage and use `.default`. Check for
the local file first, then use `AIModelCache.default.model(for:options:)`.
Download only a missing file. Budget for a fresh specialization after eviction.
On iOS, retry failed cleanup separately after confirming the bookmark resolves.
Replace corrupt assets before retrying. Retain valid downloads if specialization
fails transiently.

For finer purge control without `.persistent`, construct `AIModelCache.Policy(purgeConditions:)` with combinations of `.storagePressure` and `.sourceAssetChangedOrDeleted`.

## Sharing Specializations Across App Groups

Share specialized artifacts between an app and its extensions (such as widgets or share extensions) by targeting an `AIModelCache(appGroup:)` backed by `com.apple.security.application-groups`.

```swift
import CoreAI
import Foundation

func loadSharedModel(
    appGroup: String,
    sharedModelURL: URL,
    options: SpecializationOptions = .default
) async throws -> AIModel? {
    guard let groupCache = AIModelCache(appGroup: appGroup) else {
        return nil
    }
    if let existing = try groupCache.model(for: sharedModelURL, options: options) {
        return existing
    }
    #if os(tvOS)
    let policy: AIModelCache.Policy = .default
    #else
    let policy: AIModelCache.Policy = .persistent
    #endif
    return try await AIModel.specialize(
        contentsOf: sharedModelURL,
        options: options,
        cache: groupCache,
        cachePolicy: policy
    )
}
```

`AIModelCache(appGroup:)` returns `nil` when the identifier is invalid or the App Groups entitlement is missing.

## Updating Models and Evicting Stale Entries

Delete old cache entries before replacing a downloaded `.aimodel` on disk. If an existing `AIModel` instance is still alive, Core AI defers removing its backing cache entry until deallocation.

```swift
import CoreAI
import Foundation

func replaceAndRespecialize(
    downloadedTempURL: URL,
    installedModelURL: URL,
    options: SpecializationOptions = .default
) async throws -> AIModel {
    let cache = AIModelCache.default
    try cache.deleteEntries(for: installedModelURL)
    _ = try FileManager.default.replaceItemAt(installedModelURL, withItemAt: downloadedTempURL)
    return try await AIModel.specialize(
        contentsOf: installedModelURL,
        options: options,
        cache: cache,
        cachePolicy: .default
    )
}
```

Use `AIModelCache.deleteEntry(referencedBy:)` when cleaning up entries previously loaded via bookmarks after deleting the source file.

## Ahead-of-Time `.aimodelc` Asset Selection

Compile once on macOS with `xcrun coreai-build compile`.

```bash
xcrun coreai-build compile MyModel.aimodel \
  --platform iOS \
  --min-deployment-version 27.0 \
  --output compiled/
```

Host each emitted `MyModel.<arch>.aimodelc` remotely (for example with Background Assets) and request only the matching architecture at runtime.

```swift
import CoreAI
import Foundation

func remoteCompiledAssetURL(baseURL: URL, modelName: String) -> URL {
    let arch = AIModel.deviceArchitectureName
    return baseURL.appending(path: "\(modelName).\(arch).aimodelc")
}
```

Pass the downloaded `.aimodelc` URL to `AIModel(contentsOf:options:)` with the same compute options used during `coreai-build`. AOT compilation only covers Apple Intelligence-class chips (A17 Pro+, M1+, Vision Pro M2+) and is unsupported on tvOS and watchOS. Keep a `.aimodel` fallback for non-AOT targets.

## Image Inference with `CVMutablePixelBuffer`

Inspect `ImageDescriptor` from `function.descriptor` before allocating or passing buffers. A `width` or `height` of `-1` indicates a dynamic dimension.

```swift
import CoreAI
import CoreVideo
import Foundation

func runImageFunction(
    _ function: InferenceFunction,
    inputBuffer: borrowing CVMutablePixelBuffer
) async throws -> CVMutablePixelBuffer {
    guard let inputDesc = function.descriptor.inputDescriptor(of: "image"),
          case .image(let imageDesc) = inputDesc else {
        throw CocoaError(.fileReadCorruptFile)
    }
    if imageDesc.width != -1, inputBuffer.size.width != imageDesc.width {
        throw CocoaError(.fileReadCorruptFile)
    }
    if imageDesc.height != -1, inputBuffer.size.height != imageDesc.height {
        throw CocoaError(.fileReadCorruptFile)
    }

    var inputs = InferenceFunction.Inputs()
    inputs.insert(inputBuffer, for: "image")

    var outputs = try await function.run(inputs: inputs)
    guard let outputValue = outputs.remove("result"),
          let resultBuffer = outputValue.pixelBuffer else {
        throw CocoaError(.fileReadCorruptFile)
    }
    return resultBuffer
}
```

## Stateful Inference and `ComputeStream` Pipelining

Use `ComputeStream` with `encode(inputs:states:outputViews:to:)` to pipeline multiple asynchronous inferences or share a Metal `MTLCommandQueue`. Work encoded on the same `ComputeStream` automatically serializes based on read/write data dependencies.

```swift
import CoreAI
import Metal

func runPipelined(
    function: InferenceFunction,
    commandQueue: any MTLCommandQueue,
    firstInput: NDArray,
    stateArray: NDArray
) async throws -> NDArray? {
    let stream = ComputeStream(commandQueue: commandQueue)
    var state = InferenceFunction.AsyncMutableValue(stateArray)
    var states = InferenceFunction.AsyncMutableViews()
    states.insert(&state, for: "cache")

    let outputs = try function.encode(
        inputs: ["tokens": InferenceFunction.AsyncValue(firstInput)],
        states: states,
        to: stream
    )
    await stream.currentWorkCompleted()
    guard let logits = outputs["logits"] else {
        return nil
    }
    return try await logits.ndArray
}
```

For `function.run(inputs:states:outputViews:)` without a `ComputeStream`, pass mutable `NDArray` states through `InferenceFunction.MutableViews` (`states.insert(&stateArray, for: "cache")`) and configure `SpecializationOptions.expectFrequentReshapes = true` if input shapes vary per step.

## Running a Core AI LLM in `LanguageModelSession`

Follow these steps to run a custom open-source language model through the `FoundationModels` API (`LanguageModelSession`, `@Generable`, `Tool`, streaming, and `Evaluations`).

1. Run the export from [`coreai-models`](https://github.com/apple/coreai-models). Replace `HF_ID` with a supported model identifier to export the model and tokenizer together.
   ```bash
   uv run coreai.model.registry --list-models
   uv run coreai.llm.export HF_ID --platform iOS
   ```
2. Add the exported folder to the app target as a folder reference and link the `CoreAILM` product from the `coreai-models` Swift package. The Swift module is `CoreAILanguageModels` (`import CoreAILanguageModels`). The package requires an iOS 27+ target. A runtime guard alone cannot link it into an iOS 26 target.
3. Load `CoreAILanguageModel(resourcesAt:)` once inside an actor cache and pass it to `LanguageModelSession(model:)`.
4. Inspect `model.capabilities.contains(.reasoning)` to check whether the exported model emits `Transcript.Entry.reasoning(_:)` entries, and profile with the Foundation Models instrument.
