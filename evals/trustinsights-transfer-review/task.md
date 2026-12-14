# Banking Transfer TrustInsights Security Review

## Problem/Feature Description

A retail banking team built an iOS 27 prototype using `TrustInsights` to evaluate wire transfers before submitting them to their backend. Evaluate the risks in five implementation choices.

1. They added no capability or entitlement to the app target because `TrustInsights` is a system framework.
2. They invoke `requestEvaluation(context:)` immediately when the user taps Confirm Transfer, without checking authorization status or presenting an explanation screen.
3. Whenever `requestEvaluation(context:)` throws an error or returns unavailable, their helper sets `allowWithoutExtraAuth = true` so users are not slowed down.
4. They call `reportConsumption` only when `IsLikelyBeingCoachedInsight` returns `.high`.
5. They send a client-computed `isCoached: Bool` flag in the transfer JSON body to their authorization server.

Audit all five issues and provide a corrected Swift implementation and server-verification architecture.

## Output Specification

Write the review to `trustinsights-transfer-audit.md`.

- A finding-by-finding audit explaining the security and platform impact of each issue.
- Corrected Swift code showing authorization checks, fail-safe fallback, guaranteed consumption reporting, and server payload handoff.
