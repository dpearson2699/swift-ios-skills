---
name: apple-on-device-ai
description: "Choose a runtime or build generative features with Apple Foundation Models. Use when working with LanguageModelSession, @Generable, tools, iOS 27 Private Cloud Compute, Core ML conversion and compression, MLX Swift, llama.cpp or LiteRT-LM for .litertlm models. Use coreml for Swift inference, coreai for .aimodel deployment, and evaluations for AI quality tests."
---

# On-Device AI for Apple Platforms

Choose a model by task, minimum OS, data handling and measured quality.
Establish whether the input must stay on the device before selecting a fallback.

## Contents

- [Framework Selection Router](#framework-selection-router)
- [Apple Foundation Models Overview](#apple-foundation-models-overview)
- [Core ML Overview](#core-ml-overview)
- [MLX Swift Overview](#mlx-swift-overview)
- [Multi-Backend Architecture](#multi-backend-architecture)
- [Performance Best Practices](#performance-best-practices)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Framework Selection Router

### Apple Foundation Models

Use `SystemLanguageModel` for summarization, extraction, `@Generable` results
and tool calls on eligible iOS 26+ devices. On iOS 27+, check model capabilities
before adding image attachments or dynamic profiles. Use deterministic tools for
exact calculations. For longer context or reasoning, evaluate Private Cloud
Compute only when server processing is permitted.

### Core AI (iOS 27+)

Use Core AI to deploy custom neural network models (`.aimodel` / `.aimodelc`) on OS 27+ Apple silicon devices when you need direct control over specialization, caching, `NDArray` / `CVMutablePixelBuffer` inference, and `ComputeStream`. Hand off implementation to the `coreai` skill.

### Core ML

Use Core ML for non-neural models (decision trees, tabular pipelines, Create ML models), on-device personalization, Vision `CoreMLRequest`, or custom neural models that must support pre-iOS 27 targets. Convert models from PyTorch, TensorFlow, or scikit-learn with coremltools.

**Best for:**
- Image classification, object detection, segmentation
- Custom NLP classifiers, sentiment analysis models
- Audio/speech models via SoundAnalysis integration
- Any scenario needing Neural Engine optimization
- Models requiring quantization, palettization, or pruning

### MLX Swift

Choose MLX Swift for supported open-weight models on Apple silicon, including
`mlx-community` weights. Measure throughput and peak memory at the intended
context length on each device tier. MLX also supports fine-tuning on Mac.

### llama.cpp

Choose `llama.cpp` for GGUF weights or a shared C/C++ inference engine
across iOS, Android and desktop. Compare supported architectures,
quantization quality and the cost of integrating a Swift binding.

### LiteRT-LM

Choose Google's LiteRT-LM when the app already uses `.litertlm` weights,
such as a Gemma model shared with Android. Use the Swift package directly
and check model compatibility, peak memory and latency on each device.

### Quick Reference

| Scenario | Framework |
|---|---|
| On-device text/image generation on Apple Intelligence devices (iOS 26+, images iOS 27+) | Foundation Models (`SystemLanguageModel`) |
| 32K context or extended reasoning with Apple privacy (iOS 27+, watchOS 27+) | Foundation Models (`PrivateCloudComputeLanguageModel`) |
| Structured output from an LLM | Foundation Models (`@Generable`) |
| Custom neural network `.aimodel` on OS 27+ | Core AI (`coreai` skill) |
| Non-neural / Create ML / pre-iOS 27 custom models | Core ML + coremltools (`coreml` skill) |
| Running specific open-source LLMs | Core AI (`CoreAILanguageModel`, iOS 27+), MLX Swift, or llama.cpp |
| Research and custom inference on Apple silicon | MLX Swift |
| Cross-platform inference with GGUF weights | llama.cpp |
| A compatible `.litertlm` model shared with Android | LiteRT-LM |
| Measuring prompt, tool-call, or model quality (OS 27+) | Evaluations (`evaluations` skill) |
| Show inline actions beside messages in a chat on iOS 27+ | `suggestedactions` |
| OCR and text recognition | Vision framework (or `OCRTool` / `BarcodeReaderTool` in iOS 27+) |
| Sentiment analysis, NER, tokenization | Natural Language framework |
| Training custom classifiers on device | Create ML |

## Apple Foundation Models Overview

Use `SystemLanguageModel` for offline, strictly on-device generation on Apple Intelligence devices (iOS 26+). Gate every entry point before creating a session.

```swift
import Foundation
import FoundationModels

func canUseOnDeviceModel(for locale: Locale) -> Bool {
    let model = SystemLanguageModel.default
    guard case .available = model.availability else { return false }
    return model.supportsLocale(locale)
}
```

Then create a session and keep its shared context budget small:

```swift
let session = LanguageModelSession {
    "You are a helpful cooking assistant."
}
session.prewarm()
let response = try await session.respond(to: "Suggest a quick pasta recipe")
```

### Model Choice and Failure Handling

- Read `contextSize` at runtime. On iOS 27+, also inspect `variant` and
  `capabilities`. Recheck quality after an OS or model change with `evaluations`.
  Budget for instructions, schemas, tools, transcript, reasoning and output.
- Keep untrusted content in the prompt. Allow one in-flight response per
  session. Scope its transcript to a conversation and discard it when the
  account or privacy boundary changes.
- For Private Cloud Compute on iOS 27+, verify the signed target has
  `com.apple.developer.private-cloud-compute` before the first prompt.
  `availability` can succeed without that entitlement and the request can
  crash. Reuse a model instance and check quota, connectivity and locale.
  Never route a local-only request to a server.
- On iOS 27+, distinguish `LanguageModelError` from provider, session and
  parsing failures. Keep `LanguageModelSession.GenerationError` on iOS 26.
  Move custom adapters to a `LanguageModel` provider for iOS 27.

Use [Foundation Models recipes](references/foundation-models.md) for
structured streaming, tool lifetimes, PCC quotas, variants and error recovery.

## Core ML Overview

Apple's framework for deploying trained models. Core ML selects among the
allowed compute units. Profile the target device to determine placement.

### Model Formats

| Format | Extension | When to Use |
|---|---|---|
| `.mlpackage` | Directory with separate weights | Prefer `mlprogram` for new Core ML neural network conversions (iOS 15+). |
| `.mlmodel` | Single model specification | Self-contained regressors, classifiers and earlier neural networks. |
| `.mlmodelc` | Compiled model | Load in the app after Xcode or on-device compilation. |

### Conversion Pipeline (coremltools)

```python
import coremltools as ct

# PyTorch conversion (torch.jit.trace)
model.eval()  # CRITICAL: always call eval() before tracing
traced = torch.jit.trace(model, example_input)
mlmodel = ct.convert(
    traced,
    inputs=[ct.TensorType(shape=(1, 3, 224, 224), name="image")],
    minimum_deployment_target=ct.target.iOS18,
    convert_to='mlprogram',
)
mlmodel.save("Model.mlpackage")
```

### Validate, Fix, and Reconvert

1. Freeze representative source-model fixtures and acceptable output/task
   tolerances before conversion.
2. Convert, then run the same fixtures through the source and Core ML models.
3. If output parity or task metrics miss tolerance, inspect shapes, operators,
   precision, and preprocessing. Fix the conversion and rerun the fixtures.
4. Compress only after the uncompressed model passes. Revalidate accuracy after
   each compression change and undo or tune changes that miss the threshold.
5. Profile the passing model on physical target devices, then repeat until
   correctness, latency, memory, and package-size targets all pass.

### Boundary with `coreml`

This skill owns Python-side conversion, compression, profiling, and framework
selection. Use the sibling `coreml` skill for Swift app integration, prediction
APIs, runtime configuration, Vision request wiring, and detailed model loading.

> See [references/coreml-conversion.md](references/coreml-conversion.md) for the
> full conversion pipeline and [references/coreml-optimization.md](references/coreml-optimization.md)
> for optimization techniques.

## MLX Swift Overview

With `mlx-swift-lm` 3.32.3, add `swift-huggingface` and `swift-transformers`
for the Hugging Face macros. Use the [package setup](references/mlx-swift.md#package-setup)
to link all five products. The first load can download model weights.

```swift
import Foundation
import HuggingFace
import MLXHuggingFace
import MLXLLM
import MLXLMCommon
import Tokenizers

@concurrent
func answer(_ prompt: String) async throws -> String {
    let container = try await #huggingFaceLoadModelContainer(
        configuration: LLMRegistry.gemma3_1B_qat_4bit
    )
    let session = ChatSession(container)
    return try await session.respond(to: prompt)
}
```

For repeated use, share the `Sendable` `ModelContainer` and keep a separate
`ChatSession` in one task per conversation. Measure weights, caches and other
app allocations together. At deactivation, cancel and await foreground work
before unloading the model and clearing unused cache memory.

## Multi-Backend Architecture

When an app needs multiple AI backends (e.g., Foundation Models + MLX fallback):

```swift
func respond(to prompt: String) async throws -> String {
    if SystemLanguageModel.default.isAvailable {
        return try await foundationModelsRespond(prompt)
    } else if canLoadMLXModel() {
        return try await mlxRespond(prompt)
    } else {
        throw AIError.noBackendAvailable
    }
}
```

An actor can accept another call at an `await`. For a stateful session, use
[an in-flight guard](references/foundation-models.md#serialized-model-access)
or an explicit queue. Give unrelated conversations separate sessions.
If sessions share a `llama.cpp` context or only one generation fits in memory,
use one [model coordinator](references/mlx-swift.md#coordinator-actor)
for that resource through streaming and cleanup.

## Performance Best Practices

1. Profile a release build on hardware. Use Xcode 27’s Foundation Models
   instrument with non-sensitive fixtures for prompts, token use and latency.
2. Prewarm a session when generation is likely. Compare first-token latency
   and memory to a cold run.
3. For Core ML, compare fixed or enumerated shapes against dynamic dimensions.
   Verify accuracy and latency after compression. Use `coreml` for Swift inference.

## Common Mistakes

1. **No availability check.** Starting generation without checking
   `SystemLanguageModel.default.availability` leaves unsupported devices with
   failures instead of fallback UI.
2. **No fallback UI.** Users on pre-iOS 26 or devices without Apple Intelligence
   see nothing. Always provide a graceful degradation path.
3. **Exceeding the context window.** The token budget covers input + output.
   Monitor usage via `tokenCount(for:)` and summarize when needed.
4. **Concurrent requests on one session.** `LanguageModelSession` supports one
   request at a time. Check `session.isResponding` or serialize access.
5. **Untrusted content in instructions.** Keep user content in the prompt to
   separate it from app-authored instructions. Validate tool arguments before use.
6. **Skipping conversion parity checks.** Compare the source and Core ML model
   on fixed fixtures, then fix and reconvert before compressing or shipping.
7. **Forgetting `model.eval()` before Core ML tracing.** PyTorch models must be
   in eval mode before `torch.jit.trace`. Training-mode artifacts corrupt output.
8. **Using neuralnetwork format.** Always use `mlprogram` (.mlpackage) for new
   Core ML models. The legacy neuralnetwork format is deprecated.
9. **Sizing a model by device RAM alone.** Measure process headroom and peak working memory on the lowest supported device.
10. **Trusting MLX simulator results.** Validate Metal-dependent behavior on
   physical devices; Simulator is only a UI/control-flow smoke test.
11. **Not clearing MLX caches.** Pair model unload with `Memory.clearCache()`.
12. **Assuming `PrivateCloudComputeLanguageModel.availability == .available` proves entitlement.** Missing `com.apple.developer.private-cloud-compute` triggers a fatal crash on the first prompt. Verify the entitlement and check `quotaUsage` before routing to PCC.
13. **Catching only `LanguageModelSession.GenerationError` on iOS 27+.** `GenerationError` is deprecated in iOS 27.0. Handle `LanguageModelError`, `SystemLanguageModel.Error`, `PrivateCloudComputeLanguageModel.Error`, `LanguageModelSession.Error`, and `GeneratedContent.ParsingError` on iOS 27+ with an `#available` fallback for iOS 26.
14. **Using `GenerationOptions.ToolCallingMode.required` without an exit condition (iOS 27+).** Without switching back to `.allowed` in a `DynamicProfile` or throwing from `call(arguments:)`, the model keeps calling tools.
15. **Targeting `SystemLanguageModel.Adapter` on iOS 27+.** Custom adapters are deprecated in iOS 26.4 and obsoleted in iOS 27.0. Use `CoreAILanguageModel` or the `MLXFoundationModels` product’s `MLXLanguageModel` with the iOS 27 SDK and `LanguageModel` protocol.

## Review Checklist

- [ ] Framework selection matches use case and target OS version
- [ ] Check Foundation Models availability before every API call, plus `quotaUsage` and the `com.apple.developer.private-cloud-compute` entitlement when using PCC on iOS 27+
- [ ] Provide a graceful Foundation Models fallback when the model is unavailable, PCC is offline, or quota is exhausted
- [ ] Handle iOS 27 Foundation Models split error types with an `#available` fallback to `GenerationError` on iOS 26
- [ ] Re-evaluate Foundation Models prompts across OS and model variants (`SystemLanguageModel.variant` on iOS 27+)
- [ ] Foundation Models: session prewarm called before user interaction
- [ ] Foundation Models: `@Generable` properties in logical generation order
- [ ] Account for the Foundation Models token budget by checking `contextSize` and `response.usage`
- [ ] Core ML: model format is mlprogram (.mlpackage) for iOS 15+
- [ ] Core ML: source/Core ML parity passes fixed fixtures and task tolerances
- [ ] Core ML: compressed model revalidated and profiled on physical targets
- [ ] Measure MLX throughput and peak memory on each supported device tier
- [ ] MLX Swift: cache limits set, caches cleared, models unloaded
- [ ] Give each stateful session one owner and prevent overlapping turns across `await`
- [ ] Keep exclusive access to shared model resources until generation and cleanup finish
- [ ] Share only `Sendable` values across tasks and isolate mutable tool state
- [ ] Physical device testing performed (not simulator)

## References

- [Foundation Models API](references/foundation-models.md) -- LanguageModelSession, Local vs PCC, DynamicProfile, multimodal attachments, `@Generable`, tool calling, iOS 26/27 error handling
- [Core ML Conversion](references/coreml-conversion.md) -- Model conversion from PyTorch, TensorFlow, other frameworks
- [Core ML Optimization](references/coreml-optimization.md) -- Quantization, palettization, pruning, performance tuning
- [MLX Swift and llama.cpp](references/mlx-swift.md) covers versioned package setup, streaming, the iOS 27 Foundation Models bridge, memory budgets and GGUF deployment.
- [LiteRT-LM](references/litert-lm.md) covers Swift package setup, streaming, cancellation and unloading for `.litertlm` models.
- Use sibling skills `coreai` for custom neural `.aimodel` on OS 27+, `coreml` for Swift Core ML loading and prediction, and `evaluations` for Apple's `Evaluations` framework on OS 27+
- See Apple docs for [Foundation Models](https://sosumi.ai/documentation/foundationmodels) |
  [Foundation Models updates](https://sosumi.ai/documentation/updates/foundationmodels) |
  [Detecting available Apple Foundation Models](https://sosumi.ai/documentation/foundationmodels/detecting-available-apple-foundation-models) |
  [Adding server-side intelligence with Private Cloud Compute](https://sosumi.ai/documentation/foundationmodels/adding-server-side-intelligence-with-private-cloud-compute) |
  [Composing dynamic sessions with instructions and profiles](https://sosumi.ai/documentation/foundationmodels/composing-dynamic-sessions-with-instructions-and-profiles) |
  [LanguageModelError](https://sosumi.ai/documentation/foundationmodels/languagemodelerror)
