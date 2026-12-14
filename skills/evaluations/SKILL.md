---
name: evaluations
description: "Build and run behavioral tests for AI features with Apple's Evaluations test framework on iOS 27+ in Xcode 27+. Use when scoring prompt, tool-call, or model quality across datasets using Evaluation, ModelJudgeEvaluator, ToolCallEvaluator, and @Test(.evaluates(...)), or comparing language model backends in Xcode."
---

# Evaluations

Measure and compare the behavioral quality of intelligence-powered features using Apple's `Evaluations` framework (iOS 27+, iPadOS 27+, Mac Catalyst 27+, macOS 27+, visionOS 27+, watchOS 27+, Xcode 27+).

- `Evaluations` is Apple's **test-target Swift framework** for evaluating nondeterministic AI features (`SystemLanguageModel`, `PrivateCloudComputeLanguageModel`, `CoreAILanguageModel`, or any `LanguageModel`). It is **not** an agent-skill benchmarking tool (such as `skill-creator` or Tessl).
- Keep deterministic business logic, parser, state, and UI tests in `swift-testing` or XCTest. Use `Evaluations` for probabilistic model outputs, prompt iterations, tool trajectories, and model comparisons across datasets.
- For model runtime APIs, use `apple-on-device-ai` (Foundation Models) or `coreai` (custom `.aimodel` inference).

## Contents

