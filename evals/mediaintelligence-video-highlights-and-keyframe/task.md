# Local Video Highlights and Thumbnail Timestamp Helper

## Problem/Feature Description

An iOS 27 video editor lets users scrub quickly across a carousel of 20 local MP4 clips. The editor needs two results for each active clip.

- The best representative thumbnail timestamp (`CMTime`) so it can render a preview image.
- Engaging highlight time ranges along with per-segment engagement levels.

In early testing, queueing analysis for every clip the user scrolls past creates a long backlog of stale work. Write a Swift `MediaIntelligence` helper and coordination strategy that decodes each video efficiently, handles per-request failures independently, and cancels obsolete work cleanly when the user switches clips.

## Output Specification

Save the result in `video-analysis-helper.md`.

- Swift code using `MediaIntelligence` to run both analyses and return a structured summary.
- Queueing, cancellation, and thumbnail-rendering guidance.

Do not create an Xcode project.
