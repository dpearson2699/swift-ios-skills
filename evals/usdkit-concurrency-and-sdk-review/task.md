# iOS 27.2 USDKit Concurrency and API Pitfall Review

## Problem/Feature Description

An iOS 27 team wrote a `USDKit` editing helper that fails under Swift 6 concurrency checks, refuses to compile against the iOS 27.2 SDK, and never receives stage change notifications at runtime. Inspect these five operations.

1. Opens a `USDStage` on `@MainActor`, then passes a `USDPrim` into `Task.detached` to mutate attributes in the background.
2. Attempts `stage.editTarget = USDStage.EditTarget(layer: overlayLayer)` for temporary runtime overrides.
3. Reads and writes `prim["count", as: Int.self]`.
4. Calls `stage.addObserver(for: USDStage.ObjectsDidChange.self) { _ in ... }` without storing the returned token.
5. Calls `USDStageComponent.coordinateSpace(on: entity, at: "/World/Item")` inside an iPhone AR view.

Audit all five bugs, explain why each fails on iOS 27.2 and Swift 6, and show the corrected pattern for each.

## Output Specification

Write the review to `usdkit-helper-review.md`.

- A diagnosis and fix for each of the five issues.
- Short corrected Swift snippets illustrating actor isolation, session overlays, fixed-width types, and retained observation tokens.