- [Target and Platform Requirements](#target-and-platform-requirements)
- [Core Evaluation Loop](#core-evaluation-loop)
- [Designing Behavioral Datasets](#designing-behavioral-datasets)
- [Criteria and Evaluators](#criteria-and-evaluators)
- [Metrics and Aggregation](#metrics-and-aggregation)
- [Running Experiments in Swift Testing](#running-experiments-in-swift-testing)
- [Boundary with Deterministic Tests](#boundary-with-deterministic-tests)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Target and Platform Requirements

- Import `Evaluations` only in test targets and do not link it into shipping app binaries. `Evaluations.framework` ships as a test-only developer framework under `Developer/Library/Frameworks/` alongside `Testing` and `XCTest`, outside `/System/Library/Frameworks/`.
- For non-test local macOS command-line tools (such as dataset generators) that import `Evaluations` to generate datasets on disk, set `ENABLE_TESTING_SEARCH_PATHS = YES` and add `$(DEVELOPER_DIR)/..` to `LD_RUNPATH_SEARCH_PATHS`.
- Target iOS 27.0+, iPadOS 27.0+, Mac Catalyst 27.0+, macOS 27.0+, visionOS 27.0+, watchOS 27.0+, and Xcode 27.0+. `Evaluations` is **unavailable on tvOS**.
- For an app deploying to iOS 26, run behavioral suites in a separate test target on OS 27+. Keep the iOS 26 unit and UI tests independent of `Evaluations`.
- Before using Private Cloud Compute (PCC) for a subject, judge, argument matcher or dataset generator, provision the test host or tool that makes the request with the approved [`com.apple.developer.private-cloud-compute` entitlement](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.private-cloud-compute). Check [connectivity, model availability and quota](https://sosumi.ai/documentation/foundationmodels/adding-server-side-intelligence-with-private-cloud-compute). Defer an unavailable run or label a different model as a separate experiment.
- On watchOS, pass a `LanguageModel` (such as `PrivateCloudComputeLanguageModel()`) as `argumentMatchModel` when using `.naturalLanguage` argument matching, because `ToolCallEvaluator(allPass:percentagePass:)` without an explicit `argumentMatchModel` is unavailable on watchOS.

## Core Evaluation Loop

Conform a `Sendable` struct to `Evaluation` to bundle `dataset`, `subject(from:)`, `evaluators`, and `aggregateMetrics(using:)` into one experiment.

```swift
import Evaluations
import FoundationModels

struct SummaryEvaluation: Evaluation {
    let withinWordLimit = Metric("WithinWordLimit")
    let quality = ScoreDimension(
        "Quality",
        description: "Does the summary capture the key facts accurately?",
        scale: .numeric([
            4: "Captures all key facts accurately with no unsupported claims.",
            3: "Captures the main facts with minor omissions or wording issues.",
            2: "Misses a critical fact or introduces a minor inaccuracy.",
            1: "Inaccurate, fabricated, or off-topic."
        ])
    )

    let dataset = ArrayLoader(samples: [
        ModelSample(
            prompt: "Flight 402 departs at 14:30 from Gate B7. Boarding begins at 13:50.",
            expected: "Flight 402 leaves Gate B7 at 14:30. Boarding starts at 13:50."
        ),
        ModelSample(
            prompt: "Maintenance window runs Sunday 02:00-04:00 UTC. Billing stays online.",
            expected: "Maintenance is Sunday 02:00-04:00 UTC. Billing remains available."
        )
    ])

    func subject(from sample: ModelSample<String>) async throws -> ModelSubject<String> {
        let session = LanguageModelSession(instructions: "Summarize in 20 words or fewer.")
        let response = try await session.respond(to: sample.prompt)
        return ModelSubject(
            value: response.content,
            transcript: session.transcript.structuredTranscript
        )
    }

    var evaluators: Evaluators {
        Evaluator { _, subject in
            let words = subject.value.split(whereSeparator: \.isWhitespace).count
            return words <= 20
                ? withinWordLimit.passing(rationale: "\(words) words")
                : withinWordLimit.failing(rationale: "\(words) words exceeded limit of 20")
        }
        ModelJudgeEvaluator(
            judge: SystemLanguageModel.default,
            dimensions: [quality]
        )
    }

    func aggregateMetrics(using aggregator: inout MetricsAggregator) {
        aggregator.group("Constraints") { group in
            group.computeMean(of: withinWordLimit)
        }
        aggregator.group("Judge") { group in
            group.computeMedian(of: quality.metric)
        }
    }
}
```

Call the same production helper from `subject(from:)` that the app calls so evaluation scores reflect real shipping behavior. Return `session.transcript.structuredTranscript` in `ModelSubject` whenever you inspect transcripts or run `ToolCallEvaluator`.

## Designing Behavioral Datasets

- Organize datasets by intent into separate `@Suite` groups or files for **Golden** (core functionality), **Edge cases** (boundaries and ambiguity), **Adversarial** (refusals and prompt-injection stress), and **Known failures** (permanent regressions captured from real bugs).
- Reserve a holdout slice of samples that you do not inspect during prompt iteration, and run it at milestones to catch prompt overfitting.
- Use `ArrayLoader` for small inline sets, `JSONLoader<Sample>(url:)` for versioned JSON files, or `StreamLoader` for large or multimodal (image) datasets.
- Start with 10-20 high-quality hand-written samples (20-30% genuinely hard or refusal cases) and scale deliberately. Expand per category with `SampleGenerator` or `array.makeSamples(_:targetCount:sessionProvider:validator:)` only after evaluators stabilize, keep 20-30% human-written anchor samples, and spot-check 5-10% of generated outputs.

Load [references/evaluators-and-datasets.md](references/evaluators-and-datasets.md) for `JSONLoader`, `StreamLoader`, per-category `SampleGenerator` expansion, `invalidSamples` inspection, and synthetic-data failure modes.

## Criteria and Evaluators

Start with the simplest deterministic mechanism that captures each quality dimension.

1. Use a pure `Evaluator` for exact matches, schema checks, ranges, word counts, precision and recall. Use `metric.ignore()` for non-applicable rows. Pure checks give repeatable scores for a recorded output and avoid another model call. The model under test can still produce different outputs. Include a concise `rationale` with each pass or failure.
2. Use `ToolCallEvaluator` to validate tool calls recorded in `subject.transcript` against `TrajectoryExpectation` (`ordered`, `unordered`, `disallowed`, `ToolExpectation.anyOrder`, `allowsAdditionalToolCalls`) and `ArgumentMatcher` (`.exact`, `.keyOnly`, `.oneOf`, `.range`, `.pattern`, `.contains`, `.hasPrefix`, `.hasSuffix`, `.naturalLanguage`). It emits `allPass` for strict thresholds and `percentagePass` for iteration progress. Stub `Tool.call(arguments:)` so tool evaluations test model selection without mutating live external systems.
3. Use `ModelJudgeEvaluator` only when code cannot express the criterion (clarity, tone, groundedness).
   - Prefer `.passFail(...)` for binary judgments and an even-numbered `.numeric` scale (1-4) for subjective dimensions to avoid neutral midpoint clustering.
   - Define each score in terms of observable output.
   - Split independent concerns into separate `ScoreDimension` values (keep to 3-4 dimensions per judge call to avoid attention decay).
   - Prefer a stronger model as `judge` (for example `PrivateCloudComputeLanguageModel()` judging `SystemLanguageModel.default`), supply reference ground truth via `ModelJudgePrompt.reference` for verifiable tasks, and calibrate against 20-50 human-scored samples using Cohen's Kappa.
   - Use `ModelJudgeEvaluator.pairwise(...)` to compare candidate outputs directly against `sample.expected` baselines.

Load [references/evaluators-and-datasets.md](references/evaluators-and-datasets.md) for complete `ModelJudgeEvaluator`, `ModelJudgePrompt`, pairwise, and `ToolCallEvaluator` examples.

## Metrics and Aggregation

- Return metric results with `.passing(rationale:)`, `.failing(rationale:)`, `.scoring(_:rationale:)`, and `.ignore(rationale:)` (excluded from aggregates, ideal for per-class precision/recall or optional `expected`).
- Use `computeMean(of:)` on pass/fail metrics (directly yields pass rate) and `computeMedian(of:)` on scored metrics to resist outlier skew. Group related metrics with `aggregator.group("Name") { ... }` so Xcode renders clean cards.
- Match every `result.aggregateValue(_:)` query to an operation registered in `aggregateMetrics(using:)` (`.mean(of:)`, `.median(of:)`, `.custom(label:)`, etc.), because querying an unregistered statistic silently returns **`-1`**.
- Assert `!result.errors.hasFailures` (`EvaluationRunErrors` tracks `inferenceFailureCount`, `evaluatorFailureCount`, `failingEvaluatorTypes`, `anyInferenceProduced`, and `metricsNotFound`) so broken inference does not masquerade as a score.

## Running Experiments in Swift Testing

Attach `.evaluates(_:info:recordTranscripts:)` to a `@Test` function so Xcode runs the evaluation, records report attachments, and exposes `EvaluationContext.current.result`.

```swift
import Evaluations
import Testing

struct SummaryEvaluationTests {
    static let v1Evaluation = SummaryEvaluation()

    @Test(.evaluates(Self.v1Evaluation, info: ["prompt": "v1", "model": "afm-on-device"], recordTranscripts: true))
    func summaryQuality() async throws {
        let result = EvaluationContext.current.result
        #expect(!result.errors.hasFailures)

        let limitRate = result.aggregateValue(.mean(of: Self.v1Evaluation.withinWordLimit))
        let judgeMedian = result.aggregateValue(.median(of: Self.v1Evaluation.quality.metric))
        #expect(limitRate >= 0.95)
        #expect(judgeMedian >= 3.0)

        let inputs = result.detailed[Self.v1Evaluation.inputColumn]
        let scores = result.detailed[metric: Self.v1Evaluation.withinWordLimit]
        #expect(inputs.count == scores.count)
    }
}
```

- Compare experiments side by side by parameterizing one `Evaluation` struct across prompt version, toolset, or `LanguageModel` backend (e.g., `CoreAILanguageModel` vs `SystemLanguageModel.default` vs `PrivateCloudComputeLanguageModel`), tagging each `@Test(.evaluates(..., info: ["name": ...]))`, and using **Compare** in Xcode's Report navigator Evaluations tab.
- Export runs with `result.saveJSON(to:includeReportMetadata:includeTranscripts:)` or `[result].saveJSONLines(to:)` for longitudinal tracking outside Xcode.
- Call `try await evaluation.run(info:)` outside Swift Testing when running directly from a CLI tool.

## Boundary with Deterministic Tests

| Test need | Framework / Skill | Why |
|---|---|---|
| Deterministic logic, parsing, state machines, API contracts, SwiftUI/UI automation | `swift-testing` / XCTest | Pass/fail per case, fast, isolated, runs on every commit |
| Prompt quality, `@Generable` semantic accuracy, tool-call trajectories, model/backend A/B comparisons, OS model-update regression checks | `evaluations` | Probabilistic outputs scored across datasets with aggregate thresholds and Xcode comparison reports |
| Numerical parity of a converted `.aimodel` with its PyTorch reference | `coreai` (Core AI Debugger) | Checks tensor values after conversion |
| Benchmarking coding-agent skills (`SKILL.md`, `evals.json`, Tessl) | Agent skill tooling | Measures how a skill affects agent answers |

Isolate behavioral evaluations in a dedicated test plan or tagged Swift Testing suite (for example `.tags(.evaluations)`) so slow model inference and probabilistic thresholds do not block fast deterministic unit-test loops.

## Common Mistakes

1. **Linking `Evaluations` into an app target.** `Evaluations.framework` is a developer/test-only framework. Keep it in test targets (or local CLI tools configured with `ENABLE_TESTING_SEARCH_PATHS` and `LD_RUNPATH_SEARCH_PATHS`).
2. **Omitting `transcript` on `ModelSubject` when using `ToolCallEvaluator`.** `ToolCallEvaluator` throws `EvaluationError.missingTranscript` unless `subject(from:)` passes `session.transcript.structuredTranscript`.
3. **Querying an aggregate not registered in `aggregateMetrics(using:)`.** `EvaluationResult.aggregateValue(_:)` returns `-1` if that exact operation was not computed.
4. **Ignoring `result.errors.hasFailures`.** Inference or evaluator errors can produce misleading aggregate numbers. Verify `result.errors` before trusting thresholds.
5. **Using a model judge for computable checks.** Put format, length, schema, range and exact-match checks in pure `Evaluator` closures.
6. **Using vague or odd-numbered judge scales.** Labels like "Good" vs "Very good" or 1-5 scales cause midpoint clustering. Use `.passFail` or 1-4 scales with observable criteria.
7. **Evaluating live side-effecting tools.** Stub `Tool.call(arguments:)` in evaluation runs so tool-trajectory checks do not trigger real external mutations.
8. **Iterating without a holdout set or synthetic validation.** Tuning prompts solely against one small dataset overfits. Reserve a holdout set and validate/spot-check `SampleGenerator` output.
9. **Putting `@available` on the test suite struct.** Swift Testing forbids `@available` on suite types containing `@Test` functions. Place `@available` on individual `@Test` methods or set the test target deployment version to 27.0.
10. **Conflating Apple `Evaluations` with agent-skill evals or deterministic unit tests.** Keep deterministic assertions in `swift-testing` and separate behavioral suites into their own test plan.

## Review Checklist

- [ ] `Evaluations` imported only in a test target (or CLI tool with testing search paths), never a shipping app target
- [ ] Platform availability respected (OS 27+, unavailable on tvOS, and watchOS `ToolCallEvaluator` passes explicit `argumentMatchModel` if needed)
- [ ] Each chosen model is available. PCC runs have an entitled host, network access and remaining quota. The recorded labels identify the actual models used.
- [ ] `subject(from:)` exercises the same production prompt/session path as the app and attaches `structuredTranscript` when checking tools or transcripts
- [ ] Dataset covers golden, edge, adversarial, and known-failure categories with a reserved holdout slice
- [ ] Computable checks use code-based `Evaluator`, while `ModelJudgeEvaluator` handles subjective criteria with observable levels and human calibration
- [ ] `Metric` rationales populated for drill-down debugging and `.ignore()` used for non-applicable rows
- [ ] Every `result.aggregateValue(_:)` query matches an operation registered in `aggregateMetrics(using:)`
- [ ] `result.errors.hasFailures` checked before asserting aggregate thresholds
- [ ] Experiment runs labeled via `info:` metadata for Xcode Compare Evaluations
- [ ] Behavioral evaluation suite separated from fast deterministic unit tests via test plan or tags

## References

- Read [references/evaluators-and-datasets.md](references/evaluators-and-datasets.md) for detailed patterns covering loaders, `SampleGenerator`, `ModelJudgeEvaluator`, `ToolCallEvaluator`, DataFrame drill-down, and JSON persistence
- See Apple docs for [Evaluations](https://sosumi.ai/documentation/evaluations) |
  [Evaluating language model responses](https://sosumi.ai/documentation/evaluations/evaluating-language-model-responses) |
  [Designing effective evaluations](https://sosumi.ai/documentation/evaluations/designing-effective-evaluations) |
  [Designing datasets to test your feature](https://sosumi.ai/documentation/evaluations/designing-evaluation-datasets) |
  [Designing specific, measurable criteria](https://sosumi.ai/documentation/evaluations/designing-evaluation-criteria) |
  [Scoring with model-judge evaluators](https://sosumi.ai/documentation/evaluations/scoring-with-model-as-judge-evaluators) |
  [Designing effective model-judge evaluators](https://sosumi.ai/documentation/evaluations/designing-effective-model-judges) |
  [Evaluating tool-calling behavior](https://sosumi.ai/documentation/evaluations/evaluating-tool-calling-behavior) |
  [Generating synthetic datasets](https://sosumi.ai/documentation/evaluations/generating-synthetic-evaluation-datasets) |
  [Evaluating a Core AI model](https://sosumi.ai/documentation/evaluations/evaluating-a-core-ai-model) |
  [EvaluationTrait](https://sosumi.ai/documentation/evaluations/evaluationtrait)
