# Audio App System Integrations Architecture

## Problem/Feature Description

An iOS 27 music streaming app needs a plan for three upcoming integrations.

1. Siri voice search and playback initiation, plus contextual follow-ups such as "Add this song to my library" while audio is playing.
2. Lock Screen and Control Center playback controls with live album artwork, timing, and scrubbing.
3. A configurable Home Screen widget where users pick their favorite playlist from a configuration sheet.

Write an architecture guide mapping each capability to the right Apple framework and showing how the currently playing song bridges Siri follow-ups and Lock Screen playback.

## Output Specification

Save the result in `audio-system-integrations.md`.

- Clear framework ownership for each of the three integrations.
- A concise explanation (and short snippet if helpful) of how currently playing media links back to Siri entity resolution.
