# Segmentation Model Loading and Inference Design

## Problem/Feature Description

An iOS 27 photo editor team exported a custom PyTorch image segmentation model as `Segmentation.aimodel`. The team needs to address three issues before shipping the editor and porting it to tvOS 27.

- Opening the editor triggers a multi-second pause when the model specializes on first use, and the UI currently flashes a preparing indicator even on warm launches.
- Keeping both the downloaded `.aimodel` file and the specialized cache on disk nearly doubles the app's storage footprint.
- Deleting the source `.aimodel` after first load breaks model loading after an OS update or system cache eviction.

Design the Swift loading, caching, recovery, and per-frame pixel-buffer inference architecture for this model. Include build toolchain and Simulator requirements for CI, and explain how cache retention changes on tvOS.

## Output Specification

Save the result in `coreai-segmentation-pipeline.md`.

- A concise architecture overview covering cold-start detection, disk-space reclamation, and eviction recovery.
- Swift snippets for cache-first loading, bookmark persistence and fallback recovery, and reusable pixel-buffer inference.
- Build toolchain, platform, and Simulator notes the team needs before shipping.

Do not create an Xcode project. Keep the response focused on implementation guidance and snippets.
