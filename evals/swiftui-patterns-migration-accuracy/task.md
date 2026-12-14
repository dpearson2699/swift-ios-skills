# SwiftUI Patterns Migration Accuracy Review

## Problem/Feature Description

A draft SwiftUI iOS 26 and iOS 27 SDK migration note makes these claims.

- Always mark every `@Observable` type `@MainActor`.
- `Color(uiColor:)` is deprecated and replaced by shader libraries.
- SwiftUI `.copyable`, `.cuttable`, and command-based `.pasteDestination` are iOS 16 APIs.
- `matchedTransitionSource` and `navigationTransition(.zoom)` are iOS 26 only.
- `PreviewProvider`, `EditButton`, `.onDelete`, and `.onMove` are deprecated and should always be removed.

Correct the guidance. Give the clipboard modifiers’ availability on iOS, iPadOS, Mac Catalyst, and macOS, and explain the iOS 26 fallback. What should we use for contextual row actions?

## Output Specification

Create a file named `swiftui-patterns-migration-accuracy.md` containing:

- A bullet-by-bullet correction.
- Correct availability and deprecation wording.
- A short “modern default” recommendation where an API is still valid but no longer preferred for new code.
