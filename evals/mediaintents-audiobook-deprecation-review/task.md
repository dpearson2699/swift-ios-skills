# iOS 27.2 Audiobook Intents Audit

## Problem/Feature Description

An audiobook app team targeting iOS 27.2, watchOS 27.2, and tvOS 27.2 has build failures and warnings in its Siri integration. Review the six pieces of the draft.

1. They implemented `@AppIntent(schema: .books.playAudiobook)` for playback without adding any `IntentValueQuery`.
2. Their playback intent conforms to `AudioStartingIntent`.
3. Their `@UnionValue` enum includes all 17 `.audio.*` cases from a template even though the app only plays audiobooks.
4. Their `perform()` method ignores `warmupAudioQueueResult`.
5. A helper test initializes `AudioSearch(criteria: .unspecified, spotlightSearchResults: [])`.
6. The `.audio` schema types are compiled unconditionally into their watchOS and tvOS targets.

Review every issue, explain why it fails or warns on iOS 27.2, and describe the corrected design.

## Output Specification

Write the review to `audiobook-intents-review.md`.

- A point-by-point review of all six issues with concrete fixes.
- Corrected Swift snippets for the audiobook entity, query, and playback intent.
