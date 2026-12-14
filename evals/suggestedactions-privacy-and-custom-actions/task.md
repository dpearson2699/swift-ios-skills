# Suggested Actions Security and Capability Review

## Problem/Feature Description

Address three concerns from the security and product leads before adding `SuggestedActions` to an end-to-end encrypted iOS 27 messaging app.

1. Does `SuggestedActions` upload any message text or conversation history to Apple servers?
2. What exact participant and conversation context fields should we pass so outgoing and incoming messages are modeled accurately without leaking other chats or drafts?
3. Can we inject our own custom "Split Bill" quick action chip inside `SuggestedActionsView`?

Write a clear, source-grounded security and product brief answering all three questions, including platform availability notes.

## Output Specification

Save the result in `suggested-actions-security-brief.md`.

- Direct answers to all three questions with short Swift modeling snippets where helpful.
- Alternative guidance for implementing the custom "Split Bill" action.
- Platform availability limits across Apple OS targets.
