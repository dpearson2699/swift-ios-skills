# Siri Voice Search and Playback for an iOS 27 Podcast App

## Problem/Feature Description

An iOS 27 podcast app wants full Siri and Apple Intelligence voice playback support. Users should be able to ask Siri to play a specific show or episode by name, make a vague request like "Play something in my podcast app", hand off a podcast Universal Link, and optionally queue an episode to play next or at the end of the queue without forcing the app into the foreground.

Design and write the Swift `MediaIntents` and `AppIntents` integration for this podcast catalog and playback engine.

## Output Specification

Save the result in `podcast-siri-playback.md`.

- Swift code for the podcast entities, union item type, catalog search query, and playback intent.
- Short implementation notes explaining how vague requests, URLs, background playback, and queue insertion work.

Do not create an Xcode project.
