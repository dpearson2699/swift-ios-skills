# Furniture Configurator USDKit and RealityKit Architecture

## Problem/Feature Description

Design the catalog and the placement screen for an iOS 27 furniture configurator.

1. An offline catalog builder that composes chair variants from external USD part files, inspects metadata on large assemblies without loading heavy mesh geometry up front, and exports `.usdz` archives.
2. An iPhone AR placement screen where customers place either unchanged bundled `.usdz` products or a live edited `USDStage` onto a detected living-room floor with tap-to-move gestures.

Write an architecture guide separating what belongs in `USDKit` versus `RealityKit`, and explain how the live stage bridges into `RealityKit` cleanly.

## Output Specification

Save the result in `configurator-usd-realitykit-design.md`.

- Framework ownership for offline composition, static `.usdz` rendering, live stage bridging, and AR interaction.
- Guidance on choosing automatic versus manual `USDStageComponent` rendering and handling render errors and hit testing.
