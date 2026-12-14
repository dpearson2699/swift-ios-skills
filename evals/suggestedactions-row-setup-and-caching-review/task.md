# SuggestedActionsView SwiftUI Message Row Audit

## Problem/Feature Description

A SwiftUI messaging app targeting iOS 27 added `SuggestedActionsView` below each message bubble. Diagnose three regressions from QA.

- No suggested actions ever appear on test devices.
- Scrolling through threads causes noticeable pop-in and repeated analysis even for messages already viewed.
- Every message without suggestions shows an awkward 44-point empty gap beneath the bubble.

Inspection of the row view shows that the team added no entitlements, constructs `SuggestedActionsMessage(id: UUID(), ...)` directly inside `body`, passes all 500 messages in the thread to `previousMessages`, and wraps `SuggestedActionsView` inside `.frame(minHeight: 44)` to prevent layout jumps.

Audit every bug and write the corrected SwiftUI row and pre-warming pattern.

## Output Specification

Write the review to `suggested-actions-row-review.md`.

- A diagnosis and fix for each issue.
- Corrected SwiftUI row code and off-main-actor pre-warming code.
