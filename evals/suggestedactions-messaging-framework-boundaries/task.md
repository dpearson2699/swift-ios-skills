# Messaging App Intelligence Integration Boundaries

## Problem/Feature Description

An iOS 27 chat app needs help separating two intelligence features.

1. Show inline quick-action chips directly beneath received chat bubbles so users can add mentioned meetings to Calendar or open shared addresses in Maps with one tap.
2. Let users say "Siri, send a message to Maya in our app" and search past messages directly from Spotlight.

Write a short architecture decision note separating which Apple framework owns each feature and ensuring the two surfaces do not get conflated.

## Output Specification

Save the result in `messaging-intelligence-boundaries.md`.

- Framework and API ownership for each feature.
- Clear boundary notes separating inline `SuggestedActionsView` chips from Siri/Spotlight `AppIntents` capabilities.
