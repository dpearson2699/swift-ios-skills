# FaceGroupAnalyzer Production Bug Review

## Problem/Feature Description

An iOS 27 photo organizer uses `FaceGroupAnalyzer` to group user photos by person and draw face overlays, and QA needs help resolving four bugs.

1. Re-importing an existing album creates duplicate entries for the same photos. The importer currently builds `MediaIntelligenceImageAsset.ID(UUID().uuidString)` on every run.
2. The People grid stays empty immediately after `insertOrUpdateAssets(_:)` finishes because the UI reads `face.entityID` straight from the insertion stream.
3. Face bounding boxes draw upside down near the wrong edge of the photo because the overlay converts bounds using Vision-style math (`y = (1 - bounds.maxY) * imageHeight`).
4. The "Reset Face Data" button deletes the `workingDirectory` with `FileManager.default.removeItem(at: dir)` while the `FaceGroupAnalyzer` instance stays alive.

In addition, product wants to recognize known people in a live camera preview snapshot without saving that snapshot into the persistent gallery. Audit all four bugs and show the corrected `FaceGroupAnalyzer` lifecycle.

## Output Specification

Write the review to `face-grouping-review.md`.

- A diagnosis and fix for each of the four bugs.
- Corrected Swift snippets for clustering, top-left coordinate conversion, deletion/purging, and ephemeral matching.
