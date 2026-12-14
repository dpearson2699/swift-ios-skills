---
name: suggestedactions
description: "Show privacy-preserving, on-device quick actions next to messages in messaging apps on iOS 27+ with SuggestedActions. Use when adding SuggestedActionsView inline chips for Calendar, Reminders, or Maps, configuring the com.apple.developer.suggested-actions entitlement, bounding message context, or pre-warming suggestions."
---

# Suggested Actions

Use `SuggestedActions` in messaging apps on iOS, iPadOS, Mac Catalyst, macOS,
and visionOS 27+ to display system-generated quick actions (such as creating a
Calendar event, adding a Reminder, or opening a Maps location) inline next to a
message. Analysis runs entirely on-device without sending message content to
Apple servers.

## Contents

- [Availability and Entitlement](#availability-and-entitlement)
- [Building Message Context](#building-message-context)
- [Displaying SuggestedActionsView](#displaying-suggestedactionsview)
- [Pre-warming and Cache Identity](#pre-warming-and-cache-identity)
- [Privacy and Context Boundaries](#privacy-and-context-boundaries)
- [Scope Boundaries](#scope-boundaries)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Availability and Entitlement

`SuggestedActions` is available on iOS 27.0+, iPadOS 27.0+, Mac Catalyst 27.0+,
macOS 27.0+, and visionOS 27.0+. It is unavailable on tvOS and watchOS.

Add the `com.apple.developer.suggested-actions` Boolean entitlement (`true`) to
your app target before using `SuggestedActionsView`.

In UIKit chat lists, host the SwiftUI view with `UIHostingConfiguration`.
On iOS 26, render the same row without the suggestions. Keep the normal
message actions accessible in either case.

## Building Message Context

Construct a `SuggestedActionsMessage` from each message using a stable `Hashable`
`id`, its `Date`, optional `AttributedString` `subject`, `AttributedString`
`body`, `sender`, and `recipients` (`[SuggestedActionsMessage.Participant]`).

Set `Participant(name:handle:isUser:)` accurately so the system distinguishes
messages sent by the current person (`isUser: true`) from incoming messages.
Cap preceding conversation context with
`SuggestedActionsMessage.previousMessagesLimit` instead of passing an entire
thread history.

```swift
import Foundation
import SuggestedActions

struct ChatParticipant {
    let name: String
    let handle: String
    let isCurrentUser: Bool
}

struct ChatMessage: Identifiable {
    let id: UUID
    let sentAt: Date
    let subject: String?
    let text: String
    let sender: ChatParticipant
    let recipients: [ChatParticipant]

    @available(iOS 27.0, macOS 27.0, visionOS 27.0, *)
    var suggestedActionsMessage: SuggestedActionsMessage {
        SuggestedActionsMessage(
            id: id,
            date: sentAt,
            subject: subject.map(AttributedString.init),
            body: AttributedString(text),
            sender: SuggestedActionsMessage.Participant(
                name: sender.name,
                handle: sender.handle,
                isUser: sender.isCurrentUser
            ),
            recipients: recipients.map {
                SuggestedActionsMessage.Participant(
                    name: $0.name,
                    handle: $0.handle,
                    isUser: $0.isCurrentUser
                )
            }
        )
    }
}
```

## Displaying SuggestedActionsView

Place `SuggestedActionsView` directly below every message row in a conversation.
When no suggested actions apply, the view renders at size zero without creating
spacing gaps, and it animates inline when actions become available.

Customize appearance with standard SwiftUI modifiers—`SuggestedActionsView`
reads `.tint(_:)`, `.foregroundStyle(_:)`, `.font(_:)`, and
`.buttonBorderShape(_:)` from itself or ancestor views.

```swift
import SuggestedActions
import SwiftUI

@available(iOS 27.0, macOS 27.0, visionOS 27.0, *)
struct MessageBubbleRow: View {
    let message: ChatMessage
    let previousMessages: [ChatMessage]

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(message.text)
                .padding(10)
                .background(.thinMaterial, in: .rect(cornerRadius: 12))

            SuggestedActionsView(
                message: message.suggestedActionsMessage,
                previousMessages: previousMessages
                    .suffix(SuggestedActionsMessage.previousMessagesLimit)
                    .map(\.suggestedActionsMessage)
            )
            .buttonBorderShape(.capsule)
            .tint(.blue)
            .font(.callout)
        }
    }
}
```

Do not wrap `SuggestedActionsView` in fixed-height placeholders or extra padding
containers that stay non-empty when the view has zero size, because that creates
blank gaps beneath messages without suggestions.

## Pre-warming and Cache Identity

To avoid a visible loading delay when a message enters the viewport, pre-generate
and cache suggestions off the main actor using the `nonisolated` static method
`SuggestedActionsView.generate(message:previousMessages:)`.

```swift
import SuggestedActions

@available(iOS 27.0, macOS 27.0, visionOS 27.0, *)
func prefetchSuggestedActions(
    for message: ChatMessage,
    previousMessages: [ChatMessage]
) async {
    let context = previousMessages
        .suffix(SuggestedActionsMessage.previousMessagesLimit)
        .map(\.suggestedActionsMessage)

    await SuggestedActionsView.generate(
        message: message.suggestedActionsMessage,
        previousMessages: context
    )
}
```

The framework matches cached results using the `id` passed to
`SuggestedActionsMessage`. Use the message's persistent identifier—never a
newly generated `UUID()` per render—so `SuggestedActionsView` reuses cached
suggestions instead of recomputing them.

## Privacy and Context Boundaries

- Suggested Actions evaluates `SuggestedActionsMessage` content on-device and
  does not transmit message text to Apple servers.
- Pass only messages from the active conversation up to
  `SuggestedActionsMessage.previousMessagesLimit`. Do not mix messages from
  other threads, hidden drafts, or system metadata into `body` or
  `previousMessages`.
- Rely on `SuggestedActions` only for built-in system actions (Calendar,
  Reminders, Maps), because the SDK does not expose custom app-defined action
  registration on `SuggestedActionsView`.

## Scope Boundaries

| Task | Use instead |
|---|---|
| Expose messaging actions, Spotlight search, or onscreen message entities to Siri and Shortcuts (`.messages` schema domain, `.appEntityIdentifier`) | `app-intents` |
| Run custom on-device LLM extraction or custom app-defined message actions | `apple-on-device-ai` |
| Request parent/guardian approval for child communication limits via iMessage | `permissionkit` |
| Manage conversation list scrolling, layout, or cell reuse performance | `swiftui-layout-components` / `swiftui-performance` |

## Common Mistakes

| Mistake | Fix |
|---|---|
| Omitting the `com.apple.developer.suggested-actions` entitlement | Add `com.apple.developer.suggested-actions` (`true`) to the app target entitlements. |
| Passing `UUID()` on every SwiftUI body pass as `SuggestedActionsMessage.id` | Pass the message's stable persistent `id` so `generate(message:previousMessages:)` cache hits work and animations stay stable. |
| Passing the entire conversation history in `previousMessages` | Slice with `.suffix(SuggestedActionsMessage.previousMessagesLimit)` so only bounded recent context from the same thread is supplied. |
| Adding fixed-height spacers or always-visible padding around `SuggestedActionsView` | Rely on its zero-size default when no actions apply so rows without suggestions have no extra gaps. |
| Trying to register custom app buttons inside `SuggestedActionsView` | Keep custom actions in your own SwiftUI controls or expose app capabilities to Siri/Shortcuts via `app-intents`. |
| Setting `isUser: false` for all participants | Set `isUser` accurately on both `sender` and `recipients` so directionality is clear during on-device analysis. |

## Review Checklist

- [ ] Target declares the `com.apple.developer.suggested-actions` Boolean entitlement and guards 27.0+ availability (excluding tvOS/watchOS)
- [ ] `SuggestedActionsMessage` uses a stable persistent `id` matching between `generate(message:previousMessages:)` and `SuggestedActionsView`
- [ ] `previousMessages` is bounded with `SuggestedActionsMessage.previousMessagesLimit` and contains only messages from the same conversation
- [ ] `Participant.isUser` accurately identifies the current user vs other participants
- [ ] `SuggestedActionsView` is placed per message without fixed-height wrappers that leave gaps when size is zero
- [ ] Appearance uses inherited or directly applied `.tint(_:)`, `.foregroundStyle(_:)`, `.font(_:)`, and `.buttonBorderShape(_:)`
- [ ] No fabricated custom-action APIs on `SuggestedActionsView`, with Siri/Shortcuts messaging integration separated into `app-intents`

## References

- [Suggested Actions](https://sosumi.ai/documentation/suggestedactions)
- [SuggestedActionsView](https://sosumi.ai/documentation/suggestedactions/suggestedactionsview)
- [Suggested Actions Entitlement (`com.apple.developer.suggested-actions`)](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.suggested-actions)
