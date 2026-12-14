# MLX Swift and llama.cpp

Choose a runtime from the model format, supported devices and measured cost
of a complete turn. A local runtime may still need a network connection to
download weights. Keep that step separate from processing private prompts.

## Contents

- [Package setup](#package-setup)
- [Loading and streaming](#loading-and-streaming)
- [Foundation Models bridge on iOS 27](#foundation-models-bridge-on-ios-27)
- [Coordinator actor](#coordinator-actor)
- [Memory and backgrounding](#memory-and-backgrounding)
- [llama.cpp and GGUF](#llamacpp-and-gguf)
- [Fallback decisions](#fallback-decisions)
- [References](#references)

## Package setup

The examples target [`mlx-swift-lm` 3.32.3](https://github.com/ml-explore/mlx-swift-lm/blob/3.32.3/Package.swift)
with Swift 6.2 tools or later. In 3.x the app supplies the downloader and
tokenizer. Add these arguments to `Package(...)` for the Hugging Face path,
using the name of your existing target.

```swift
dependencies: [
    .package(url: "https://github.com/ml-explore/mlx-swift-lm", exact: "3.32.3"),
    .package(url: "https://github.com/huggingface/swift-huggingface", from: "0.9.0"),
    .package(url: "https://github.com/huggingface/swift-transformers", from: "1.3.0"),
],
targets: [
    .target(
        name: "Example",
        dependencies: [
            .product(name: "MLXLLM", package: "mlx-swift-lm"),
            .product(name: "MLXLMCommon", package: "mlx-swift-lm"),
            .product(name: "MLXHuggingFace", package: "mlx-swift-lm"),
            .product(name: "HuggingFace", package: "swift-huggingface"),
            .product(name: "Tokenizers", package: "swift-transformers"),
        ]
    ),
]
```

Keep the resolved versions in the app’s lockfile. For direct `MLX.Memory`
calls, also add `mlx-swift` with `.upToNextMinor(from: "0.32.3")` and link
its `MLX` product. For bundled weights, use the local-directory loader and
supply a `TokenizerLoader`. See the [integration guide](https://github.com/ml-explore/mlx-swift-lm/blob/3.32.3/Libraries/MLXLMCommon/Documentation.docc/using.md).

## Loading and streaming

Use the following loader once per model. The generated code uses Foundation
types such as `URL`. Keep the `MLXLLM` product linked to register the text
model factory. For custom download progress, pass a `progressHandler` closure.

```swift
import Foundation
import HuggingFace
import MLXHuggingFace
import MLXLLM
import MLXLMCommon
import Tokenizers

@concurrent
func loadModel() async throws -> ModelContainer {
    try await #huggingFaceLoadModelContainer(
        configuration: LLMRegistry.gemma3_1B_qat_4bit
    )
}
```

For a conversation, use `ChatSession(container)` and call `respond(to:)` or
iterate `streamResponse(to:)` with `for try await`. The container conforms to
`Sendable`. The session holds conversation history and a key-value cache.
Keep each session in a single task. For a shared owner, queue turns or reject
overlap across `await`. Call `await session.clear()` to reset history while
keeping system instructions.

For a single prompt with explicit sampling options, use the container directly.
This function emits text chunks and leaves rendering to its caller.

```swift
import MLXLMCommon

@concurrent
func streamText(
    from container: ModelContainer,
    prompt: String,
    emit: @Sendable (String) -> Void
) async throws {
    let input = try await container.prepare(input: UserInput(prompt: prompt))
    let stream = try await container.generate(
        input: input,
        parameters: GenerateParameters(temperature: 0)
    )
    for await event in stream {
        try Task.checkCancellation()
        if case .chunk(let text) = event {
            emit(text)
        }
    }
    try Task.checkCancellation()
}
```

## Foundation Models bridge on iOS 27

Add `.product(name: "MLXFoundationModels", package: "mlx-swift-lm")`
for `LanguageModelSession` integration. The adapter requires the iOS 27 SDK
and the default `FoundationModelsIntegration` trait. With an older SDK or the
trait disabled the module is empty. For an iOS 26 deployment built with the
new SDK, gate calls at runtime and keep the direct `ChatSession` path.

```swift
import Foundation
import FoundationModels
import HuggingFace
import MLXFoundationModels
import MLXHuggingFace
import MLXLLM
import MLXLMCommon
import Tokenizers

@available(iOS 27.0, macOS 27.0, visionOS 27.0, *)
@concurrent
func answerIfReady(_ prompt: String) async throws -> String? {
    let model = #huggingFaceLanguageModel(
        configuration: LLMRegistry.gemma3_1B_qat_4bit,
        capabilities: [.guidedGeneration]
    )
    guard await model.availability == .available else { return nil }
    let session = LanguageModelSession(model: model)
    return try await session.respond(to: prompt).content
}
```

For `.unavailable(.modelNotDownloaded)`, check disk space and offer to
download with `try await model.preload()`. Show progress for `.downloading`.
Handle load and generation errors even after a successful availability check.
The adapter defaults to `.guidedGeneration`. Declare `.toolCalling`,
`.reasoning` or `.vision` only for models that support them.

## Coordinator actor

[Swift actors can accept another call at a suspension point](https://sosumi.ai/videos/play/wwdc2021/10133/).
Use one coordinator per resource that requires exclusive access, such as a
shared `llama.cpp` context. If the memory budget allows only one generation
across backends, share that coordinator across the backends.

```swift
actor ModelCoordinator {
    enum AdmissionError: Error { case busy }
    private var occupied = false

    func withExclusiveAccess<T: Sendable>(
        _ work: @Sendable () async throws -> T
    ) async throws -> T {
        try Task.checkCancellation()
        guard !occupied else { throw AdmissionError.busy }
        occupied = true
        defer { occupied = false }
        return try await work()
    }
}
```

Keep loading, inference, stream consumption and cleanup inside
`withExclusiveAccess`. Return the completed result. Returning a live stream
or starting a task that outlives the closure releases the guard too early.
[Cancellation is cooperative](https://sosumi.ai/documentation/swift/task/cancel()).
On cancellation or failure, stop the backend and await outstanding work
before the closure exits. Already cancelled callers get `CancellationError`.
Other overlapping calls get `AdmissionError.busy`.

For MLX `ChatSession`, await `session.synchronize()` before teardown.
The one-shot `streamText` example above can stop reading while generation
continues. If the caller needs exclusive access through shutdown, use
[`generateTask`](https://github.com/ml-explore/mlx-swift-lm/blob/3.32.3/Libraries/MLXLMCommon/Evaluate.swift#L1890-L1918)
to retain the producer task, cancel it on early exit and await its `value`
before releasing the guard.

## Memory and backgrounding

Profile the smallest model that meets the quality target on the least capable
supported device. Include quantized weights, the KV cache at the target
context length, peak activations and the rest of the app. Measure a cold
load and repeated generations. A fixed percentage of physical RAM cannot
predict when iOS will terminate the process.

Use `os_proc_available_memory()` as a point-in-time estimate on supported
devices. The [Increased Memory Limit entitlement](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.kernel.increased-memory-limit)
only helps on some devices. Provide a smaller model or a non-generative
fallback where additional memory is unavailable. Set `Memory.cacheLimit`
from measured headroom and inspect `Memory.snapshot()` during long sessions.

Profile cold load, time to first token, sustained tokens per second and peak
memory on physical devices in a release build without a debugger. Use
Simulator for UI and control flow. A cache limit bounds unused MLX buffers,
leaving active tensors and model weights outside that limit.

For foreground inference, stop accepting prompts and submitting GPU work
at deactivation. Verify that pending work has been scheduled before the
app enters the background. Follow [Apple’s Metal guidance](https://sosumi.ai/documentation/metal/preparing-your-metal-app-to-run-in-the-background)
and test rapid transitions on a device. Cancel and await the task that owns
generation. For `ChatSession`, use `await session.synchronize()`
to wait for exclusive cache access before teardown. Release direct sessions
and containers, then call `Memory.clearCache()` to free unused buffers.
Coordinate reload with the same owner so old cleanup cannot unload new work.

## llama.cpp and GGUF

Choose `llama.cpp` when the app shares GGUF weights across platforms.
Pin the engine and any Swift binding, verify the architecture and tokenizer
against that revision, and keep model files in app-managed storage.

| GGUF quantization | What to evaluate |
|---|---|
| `Q2_K` | Quality loss under tight storage constraints |
| `Q4_K_M` | A starting point for mobile quality and memory tests |
| `Q5_K_M` | Whether extra memory yields a useful quality gain |
| `Q8_0` | Higher memory cost on devices with enough headroom |

## Fallback decisions

1. Check `SystemLanguageModel.default.availability` when the system model fits the task.
2. If unavailable, check local weights, supported input, schema and tools, measured latency and process headroom before selecting MLX Swift or `llama.cpp`.
3. Offer a smaller model or a non-generative feature if no local option fits. Keep local-only inputs on device. Respect refusals and keep unrelated conversations separate.

## References

- [Hugging Face macros](https://github.com/ml-explore/mlx-swift-lm/blob/3.32.3/Libraries/MLXHuggingFace/Macros.swift)
- [ModelContainer](https://github.com/ml-explore/mlx-swift-lm/blob/3.32.3/Libraries/MLXLMCommon/ModelContainer.swift) and [ChatSession](https://github.com/ml-explore/mlx-swift-lm/blob/3.32.3/Libraries/MLXLMCommon/ChatSession.swift)
- [MLXFoundationModels](https://github.com/ml-explore/mlx-swift-lm/blob/3.32.3/Libraries/MLXFoundationModels/README.md)
- [MLX memory management](https://github.com/ml-explore/mlx-swift/blob/0.32.3/Source/MLX/Memory.swift)
