# Foundation Models API Reference

Complete reference for Apple's Foundation Models framework. On-device inference supports iOS 26+, macOS 26+, and visionOS 26+. iOS 27+, macOS 27+, visionOS 27+, and watchOS 27+ add Private Cloud Compute, multimodal prompts, `DynamicProfile`, `LanguageModel` extensibility, and layered errors.

## Contents

- [Framework Overview](#framework-overview)
- [Availability Checking and Model Variants](#availability-checking-and-model-variants)
- [Local vs Private Cloud Compute (iOS 27+)](#local-vs-private-cloud-compute-ios-27)
- [Use Cases](#use-cases)
- [Session Management](#session-management)
- [Dynamic Sessions and Multimodal Input (iOS 27+)](#dynamic-sessions-and-multimodal-input-ios-27)
- [Generating Responses](#generating-responses)
- [Structured Output with `@Generable`](#structured-output-with-generable)
- [Tool Calling](#tool-calling)
- [Error Handling](#error-handling)
- [Generation Options](#generation-options)
- [Safety and Guardrails](#safety-and-guardrails)
- [Custom Language Models and Legacy Adapters](#custom-language-models-and-legacy-adapters)
- [Context Management](#context-management)
- [Serialized Model Access](#serialized-model-access)
- [Prompt Design Best Practices](#prompt-design-best-practices)
- [Feedback](#feedback)
- [References](#references)

## Framework Overview

- Use `SystemLanguageModel` (iOS 26+) for offline on-device inference with no PCC daily quota, API key, or server hosting. Check `SystemLanguageModel.default.contextSize` at runtime and gate locales with `supportsLocale(_:)`.
- Use `PrivateCloudComputeLanguageModel` (iOS 27+, watchOS 27+) for Apple-hosted AFM Cloud with 32K context and extended reasoning (`ContextOptions.ReasoningLevel`), governed by Apple PCC privacy guarantees, daily user quotas, and the managed `com.apple.developer.private-cloud-compute` entitlement.
- Plug Core AI (`CoreAILanguageModel`), MLX (`MLXLanguageModel`), or third-party server models into `LanguageModelSession` through the open `LanguageModel` protocol (iOS 27+). Check `model.capabilities` (`.vision`, `.guidedGeneration`, `.reasoning`, `.toolCalling`).

### Apple Foundation Model Versions and Variants

| OS version | Model | Context | Access |
|---|---|---|---|
| iOS 26.0-26.3 | AFM 2 Core (on-device) | 4K | `SystemLanguageModel` |
| iOS 26.4 through 26.x | AFM 2.1 Core (on-device) | 4K | `SystemLanguageModel` |
| iOS 27.0-27.1 | AFM 3 Core (3B) / AFM 3 Core Advanced (20B) | 4K / 8K | `SystemLanguageModel` (`variant`) |
| iOS 27.2+ | AFM 3 Core (3B) / AFM 3 Core Advanced (20B) | 8K (4K on M1) / 8K | `SystemLanguageModel` (`variant`) |
| iOS 27.0+ / watchOS 27.0+ | AFM 3 Cloud (PCC) | 32K | `PrivateCloudComputeLanguageModel` |

Each device carries a single on-device model. A19 Pro/A20 Pro, M3+ with >=12GB unified memory, and M5 Vision Pro run AFM 3 Core Advanced. A17 Pro-A19, 8GB M3/M4, and M1/M2 families run AFM 3 Core.

### SystemLanguageModel Properties

- Read `contextSize` for the maximum context window in tokens (iOS 26+, back-deployed before 26.4, querying runtime size on OS 27+).
- `supportedLanguages`: `Set<Locale.Language>` values the model supports
- `supportsLocale(_ locale: Locale) -> Bool`: Preferred locale check before generating because it accounts for fallbacks
- Inspect `variant` on iOS 27+ for the runtime `SystemLanguageModel.Variant` (`.core3`, `.coreAdvanced3`, with `displayName`).
- Check `capabilities` on iOS 27+ for `LanguageModelCapabilities` (`.vision`, `.guidedGeneration`, `.reasoning`, `.toolCalling`).

## Availability Checking and Model Variants

Always check availability before using any model. On iOS 27+, Apple Intelligence is enabled by default and can no longer be turned off, but keep `.unavailable(.appleIntelligenceNotEnabled)` handling when deploying to iOS 26.

```swift
import Foundation
import FoundationModels

enum DetectedModelTier {
    case afm3CoreAdvanced
    case afm3Core
    case afm3Other(String)
    case legacyCore
    case unavailable
}

func detectLocalModel(for locale: Locale) -> DetectedModelTier {
    let model = SystemLanguageModel.default
    guard case .available = model.availability else {
        return .unavailable
    }
    guard model.supportsLocale(locale) else {
        return .unavailable
    }
    if #available(iOS 27.0, macOS 27.0, visionOS 27.0, *) {
        switch model.variant {
        case .coreAdvanced3:
            return .afm3CoreAdvanced
        case .core3:
            return .afm3Core
        default:
            return .afm3Other(model.variant.displayName)
        }
    }
    return .legacyCore
}
```

## Local vs Private Cloud Compute (iOS 27+)

Start with `SystemLanguageModel` and evaluate quality with Apple's `Evaluations` framework before adopting PCC. Escalate to `PrivateCloudComputeLanguageModel` when evaluation shows a need for 32K context or extended reasoning and product privacy permits Apple PCC server processing.

| Attribute | `SystemLanguageModel` | `PrivateCloudComputeLanguageModel` |
|---|---|---|
| Privacy boundary | Strictly on-device | Apple Private Cloud Compute (server-side, no API keys) |
| Offline support | Yes | No (requires network) |
| Usage limits | No daily PCC quota. Handle session rate limits. | Daily per-user quota (iCloud+ upgradeable) |
| Extended reasoning | Not supported | `ContextOptions(reasoningLevel: .light / .moderate / .deep)` |
| Context size | 4K-8K (check `contextSize`) | 32K (async `try await pccModel.contextSize`) |
| Platforms | iOS/macOS/visionOS 26+ | iOS/macOS/visionOS/watchOS 27+ (watchOS needs paired Apple Intelligence iPhone) |

Check the entitlement and remaining quota before sending a request to `PrivateCloudComputeLanguageModel`.

1. Request the managed `com.apple.developer.private-cloud-compute` entitlement through Apple's PCC program. `pccModel.availability` reports OS readiness and can return `.available` even when the entitlement is missing. Sending the first prompt without the entitlement crashes with a fatal error.
2. Share a single `PrivateCloudComputeLanguageModel()` instance across the app, because creating one triggers OS/server authentication and readiness checks.
3. Check `availability` and treat `quotaUsage` as a final availability check. Present non-modal status UI for approaching or reached limits and invoke `limitIncreaseSuggestion?.show()` from a user action instead of blocking alerts. Test quota states via **Edit Scheme > Run > Options > Simulated Apple Foundation Models Availability**.
4. Await locale and context checks because, unlike `SystemLanguageModel`, `pccModel.contextSize`, `pccModel.supportedLanguages`, and `pccModel.supportsLocale(_:)` are `async throws`.
5. Catch `PrivateCloudComputeLanguageModel.Error.networkFailure` and `.serviceUnavailable` to retry on `SystemLanguageModel.default` when the prompt fits locally.

```swift
import Foundation
import FoundationModels

@available(iOS 27.0, macOS 27.0, visionOS 27.0, watchOS 27.0, *)
struct PCCClient {
    let pccModel: PrivateCloudComputeLanguageModel

    func respond(
        to prompt: String,
        locale: Locale,
        localFallback: () async throws -> String
    ) async throws -> String {
        guard case .available = pccModel.availability,
              !pccModel.quotaUsage.isLimitReached else {
            return try await localFallback()
        }
        do {
            guard try await pccModel.supportsLocale(locale) else {
                return try await localFallback()
            }
            let session = LanguageModelSession(model: pccModel)
            return try await session.respond(
                to: prompt,
                contextOptions: ContextOptions(reasoningLevel: .moderate)
            ).content
        } catch let error as PrivateCloudComputeLanguageModel.Error {
            switch error {
            case .networkFailure, .serviceUnavailable, .quotaLimitReached:
                return try await localFallback()
            @unknown default:
                throw error
            }
        }
    }
}
```

Call this client only for requests approved for server processing. Inject
the shared model and a fallback that checks local availability, locale,
capabilities and context size or offers a non-generative path. Keep cancellations,
refusals and safety failures distinct from transport failures.

Reasoning segments consume the shared context window and appear as `Transcript.Entry.reasoning(_:)` entries instead of user-facing `response.content`. Inspect `response.usage.output.reasoningTokenCount` and `response.usage.totalTokenCount` to monitor budget.

## Use Cases

Foundation Models supports specialized use cases:

```swift
// General purpose (default)
let model = SystemLanguageModel(useCase: .general, guardrails: .default)

// Content tagging (optimized for categorization)
let model = SystemLanguageModel(useCase: .contentTagging, guardrails: .default)
```

## Session Management

### Creating Sessions

```swift
// Basic session (uses SystemLanguageModel.default)
let session = LanguageModelSession()

// Session with system instructions
let session = LanguageModelSession {
    "You are a helpful cooking assistant."
    "Focus on quick, healthy recipes."
}

// Session with tools
let session = LanguageModelSession(
    tools: [weatherTool, recipeTool]
) {
    "You are a helpful assistant with access to tools."
}

// Session with specific model
let model = SystemLanguageModel(useCase: .general, guardrails: .default)
let session = LanguageModelSession(model: model, tools: []) {
    "You are a helpful assistant."
}
```

### Session Rules

1. Sessions are stateful. Multi-turn conversations maintain context automatically.
2. One request at a time per session. Check `session.isResponding` before new
   requests.
3. Prewarm with `session.prewarm()` before user interaction for faster first
   response.
4. Save and restore transcripts for session continuity:
   `LanguageModelSession(model: model, tools: [], transcript: savedTranscript)`.

### Prewarming

```swift
// Prewarm before user interaction
session.prewarm()

// Prewarm with a prompt prefix for faster specific responses
session.prewarm(promptPrefix: Prompt("Summarize the following text:"))
```

## Dynamic Sessions and Multimodal Input (iOS 27+)

### Dynamic Profiles and Instructions

Static `LanguageModelSession` initializers freeze instructions and tools at creation. On iOS 27+, conform to `LanguageModelSession.DynamicProfile` and `DynamicInstructions` to adapt instructions, active tools, model backend, generation options, and stateless `historyTransform(_:)` before every request. A `DynamicProfile` body must resolve to exactly one active `Profile`.

Modifier precedence runs from highest to lowest from call-site `options:` to the innermost `Profile` modifier and then to outer `DynamicProfile` modifiers. Lifecycle hooks (`.onActivate`, `.onDeactivate`, `.onPrompt`, `.onToolCall`, `.onToolOutput`, `.onResponse`) accumulate across nested profiles and can throw to block execution.

```swift
import FoundationModels
import Vision

@available(iOS 27.0, macOS 27.0, visionOS 27.0, *)
extension SessionPropertyValues {
    @SessionPropertyEntry
    var toolCallCount: Int = 0
}

@available(iOS 27.0, macOS 27.0, visionOS 27.0, *)
struct DocumentProfile: LanguageModelSession.DynamicProfile {
    @SessionProperty(\.toolCallCount)
    var toolCallCount

    var body: some LanguageModelSession.DynamicProfile {
        Profile {
            Instructions("Extract text from the attached image before summarizing.")
            OCRTool()
        }
        .toolCallingMode(toolCallCount < 1 ? .required : .allowed)
        .onToolCall {
            toolCallCount += 1
        }
        .historyTransform { history in
            Array(history.suffix(20))
        }
    }
}
```

### Multimodal Image Attachments

On iOS 27+, include `CGImage`, `CIImage`, `CVPixelBuffer`, or image file `URL` values in a prompt using `Attachment` (with optional `orientation:` for unrotated camera buffers and `.label(_:)` when pairing with tools). The framework handles scaling and color conversion automatically. Built-in Vision tools `OCRTool` (unavailable on watchOS/tvOS) and `BarcodeReaderTool` (unavailable on tvOS) are available on physical devices via the Vision-FoundationModels overlay. Custom image tools accept `ImageReference` arguments resolved against the transcript.

```swift
import CoreGraphics
import FoundationModels
import Vision

@available(iOS 27.0, macOS 27.0, visionOS 27.0, *)
func scanReceipt(_ image: CGImage) async throws -> String {
    let session = LanguageModelSession(tools: [OCRTool(), BarcodeReaderTool()])
    let response = try await session.respond {
        "Read the receipt text and list the merchant and total."
        Attachment(image).label("receipt-photo")
    }
    return response.content
}
```

## Generating Responses

### Plain Text

```swift
func summarizeArticle(_ text: String, using session: LanguageModelSession) async throws -> String {
    let summaryResponse = try await session.respond(to: "Summarize this article: \(text)")
    return summaryResponse.content
}

func generateText(for prompt: String, using session: LanguageModelSession) async throws -> String {
    let options = GenerationOptions(
        samplingMode: .random(top: 40),
        temperature: 0.7,
        maximumResponseTokens: 512
    )
    let configuredResponse = try await session.respond(to: prompt, options: options)
    return configuredResponse.content
}
```

### Streaming Text

Replace the displayed text with each `snapshot.content`. A snapshot already includes the preceding text. Use `collect()` for the completed response.

```swift
func streamStory(
    using session: LanguageModelSession,
    onUpdate: (String) -> Void
) async throws -> LanguageModelSession.Response<String> {
    let stream = session.streamResponse(to: "Tell me a story")
    for try await snapshot in stream {
        onUpdate(snapshot.content)
    }
    return try await stream.collect()
}
```

## Structured Output with `@Generable`

The `@Generable` macro creates compile-time JSON schemas for type-safe output.

### Basic Usage

```swift
@Generable
struct Recipe {
    @Guide(description: "The name of the recipe")
    var name: String

    @Guide(description: "A brief description of the dish")
    var summary: String

    @Guide(description: "Cooking steps", .count(3))
    var steps: [String]

    @Guide(description: "Prep time in minutes", .range(1...120))
    var prepTime: Int
}

let response = try await session.respond(
    to: "Suggest a quick pasta recipe",
    generating: Recipe.self
)
let recipe = response.content
print(recipe.name)
print(recipe.steps)
```

### Supported Types for `@Generable` Properties

- `String`
- `Int`, `Double`, `Float`
- `Bool`
- `[Element]` where Element is Generable or a supported scalar
- `Optional<T>` where T is Generable or a supported scalar
- Other `@Generable` structs (nested)
- Enums conforming to `@Generable`

### `@Guide` Constraints

```swift
@Generable
struct ProductReview {
    @Guide(description: "Product name")
    var product: String

    @Guide(description: "Rating", .range(1...5))
    var rating: Int

    @Guide(description: "Sentiment", .anyOf(["positive", "neutral", "negative"]))
    var sentiment: String

    @Guide(description: "Key themes", .count(3))
    var themes: [String]

    @Guide(description: "Summary in one sentence", .pattern(/^[A-Z].*\.$/))
    var summary: String

    @Guide(description: "Always English", .constant("en"))
    var language: String
}
```

Complete constraint list:

| Constraint | Type | Purpose |
|---|---|---|
| `description:` | All | Natural language hint for generation |
| `.anyOf([values])` | String | Restrict to enumerated values |
| `.count(n)` | Array | Fixed array length |
| `.minimumCount(n)` | Array | Minimum array length |
| `.maximumCount(n)` | Array | Maximum array length |
| `.range(min...max)` | Numeric | Closed numeric range |
| `.minimum(n)` | Numeric | Lower bound |
| `.maximum(n)` | Numeric | Upper bound |
| `.constant(value)` | String | Always returns this value |
| `.pattern(regex)` | String | Regex format enforcement |
| `.element(guide)` | Array | Guide applied to each element |

### Property Ordering

Properties are generated in declaration order. Place foundational data before
dependent data:

```swift
@Generable
struct Summary {
    var title: String       // Generated first
    var keyPoints: [String] // Generated with title context
    var conclusion: String  // Generated with full context
}
```

### Streaming Structured Output

```swift
let stream = session.streamResponse(
    to: "Suggest a recipe",
    generating: Recipe.self
)
for try await snapshot in stream {
    // snapshot.content is Recipe.PartiallyGenerated (all properties optional)
    if let name = snapshot.content.name { updateNameLabel(name) }
    if let steps = snapshot.content.steps { updateStepsList(steps) }
}
```

### Enum Support

```swift
@Generable
enum Priority: String {
    case low, medium, high, critical
}

@Generable
struct Task {
    var title: String
    var priority: Priority
}
```

## Tool Calling

### Defining Tools

```swift
struct WeatherTool: Tool {
    let name = "weather"
    let description = "Get current weather for a city."

    @Generable
    struct Arguments {
        @Guide(description: "The city name")
        var city: String
    }

    func call(arguments: Arguments) async throws -> String {
        let weather = try await fetchWeather(arguments.city)
        return weather.description
    }
}
```

### Using Tools

```swift
let session = LanguageModelSession(
    tools: [WeatherTool()]
) {
    "You are a helpful assistant."
}

// The model decides autonomously when to invoke tools
let response = try await session.respond(to: "What's the weather in Tokyo?")
```

### Tool Best Practices

- Register all tools at session creation
- Keep active tool sets small, usually three to five tools
- Include only tools needed for the current task
- Each tool adds to the context token budget (name, description, and parameter
  schema are included in instructions by default)
- `@Generable` output schemas also consume the shared context window
- Run deterministic or essential data fetches before calling the model, then put
  the result directly in the prompt
- Use model-autonomous tools for dynamic lookups where the model can decide
  whether more app data is needed
- Frame tool results as authorized user data to prevent refusals
- On iOS 26, the model calls tools autonomously and you cannot force tool invocation. On iOS 27+, control tool behavior per request or profile with `GenerationOptions.ToolCallingMode` (`.allowed`, `.required`, `.disallowed`). When using `.required`, always define an exit condition—either switch back to `.allowed` inside a `LanguageModelSession.DynamicProfile` after the call or throw from `call(arguments:)`—otherwise the model loops calling tools.

### Tool Protocol Details

- `Tool<Arguments, Output>` conforms to `Sendable`; implement tools so captured
  state is concurrency-safe
- The associated `Arguments` type must conform to `ConvertibleFromGeneratedContent`
- The associated `Output` type must conform to `PromptRepresentable` (e.g.,
  `String`, `[String]`, custom types)
- `includesSchemaInInstructions`: Boolean property on `Tool` (default `true`). Set to `false` to omit the tool's JSON schema from the system prompt, saving context tokens when the model already knows the schema.
- `ToolCallError`: Struct on `LanguageModelSession` representing a tool invocation failure. Properties: `tool` (the tool name), `underlyingError` (the original error).
- `DynamicGenerationSchema`: Build generation schemas at runtime for dynamic use cases where compile-time `@Generable` is insufficient. Construct schemas programmatically and pass to `respond(to:schema:)`.

## Error Handling

iOS 27.0 deprecates `LanguageModelSession.GenerationError` and splits failures by ownership layer.

| iOS 26 (`GenerationError`, deprecated 27.0) | iOS 27+ replacement |
|---|---|
| `.exceededContextWindowSize` | `LanguageModelError.contextSizeExceeded(_:)` (includes `contextSize`, `tokenCount`) |
| `.guardrailViolation` | `LanguageModelError.guardrailViolation(_:)` |
| `.refusal` | `LanguageModelError.refusal(_:)` |
| `.rateLimited` | `LanguageModelError.rateLimited(_:)` (includes `resetDate`) |
| `.unsupportedGuide` | `LanguageModelError.unsupportedGenerationGuide(_:)` |
| `.unsupportedLanguageOrLocale` | `LanguageModelError.unsupportedLanguageOrLocale(_:)` |
| `.assetsUnavailable` | `SystemLanguageModel.Error.assetsUnavailable(_:)` |
| `.concurrentRequests` | `LanguageModelSession.Error.concurrentRequests` |
| `.decodingFailure` | `GeneratedContent.ParsingError` |
| *(iOS 27+ only)* | `LanguageModelError.unsupportedCapability`, `.unsupportedTranscriptContent`, `.timeout` |
| *(iOS 27+ only)* | `LanguageModelSession.Error.transcriptMutationWhileResponding` |
| *(iOS 27+ only)* | `PrivateCloudComputeLanguageModel.Error` (`.networkFailure`, `.quotaLimitReached`, `.serviceUnavailable`) |

Configure `session.transcriptErrorHandlingPolicy` on iOS 27+ (`.revertTranscript` or `.preserveTranscript`) to control whether failed turns roll back the session transcript. When supporting both iOS 26 and iOS 27, gate the iOS 27 error types with `#available`.

```swift
import FoundationModels

enum PromptOutcome {
    case answer(String)
    case refusal(String)
}

func sendPrompt(_ prompt: String, in session: LanguageModelSession) async throws -> PromptOutcome {
    do {
        return .answer(try await session.respond(to: prompt).content)
    } catch {
        if #available(iOS 27, macOS 27, visionOS 27, *) {
            if case LanguageModelError.refusal(let refusal) = error {
                return .refusal(try await refusal.explanation.content)
            }
        } else if case LanguageModelSession.GenerationError.refusal(let refusal, _) = error {
            return .refusal(try await refusal.explanation.content)
        }
        throw error
    }
}
```

Handle the other errors at their owning layer. Shorten over-budget transcripts,
wait for model readiness or rate-limit reset, and surface failed tool calls.
Avoid retrying a refusal against another provider.

## Generation Options

Prefer `samplingMode:` over deprecated `sampling:` (`samplingMode` is back-deployed to iOS 26.0). On iOS 27+, pass `toolCallingMode:` (`.allowed`, `.required`, `.disallowed`) as well.

```swift
let deterministic = GenerationOptions(
    samplingMode: .greedy,
    temperature: nil,
    maximumResponseTokens: 256
)

let topK = GenerationOptions(
    samplingMode: .random(top: 40, seed: 42),
    temperature: 0.7
)

let nucleus = GenerationOptions(
    samplingMode: .random(probabilityThreshold: 0.9, seed: 42)
)
```

## Safety and Guardrails

### Guardrail Types

```swift
// Default guardrails (recommended)
let model = SystemLanguageModel(useCase: .general, guardrails: .default)

// Permissive content transformations (for text rewriting tasks)
let model = SystemLanguageModel(
    useCase: .general,
    guardrails: .permissiveContentTransformations
)
```

### Safety Rules

- Guardrails are always enforced and cannot be disabled
- Instructions take precedence over user prompts
- Never include untrusted user content in instructions
- Provide curated selections over free-form input when possible
- Guardrails can produce false positives; handle gracefully
- Frame tool results as authorized user data

## Custom Language Models and Legacy Adapters

### Custom `LanguageModel` Providers (iOS 27+)

On iOS 27+, pass any type conforming to `LanguageModel` into `LanguageModelSession(model:tools:instructions:)`.

- Export Core AI open-source models with [`coreai-models`](https://github.com/apple/coreai-models) (`uv run coreai.llm.export HF_ID --platform iOS`) and load them via `CoreAILanguageModel(resourcesAt:)`. The package product is `CoreAILM` and its module is `CoreAILanguageModels`. Its current iOS minimum is 27, so keep this dependency out of targets deploying to iOS 26.
- With the iOS 27 SDK, link the `MLXFoundationModels` product from [`mlx-swift-lm` 3.32.3](https://github.com/ml-explore/mlx-swift-lm/blob/3.32.3/Libraries/MLXFoundationModels/README.md) and keep its default `FoundationModelsIntegration` trait enabled. Use `MLXLanguageModel` on iOS 27+ and `ChatSession` for direct MLX inference on iOS 26.
- Build custom or server backends by implementing `LanguageModel` and `LanguageModelExecutor` and streaming events into `LanguageModelExecutorGenerationChannel`.

### Legacy `SystemLanguageModel.Adapter` (iOS 26)

`SystemLanguageModel.Adapter` and `SystemLanguageModel(adapter:guardrails:)` are **deprecated in iOS 26.4 and obsoleted in iOS 27.0**. Retain adapter loading only inside pre-iOS 27 code paths (requires the `com.apple.developer.foundation-model-adapter` entitlement) and migrate iOS 27+ deployments to `LanguageModel` providers.

## Context Management

When conversations grow long:

1. Monitor token usage against `SystemLanguageModel.default.contextSize`
2. Use `SystemLanguageModel.default.tokenCount(for:)` to estimate usage
3. Summarize earlier turns into new session instructions
4. Create fresh sessions with summary context rather than overflowing

```swift
if transcript.estimatedTokenCount > 3000 {
    let summary = try await summarizeSession(session)
    session = LanguageModelSession {
        "Previous conversation summary: \(summary)"
        "Continue helping the user."
    }
}
```

## Serialized Model Access

One session carries one conversation. An actor protects stored state,
but another task can enter while a response is suspended. Reject an
overlapping request or queue it explicitly.

```swift
import FoundationModels

actor FoundationModelCoordinator {
    enum RequestError: Error { case busy }

    private let session: LanguageModelSession
    private var responding = false

    init(session: LanguageModelSession) {
        self.session = session
    }

    func respond(to prompt: String) async throws -> String {
        guard !responding else { throw RequestError.busy }
        responding = true
        defer { responding = false }
        return try await session.respond(to: prompt).content
    }
}
```

Route all access to this session through its owner. Consume the stream inside
the guarded method. Returning a live stream runs `defer` too soon. Keep the
guard until generation and cleanup finish, even after requesting cancellation.

## Prompt Design Best Practices

1. **Be concise.** The context window covers both input and output tokens.
   Check `SystemLanguageModel.default.contextSize` for the current limit.
2. **Use bracketed placeholders** in instructions: `[descriptive example]`.
3. **Use "DO NOT" in all caps** for behavioral prohibitions.
4. **Provide up to 5 few-shot examples** for consistent output.
5. **Use length qualifiers:** "in a few words", "in three sentences".
6. **Estimate token usage** with `SystemLanguageModel.default.tokenCount(for:)`
   to avoid exceeding the context window.

## Feedback

Log feedback for model improvement:

```swift
let data = session.logFeedbackAttachment(
    sentiment: .negative,
    issues: [
        LanguageModelFeedback.Issue(
            category: .didNotFollowInstructions,
            explanation: "Ignored the word count constraint"
        )
    ],
    desiredOutput: nil
)
```

Issue categories: `.didNotFollowInstructions`, `.incorrect`,
`.stereotypeOrBias`, `.suggestiveOrSexual`, `.tooVerbose`,
`.triggeredGuardrailUnexpectedly`, `.unhelpful`, `.vulgarOrOffensive`.

## References

- [Foundation Models](https://sosumi.ai/documentation/foundationmodels)
- [Foundation Models updates](https://sosumi.ai/documentation/updates/foundationmodels)
- [Detecting available Apple Foundation Models](https://sosumi.ai/documentation/foundationmodels/detecting-available-apple-foundation-models)
- [Adding server-side intelligence with Private Cloud Compute](https://sosumi.ai/documentation/foundationmodels/adding-server-side-intelligence-with-private-cloud-compute)
- [Composing dynamic sessions with instructions and profiles](https://sosumi.ai/documentation/foundationmodels/composing-dynamic-sessions-with-instructions-and-profiles)
- [Analyzing images with multimodal prompting](https://sosumi.ai/documentation/foundationmodels/analyzing-images-with-multimodal-prompting)
- [Running a Core AI model in a Foundation Models session](https://sosumi.ai/documentation/foundationmodels/running-a-core-ai-model-in-a-foundation-models-session)
- [Updating prompts for new model versions](https://sosumi.ai/documentation/foundationmodels/updating-prompts-for-new-model-versions)
- [LanguageModelError](https://sosumi.ai/documentation/foundationmodels/languagemodelerror) |
  [SystemLanguageModel.Error](https://sosumi.ai/documentation/foundationmodels/systemlanguagemodel/error) |
  [LanguageModelSession.Error](https://sosumi.ai/documentation/foundationmodels/languagemodelsession/error) |
  [PrivateCloudComputeLanguageModel](https://sosumi.ai/documentation/foundationmodels/privatecloudcomputelanguagemodel) |
  [GenerationOptions.ToolCallingMode](https://sosumi.ai/documentation/foundationmodels/generationoptions/toolcallingmode-swift.struct)
