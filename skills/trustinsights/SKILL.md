---
name: trustinsights
description: "Assess high-risk transactions for potential social engineering and coercive coaching on iOS and iPadOS 27+ with TrustInsights. Use when configuring com.apple.developer.trustinsights.base, requesting InsightEvaluator authorization, evaluating IsLikelyBeingCoachedInsight, verifying signedPayload, and reporting consumption."
---

# Trust Insights

Use `TrustInsights` on iOS and iPadOS 27+ to evaluate whether a person may be
undergoing active social engineering or coaching during a sensitive transaction,
while preserving user privacy. Treat insights as one input to step-up
verification or friction decisions, never as a standalone proof of fraud or a
replacement for baseline security controls.

## Contents

- [Availability and Entitlement](#availability-and-entitlement)
- [Authorization Flow](#authorization-flow)
- [Requesting and Consuming an Evaluation](#requesting-and-consuming-an-evaluation)
- [Server Verification and Offline Feedback](#server-verification-and-offline-feedback)
- [Unavailable and Error Handling](#unavailable-and-error-handling)
- [Scope Boundaries](#scope-boundaries)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Availability and Entitlement

`TrustInsights` requires iOS 27.0+ or iPadOS 27.0+. In the shipping iOS 27.2
SDK, `TrustInsights` types are marked unavailable on Mac Catalyst and visionOS,
so guard platform builds accordingly.

On iOS 26, skip the insight request and apply the app’s normal fraud checks.
A missing insight provides no evidence of a safe transaction.

1. Add the **Trust Insights** capability to your app target in Xcode, which adds
   the `com.apple.developer.trustinsights.base` string entitlement.
2. Account for network latency and connectivity because
   `requestEvaluation(context:)` performs both on-device and Apple server
   processing, requires internet connectivity, and can take several seconds to
   return.

## Authorization Flow

Check `authorizationStatus(for:)` before requesting an evaluation, using the
same `InsightEvaluator.InsightContext` you intend to evaluate. Only prompt when
the status is `.notDetermined` or `.deniedRequestable`, and present an app
explanation screen describing the protection benefits before invoking
`requestAuthorization(for:)`.

| Status | Meaning and action |
|---|---|
| `.authorized` | Proceed to `requestEvaluation(context:)`. |
| `.notDetermined` | Show app explanation UI, then call `requestAuthorization(for:)`. |
| `.deniedRequestable` | Person declined earlier, but re-prompting is permitted after explanation UI. |
| `.denied` | Person denied permission. Do not re-prompt, and apply baseline transaction checks. |
| `.unavailable` | Insights are unavailable on this device or environment. Apply baseline checks. |

Always include `@unknown default` when switching on `AuthorizationStatus`,
`OperationCategory`, `EvaluationError`, `InsightError`,
`IsLikelyBeingCoachedInsight.Value`, and `InsightEvaluationConsumptionStatus`
because they are `@nonexhaustive`.

```swift
import TrustInsights

@available(iOS 27.0, *)
func ensureTrustInsightsAuthorization<each I: InsightEvaluator.InsightRequestProtocol>(
    evaluator: InsightEvaluator,
    context: InsightEvaluator.InsightContext<repeat each I>,
    presentExplanation: () async throws -> Bool
) async -> Bool {
    do {
        switch try await evaluator.authorizationStatus(for: context) {
        case .authorized:
            return true
        case .notDetermined, .deniedRequestable:
            guard try await presentExplanation() else { return false }
            let updated = try await evaluator.requestAuthorization(for: context)
            return updated == .authorized
        case .denied, .unavailable:
            return false
        @unknown default:
            return false
        }
    } catch {
        return false
    }
}
```

## Requesting and Consuming an Evaluation

Build an `InsightEvaluator.InsightContext` with the matching
`OperationCategory` (`.payment`, `.account`, `.resourceUse`, `.communication`,
or `.other`) and one or more insight requests such as
`IsLikelyBeingCoachedInsight.request(schema: .version1)`. Optionally set
`context.requestID` to correlate with your own transaction logs.

Before releasing any `InsightEvaluation`, you must call
`reportConsumption(_:insightsUsed:)` or `reportConsumption(_:insightIDsUsed:)`.
Apple documents that failing to report consumption before releasing the
evaluation can result in rate limiting or revocation of service access. Guard
with `defer` so every path—including early exits, cancellations, and parsing
failures—reports an accurate `InsightEvaluationConsumptionStatus`.

| `InsightEvaluationConsumptionStatus` | When to report |
|---|---|
| `.usedIncreasedFriction` | Insights contributed to adding step-up checks, delays, or blocking the action. |
| `.usedReducedFriction` | Insights contributed to skipping optional extra friction. |
| `.usedUnchangedFriction` | Insights were evaluated without changing the user flow. |
| `.usedEvaluationOnly` | Insights were collected for model/efficacy evaluation without affecting the decision. |
| `.notUsedNotNeeded` | Transaction was canceled before a decision was needed. |
| `.notUsedError` | Insights could not be used due to technical failure, timeout, or per-insight error. |

```swift
import TrustInsights

enum TransactionFriction {
    case reduced
    case standard
    case steppedUp
}

@available(iOS 27.0, *)
func evaluateTransferRisk(
    transactionID: String,
    evaluator: InsightEvaluator = InsightEvaluator(),
    presentExplanation: () async throws -> Bool
) async -> TransactionFriction {
    var context = InsightEvaluator.InsightContext(
        operationCategory: .payment,
        requestedEvaluations: IsLikelyBeingCoachedInsight.request(schema: .version1)
    )
    context.requestID = transactionID

    guard await ensureTrustInsightsAuthorization(
        evaluator: evaluator,
        context: context,
        presentExplanation: presentExplanation
    ) else {
        return .standard
    }

    do {
        let evaluation = try await evaluator.requestEvaluation(context: context)
        var status: InsightEvaluationConsumptionStatus = .notUsedError
        var usedInsights: [any TrustInsight] = []
        defer {
            evaluation.reportConsumption(status, insightsUsed: usedInsights)
        }

        let coachedInsight = evaluation.insight
        switch coachedInsight.outcome {
        case .success(.unknown):
            status = .usedReducedFriction
            usedInsights = [coachedInsight]
            return .reduced
        case .success(.medium), .success(.high):
            status = .usedIncreasedFriction
            usedInsights = [coachedInsight]
            return .steppedUp
        case .success:
            status = .usedUnchangedFriction
            usedInsights = [coachedInsight]
            return .standard
        case .failure:
            status = .notUsedError
            return .standard
        }
    } catch {
        return .standard
    }
}
```

Coaching is not always malicious. For example, a relative helping an older adult
complete a transfer can trigger coaching signals. Use `.medium` or `.high`
results to introduce proportionate step-up checks (cooling-off prompts,
secondary confirmation, or fraud-team review) instead of accusing the user or
permanently locking the account on a single signal.

## Server Verification and Offline Feedback

- Verify access decisions server-side whenever a backend authorizes the
  transaction by sending `evaluation.signedPayload` to your server to validate
  Apple's signature and read the evaluation result directly instead of trusting
  an unverified client boolean. Use `evaluation.insight` on-device only for
  local UX decisions.
- Continue calling `reportConsumption(_:insightsUsed:)` or
  `reportConsumption(_:insightIDsUsed:)` from the client before releasing
  `InsightEvaluation`, even when your server makes the decision from
  `signedPayload`.
- Persist `evaluation.eventID` with your transaction record (avoid storing
  sensitive user content alongside it) so confirmed fraud or abuse discovered
  later can be reported offline through Apple Business Register.

## Unavailable and Error Handling

Fail safe to your standard transaction controls whenever `TrustInsights` is
unavailable, denied, offline, or throws an error—never treat a failed or
unavailable evaluation as a signal to reduce security friction.

Handle both error layers separately.

1. Catch request-level `InsightEvaluator.EvaluationError` values thrown by
   `requestEvaluation(context:)`, covering `.contextInvalid`, `.serverError`,
   `.rateLimitExceeded`, `.localError`, `.denied`, `.notAvailable`, and
   `.payloadSecurityError`.
2. Handle per-insight `InsightError` values inside `insight.outcome`, covering
   `.rateLimitError`, `.insightVersionUnavailable`,
   `.insightVersionIncompatible`, `.insightEvaluationFailed`, and
   `.insightUnavailable`.

Because evaluations can take several seconds and require internet access, run
them asynchronously with a bounded timeout or loading state, and report
`.notUsedError` if the result arrives too late to affect the transaction or
`.notUsedNotNeeded` if the user cancels first.

## Scope Boundaries

| Task | Use instead |
|---|---|
| Verify device legitimacy or attest backend API requests | `device-integrity` |
| Sign in with Apple, passkeys, OAuth, or Face ID / Touch ID prompts | `authentication` |
| Child communication limits and parent approval via iMessage | `permissionkit` |
| StoreKit in-app purchases or Apple Pay payment sheets | `storekit` / `passkit` |

## Common Mistakes

| Mistake | Fix |
|---|---|
| Releasing `InsightEvaluation` without calling `reportConsumption` on error or cancel paths | Wrap consumption reporting in `defer` so every exit reports status (`.notUsedError` / `.notUsedNotNeeded` when unused). |
| Treating `.unavailable`, `.denied`, or thrown errors as "low risk" and bypassing security checks | Fail safe to standard transaction security controls whenever an evaluation cannot complete. |
| Trusting only an on-device `Bool` for backend-authorized transfers | Send `evaluation.signedPayload` to the server that makes the access decision and validate its signature there. |
| Re-prompting after `.denied` or prompting without explanation UI | Only call `requestAuthorization(for:)` for `.notDetermined` or `.deniedRequestable` after showing an in-app explanation screen. |
| Permanently banning an account from a single `.medium` or `.high` coaching result | Use proportionate step-up checks combined with other risk signals because coaching can be benign. |
| Assuming `TrustInsights` runs offline or instantaneously | Expect internet connectivity and multi-second latency by bounding UI wait times and handling timeouts cleanly. |
| Omitting `com.apple.developer.trustinsights.base` or shipping unguarded Mac Catalyst / visionOS code | Add the Trust Insights capability in Xcode and guard availability for iOS/iPadOS 27.0+ (`macCatalyst` and `visionOS` are unavailable in the iOS 27.2 SDK). |

## Review Checklist

- [ ] Target enables the Trust Insights capability (`com.apple.developer.trustinsights.base`) and guards iOS/iPadOS 27.0+ availability
- [ ] `authorizationStatus(for:)` is checked first, and `requestAuthorization(for:)` is called only for `.notDetermined` or `.deniedRequestable` after an app explanation screen
- [ ] `OperationCategory` matches the actual transaction (`.payment`, `.account`, `.resourceUse`, `.communication`, `.other`)
- [ ] Every `InsightEvaluation` calls `reportConsumption(_:insightsUsed:)` or `reportConsumption(_:insightIDsUsed:)` before release on all paths (including errors and cancellations)
- [ ] Backend-authorized decisions verify `signedPayload` server-side instead of trusting a client-supplied flag
- [ ] Unavailable, denied, offline, rate-limited, and error paths fall back safely to standard security checks without reducing friction
- [ ] `eventID` is recorded with transaction records for optional offline fraud reporting via Apple Business Register
- [ ] All `@nonexhaustive` enum switches include `@unknown default`

## References

- [Trust Insights](https://sosumi.ai/documentation/trustinsights)
- [Trust Insights Entitlement (`com.apple.developer.trustinsights.base`)](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.trustinsights.base)
- [InsightEvaluator](https://sosumi.ai/documentation/trustinsights/insightevaluator)
- [InsightEvaluator.AuthorizationStatus](https://sosumi.ai/documentation/trustinsights/insightevaluator/authorizationstatus)
- [requestAuthorization(for:)](https://sosumi.ai/documentation/trustinsights/insightevaluator/requestauthorization(for:))
- [requestEvaluation(context:)](https://sosumi.ai/documentation/trustinsights/insightevaluator/requestevaluation(context:))
- [InsightEvaluation](https://sosumi.ai/documentation/trustinsights/insightevaluation)
- [IsLikelyBeingCoachedInsight](https://sosumi.ai/documentation/trustinsights/islikelybeingcoachedinsight)
- [InsightEvaluationConsumptionStatus](https://sosumi.ai/documentation/trustinsights/insightevaluationconsumptionstatus)
- [InsightError](https://sosumi.ai/documentation/trustinsights/insighterror)
- [reportConsumption(_:insightsUsed:)](https://sosumi.ai/documentation/trustinsights/insightevaluation/reportconsumption(_:insightsused:))
