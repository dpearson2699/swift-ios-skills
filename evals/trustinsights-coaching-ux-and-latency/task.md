# Peer-to-Peer Payment Coaching Policy and Timeout Design

## Problem/Feature Description

A peer-to-peer payments team wants to add `IsLikelyBeingCoachedInsight` checks on iOS 27 before sending money. Engineering is concerned about two proposed checkout behaviors.

- Any `.medium` or `.high` coaching result will immediately and permanently freeze the customer's account.
- The checkout button will block synchronously on `requestEvaluation(context:)`, assuming the call runs offline on-device in under 50 ms and needs no timeout, cancellation handling, or follow-up reporting.

They also want to compile the same code into their Mac Catalyst and visionOS targets and report confirmed scam cases discovered days later. Write a design correction addressing UX policy, network latency, error layers, consumption reporting, offline feedback, and platform availability.

## Output Specification

Save the result in `coaching-ux-and-latency-guide.md`.

- Corrected risk-response and UX recommendations for `.medium` and `.high` signals.
- Async timeout, cancellation, two-layer error handling, and consumption-status guidance.
- Offline fraud feedback and iOS 27.2 SDK platform availability notes.
