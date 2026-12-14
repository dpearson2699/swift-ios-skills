# Smart-Home Assistant Evaluation Suite Design

## Problem/Feature Description

An iOS 27 smart-home app uses Foundation Models with three tools (`lock_door`, `set_lights`, and `set_thermostat`) and returns a short confirmation message to the user. Help resolve two release blockers.

- Read-only status questions occasionally invoke mutating tools like `lock_door`.
- The team wants to compare `SystemLanguageModel.default` against `PrivateCloudComputeLanguageModel` in Xcode to see whether cloud inference improves confirmation tone without hurting tool-call accuracy or triggering live device changes during tests.

Design a Swift evaluation suite using Apple's `Evaluations` framework and Swift Testing that verifies ordered and grouped tool trajectories, forbids mutating calls on read-only prompts, scores confirmation tone, and supports side-by-side comparison in Xcode.

## Output Specification

Save the result in `smart-home-evaluation-design.md`.

- Test host signing, supported operating systems and what to do if a model or cloud service is unavailable.
- Swift snippets for the evaluation definition, sample trajectory expectations, stubbed tools, evaluators, metric aggregation, and parameterized Swift Testing experiments.
- Notes on verifying run health before trusting aggregate thresholds.

Do not create an Xcode project.
