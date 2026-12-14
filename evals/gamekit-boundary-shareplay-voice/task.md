# GameKit Boundary and Voice Architecture

## Problem/Feature Description

A team wants one iOS game architecture note covering:

- Game Center authentication, the access point and dashboard, and player
  restrictions before multiplayer or personalized communication,
- leaderboards, achievements, real-time and turn-based multiplayer (matchmaking,
  match data safety and delivery modes, turns, and invites), challenges, saved
  games, and server identity verification,
- SpriteKit gameplay rendering,
- SceneKit 3D board scenes,
- TabletopKit board rules,
- SharePlay party chat,
- and migrating off legacy `GKVoiceChat` to SharePlay on iOS.

They need to know what belongs in GameKit, what should be handed to sibling
framework guidance, and how to migrate voice chat to SharePlay on iOS.

## Output Specification

Create a file named `gamekit-boundary-voice.md` containing:

- A framework-boundary map for GameKit versus SpriteKit, SceneKit,
  TabletopKit, and GroupActivities/SharePlay.
- A concise GameKit implementation checklist for authentication, player
  restrictions before multiplayer or personalized communication, access point
  and dashboard, leaderboards, achievements, matchmaking, match data, turns,
  invites, saved games, challenges, and server identity verification.
- Guidance for new social audio and concrete iOS migration steps from
  unsupported `GKVoiceChat` to SharePlay.
- A short networking-data safety note for real-time `GKMatch` payloads covering
  untrusted input and reliable versus unreliable delivery modes.

Do not create an Xcode project. Keep the answer as architecture guidance and
focused snippets only.
