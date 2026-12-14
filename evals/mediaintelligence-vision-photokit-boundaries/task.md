# Travel Journal Media Pipeline Architecture

## Problem/Feature Description

Choose frameworks for five media features in an iOS 27 travel journal.

1. Let users pick trip photos and videos from Photos without prompting for full library access.
2. Cluster selected photos by person across multiple trips.
3. Extract text from restaurant receipts (OCR) and detect eye and mouth landmarks on portraits.
4. Identify engaging highlight segments in trip videos.
5. Play highlight clips back with Picture-in-Picture and AirPlay.

Write an architecture guide mapping each capability to `MediaIntelligence`, `Vision`, `PhotoKit`, or `AVKit`, and explain how media data moves across those boundaries and what entitlements or usage descriptions are required.

## Output Specification

Save the result in `travel-journal-media-architecture.md`.

- A framework assignment table or section covering all five capabilities.
- Data handoff notes (including file URL staging) and privacy/entitlement notes.
