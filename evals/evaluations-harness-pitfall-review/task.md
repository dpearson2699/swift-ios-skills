# Evaluations Prototype Code Review

## Problem/Feature Description

A teammate built an early `Evaluations` prototype for an iOS 27 summarization and tool-calling feature, and several runs either fail to link, throw runtime errors, or return `-1` for scores. Review the five choices in the prototype.

1. Imports `Evaluations` in the shipping iOS app target to run checks at app launch.
2. Uses a `ModelJudgeEvaluator` with a 1-to-5 scale labeled "Poor" through "Excellent" to check whether each summary stays under 200 words.
3. Returns `ModelSubject(value: response.content)` without a transcript while running `ToolCallEvaluator`.
4. Calls `result.aggregateValue(.median(of: accuracy))` in a test when `aggregateMetrics(using:)` only calls `aggregator.computeMean(of: accuracy)`.
5. Expands 5 seed samples into 500 samples using a single broad prompt ("generate diverse examples for everything") with no validator or holdout slice.

Review these five issues, explain why each fails or produces unreliable metrics, and describe the concrete fix for each.

## Output Specification

Write the review to `evaluations-prototype-review.md`.

- A diagnosis and fix for each of the five problems.
- Short corrected Swift snippets where they clarify the API contract.
