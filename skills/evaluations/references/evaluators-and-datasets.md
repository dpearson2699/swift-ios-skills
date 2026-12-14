# Evaluations Datasets, Evaluators, and Results Reference

Detailed Swift patterns for `Evaluations` loaders, synthetic dataset expansion, model-judge rubrics and pairwise comparisons, tool-call trajectories, and result inspection/persistence. All APIs require OS 27.0+ (unavailable on tvOS).

## Contents

- [Dataset Loaders (`ArrayLoader`, `JSONLoader`, `StreamLoader`)](#dataset-loaders-arrayloader-jsonloader-streamloader)
- [Synthetic Dataset Generation with `SampleGenerator`](#synthetic-dataset-generation-with-samplegenerator)
- [Multi-Dimension and Reference-Guided `ModelJudgeEvaluator`](#multi-dimension-and-reference-guided-modeljudgeevaluator)
- [Pairwise Model-Judge Comparison](#pairwise-model-judge-comparison)
- [Tool-Call Trajectories with `ToolCallEvaluator`](#tool-call-trajectories-with-toolcallevaluator)
- [Comparing Backends and Models Side by Side](#comparing-backends-and-models-side-by-side)
- [Inspecting `EvaluationResult` and Persisting JSON](#inspecting-evaluationresult-and-persisting-json)

## Dataset Loaders (`ArrayLoader`, `JSONLoader`, `StreamLoader`)

- `ArrayLoader(samples:)` — inline Swift arrays for small golden or regression suites.
- `JSONLoader<ModelSample<Expected>>(url:)` — streams `Codable` samples from a versioned JSON file in your test bundle.
- `StreamLoader(stream:)` — wraps any `AsyncSequence<Sample, Error> & Sendable`, useful for lazy image loading in multimodal evaluations or database-backed benchmarks.

Organize distinct behavioral categories into separate Swift Testing suites so you can run golden, edge, adversarial, and known-failure sets independently.

```swift
import Evaluations
import Testing

@Suite("Golden") struct GoldenEvaluations {}
@Suite("Edge cases") struct EdgeCaseEvaluations {}
@Suite("Adversarial") struct AdversarialEvaluations {}
@Suite("Known failures") struct KnownFailureEvaluations {}
```

## Synthetic Dataset Generation with `SampleGenerator`

The generator below uses Private Cloud Compute. Run it from a host or tool with the approved `com.apple.developer.private-cloud-compute` entitlement. Verify network access, `availability` and `quotaUsage` before expanding the dataset. Record the generator model with the dataset version.

Expand per category with focused generation prompts instead of one broad prompt, because broad prompts suffer from frequency bias, uneven coverage, and diminishing novelty. Pass a `validator` closure and instantiate `SampleGenerator` directly when you want to inspect rejected `invalidSamples` or switch from `.random(retries:)` to `.slidingWindow`.

```swift
import Evaluations
import FoundationModels

@Generable
enum TicketCategory: String, Codable, Sendable {
    case billing
    case technical
    case account
}

@Generable
struct TicketClassification: Codable, Sendable {
    var category: TicketCategory
    var isUrgent: Bool
}

func expandBillingSamples(
    seeds: [ModelSample<TicketClassification>],
    targetCount: Int
) async throws -> (accepted: [ModelSample<TicketClassification>], rejected: [ModelSample<TicketClassification>]) {
    let prompt = Prompt("""
        Generate realistic customer support messages about billing disputes, duplicate charges,
        and refund status. Vary tone from polite to frustrated, and mix urgent and non-urgent cases.
        """)

    let generator = SampleGenerator(
        prompt,
        samples: seeds,
        targetCount: targetCount,
        sessionProvider: {
            LanguageModelSession(
                model: PrivateCloudComputeLanguageModel(),
                instructions: "Generate realistic labeled support tickets matching the seed schema."
            )
        },
        samplingStrategy: .slidingWindow,
        validator: { sample in
            guard let expected = sample.expected else { return false }
            return expected.category == .billing && !sample.promptDescription.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
        }
    )

    var accepted: [ModelSample<TicketClassification>] = []
    for try await sample in generator.run() {
        accepted.append(sample)
    }
    let rejected = await generator.invalidSamples
    return (accepted, rejected)
}
```

- `targetCount` is the total resulting size including seed samples (5 seeds + `targetCount: 25` yields up to 20 new samples).
- Watch for mode collapse, difficulty collapse (converging toward medium difficulty), answer leakage in prompts, and distributional shift.
- Keep 20-30% hand-written samples as a calibration anchor and manually review 5-10% of synthetic samples.
- For non-test CLI generators on macOS, enable `ENABLE_TESTING_SEARCH_PATHS = YES` and add `$(DEVELOPER_DIR)/..` to `LD_RUNPATH_SEARCH_PATHS`.

## Multi-Dimension and Reference-Guided `ModelJudgeEvaluator`

Score multiple independent concerns in a single judge call using `ScoreDimension` (keep to 3-4 dimensions per call to avoid attention decay). Use `ModelJudgePrompt` to supply step-by-step evaluation instructions, format structured outputs via `evaluationTarget`, and pass ground truth via `reference` to prevent answer contamination.

```swift
import Evaluations
import FoundationModels

@Generable
struct BookTags: Codable, Sendable {
    @Guide(description: "Genre, theme, and setting tags", .count(3...6))
    var tags: [String]
}

func makeTagJudge(using judgeModel: any LanguageModel) -> (
    evaluator: ModelJudgeEvaluator<ModelSample<BookTags>>,
    accuracy: ScoreDimension,
    usefulness: ScoreDimension
) {
    let accuracy = ScoreDimension(
        "Accuracy",
        description: "Do tags describe the book itself rather than the reviewer's reaction?",
        scale: .numeric([
            4: "Every tag describes genre, theme, or setting grounded in the text.",
            3: "Most tags describe the book. One reflects opinion or is tangential.",
            2: "Mixed book descriptors and subjective opinions.",
            1: "Tags are inaccurate, opinion-only, or unrelated."
        ])
    )
    let usefulness = ScoreDimension(
        "Usefulness",
        description: "Are tags specific enough to browse a personal library?",
        scale: .numeric([
            4: "Every tag is specific and reusable for browsing.",
            3: "Most tags are useful. One is overly broad or narrow.",
            2: "About half of the tags are too vague or too narrow.",
            1: "Tags do not help organize or find books."
        ])
    )

    let prompt = ModelJudgePrompt<ModelSample<BookTags>>(
        instructions: """
            You evaluate book tags for a library app.
            Evaluate step by step:
            1. Classify each tag as an objective book descriptor or a reader opinion.
            2. Compare generated tags against any reference tags for coverage.
            3. Check whether each tag is reusable for browsing.
            4. Assign scores on each scale independently.
            """,
        evaluationTarget: { value in
            "\(value.tags.count) tags: " + value.tags.joined(separator: ", ")
        },
        reference: { input, _ in
            guard let expected = input.expected, !expected.tags.isEmpty else { return [:] }
            return ["Expected Tags": expected.tags.joined(separator: ", ")]
        }
    )

    let evaluator = ModelJudgeEvaluator(
        judge: judgeModel,
        dimensions: [accuracy, usefulness],
        prompt: prompt
    )
    return (evaluator, accuracy, usefulness)
}
```

Calibrate judge configurations against 20-50 human-scored samples using Cohen's Kappa (not raw agreement rate) and inspect per-sample rationales in `EvaluationResult.detailed` to sharpen scale boundaries.

## Pairwise Model-Judge Comparison

Use `ModelJudgeEvaluator.pairwise(...)` to compare candidate responses directly against `sample.expected` baselines on a 1-4 scale with no neutral midpoint, where mean > 2.5 indicates net improvement over baseline and mean < 2.5 indicates regression.

```swift
import Evaluations
import FoundationModels

func makePairwiseJudge(judge: any LanguageModel) -> ModelJudgeEvaluator<ModelSample<String>> {
    ModelJudgeEvaluator.pairwise(
        "BaselineComparison",
        scale: .numeric([
            4: "Response is clearly more accurate, concise, and helpful than the baseline.",
            3: "Response is somewhat better than the baseline.",
            2: "Baseline is somewhat better than the response.",
            1: "Baseline is clearly more accurate, concise, and helpful than the response."
        ]),
        judge: judge
    )
}
```

Pairwise evaluation generates its own prompt internally and passes `sample.expected` automatically as the baseline. Only `evaluationTarget` is customizable on `.pairwise(...)`.

## Tool-Call Trajectories with `ToolCallEvaluator`

Express required order (`ordered`), order-independent calls (`unordered`), grouped parallel steps (`ToolExpectation.anyOrder`), forbidden calls (`disallowed`), and strict extra-call rejection (`allowsAdditionalToolCalls: false`).

```swift
import Evaluations
import FoundationModels

func makeBedtimeSample() -> ModelSample<String> {
    ModelSample(
        prompt: "Run my bedtime routine.",
        expectations: TrajectoryExpectation(
            ordered: [
                ToolExpectation("lock_door", arguments: [
                    .exact(argumentName: "door", value: .string("front"))
                ]),
                ToolExpectation.anyOrder([
                    ToolExpectation("set_lights", arguments: [
                        .exact(argumentName: "room", value: .string("bedroom")),
                        .range(argumentName: "brightness", minimum: 5, maximum: 20)
                    ]),
                    ToolExpectation("set_thermostat", arguments: [
                        .oneOf(argumentName: "preset", allowedValues: [.string("cool"), .string("sleep")])
                    ])
                ])
            ],
            allowsAdditionalToolCalls: false
        )
    )
}
```

Use `disallowed:` with no argument matchers to ban a tool completely (for example banning mutating tools on a read-only query), or include matchers to ban only specific argument values. When `allowsAdditionalToolCalls` is `false`, unexpected calls reduce `percentagePass` by increasing its denominator.

Choose among the `ArgumentMatcher` cases `.exact`, `.keyOnly`, `.oneOf`, `.range`, `.pattern`, `.contains`, `.hasPrefix`, `.hasSuffix`, and `.naturalLanguage`.

## Comparing Backends and Models Side by Side

Check each backend’s availability before starting. Run the cloud case only on a provisioned host with connectivity and remaining quota. If a request fails mid-run, record the failure and keep that run out of the comparison. Substituting the on-device model would mix results under a single label.

Parameterize one `Evaluation` type by backend (`SystemLanguageModel.default`, `PrivateCloudComputeLanguageModel()`, or a bundled `CoreAILanguageModel`) and pass a clear `info: ["name": ...]` label on each `@Test(.evaluates(...))` so Xcode's **Compare Evaluations** view aligns identical datasets and metrics side by side.

```swift
import Evaluations
import FoundationModels
import Testing

nonisolated enum BackendChoice: Sendable {
    case onDevice
    case privateCloud

    var label: String {
        switch self {
        case .onDevice: "SystemLanguageModel"
        case .privateCloud: "PrivateCloudCompute"
        }
    }
}

struct BackendComparisonEvaluation: Evaluation {
    let backend: BackendChoice
    let exactMatch = Metric("ExactMatch")

    var name: String { backend.label }
    let dataset = ArrayLoader(samples: [
        ModelSample(prompt: "Reply with YES if 17 is prime, otherwise NO.", expected: "YES")
    ])

    func subject(from sample: ModelSample<String>) async throws -> ModelSubject<String> {
        let session: LanguageModelSession = switch backend {
        case .onDevice:
            LanguageModelSession(model: SystemLanguageModel.default)
        case .privateCloud:
            LanguageModelSession(model: PrivateCloudComputeLanguageModel())
        }
        let response = try await session.respond(to: sample.prompt)
        return ModelSubject(value: response.content.trimmingCharacters(in: .whitespacesAndNewlines))
    }

    var evaluators: Evaluators {
        Evaluator { input, subject in
            guard let expected = input.expected else { return exactMatch.ignore() }
            return subject.value == expected ? exactMatch.passing() : exactMatch.failing()
        }
    }

    func aggregateMetrics(using aggregator: inout MetricsAggregator) {
        aggregator.computeMean(of: exactMatch)
    }
}
```

## Inspecting `EvaluationResult` and Persisting JSON

Use typed column subscripts on `result.detailed` to drill into failing rows, and persist snapshots with `saveJSON` or `saveJSONLines` for historical trend tracking.

```swift
import Evaluations
import Foundation

func summarizeAndExport(
    evaluation: SummaryEvaluation,
    result: EvaluationResult,
    outputDirectory: URL
) throws -> [String] {
    let inputs = result.detailed[evaluation.inputColumn]
    let scores = result.detailed[metric: evaluation.withinWordLimit]

    var failedPrompts: [String] = []
    for row in 0..<scores.count where scores[row]?.value == .failing {
        if let prompt = inputs[row]?.promptDescription {
            failedPrompts.append(prompt)
        }
    }

    _ = try result.saveJSON(
        to: outputDirectory,
        includeReportMetadata: true,
        includeTranscripts: false
    )
    return failedPrompts
}
```

Reload stored runs with `EvaluationResult.loadJSON(from:)` or `try await EvaluationResult.loadJSONLines(from:)`.
