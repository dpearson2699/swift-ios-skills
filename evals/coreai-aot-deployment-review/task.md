# Core AI Rollout Plan Review

## Problem/Feature Description

An engineering team plans to ship a neural text model on iPhone and Apple TV using Core AI. Review the four deployment decisions for iOS and tvOS 27 and flag what would change for a watchOS 27 port.

1. Run `xcrun coreai-build compile` in CI and embed every generated `.aimodelc` file inside the app bundle so both iPhone and Apple TV skip on-device specialization completely.
2. Keep `SpecializationOptions.default` even though the model runs token by token with input lengths changing on every step.
3. Construct `try await AIModel(contentsOf: url)` inside each request handler to avoid keeping shared state in memory.
4. Continue running Neural Engine inference inside a `BGContinuedProcessingTask` after the user backgrounds the app, without adding new capabilities or entitlements.

Review this rollout plan, explain what breaks or underperforms, and provide the corrected deployment and runtime approach.

## Output Specification

Write the review to `coreai-rollout-review.md`.

- A point-by-point review identifying every issue in the four decisions.
- Corrected delivery, specialization, reuse, and entitlement guidance, with short CLI or Swift snippets where helpful.
