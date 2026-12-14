# On-Device ML Architecture Selection

## Problem/Feature Description

Plan three on-device machine learning features for an app that supports iOS 18 and later.

1. Keep an existing Create ML tabular price regressor working across iOS 18 through iOS 27.
2. Ship a newly trained PyTorch neural image upscaler exclusively for iOS 27 devices.
3. Run a custom open-source 1.5B language model on iOS 27 using Swift structured output (`@Generable`) and tool calling (`Tool`), then verify whether it beats Apple's built-in on-device language model on real user prompts.

Write an architecture decision note assigning each component to the appropriate Apple framework and tooling, and explain how the team should measure task quality versus conversion accuracy.

## Output Specification

Save the result in `ml-framework-architecture.md`.

- A clear framework assignment for each of the three features with rationale.
- The integration path for running the custom 1.5B LLM through `LanguageModelSession`.
- Guidance distinguishing task-quality measurement from numerical conversion debugging.
