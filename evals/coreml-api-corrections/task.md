# Core ML Prediction Service API Review

## Problem

A Swift team supports iOS 26 and 27. The app loads a compiled model on the main thread with `MLModel(contentsOf:)`. Several queues call synchronous prediction on that shared model. The app recompiles a downloaded `.mlpackage` on every launch.

Review the service. Can the team keep `try await model.prediction(from: input)` for a live stream and `model.predictions(from: batchProvider)` for batches without explicit options? Show corrected Swift snippets, concurrency and memory limits, and API availability. Keep the review focused on app integration.

## Output

Create a Markdown file named `coreml-api-corrections.md`.
