# AirPlay, Remote Speaker Controls, and Route-Picker Framework Boundaries

## Problem/Feature Description

An iOS 27 and Mac Catalyst video app uses `AVPlayerViewController` and only needs standard AirPlay output for video playback, plus Lock Screen play/pause controls for playback running on the company's cloud-connected smart speaker. A developer asked whether they should build a `MediaDeviceExtension` and adopt `AVSystemRouting` for these requirements, and whether those frameworks will run on Mac Catalyst. Address Catalyst support for the remote speaker controls too.

Write a clear architectural decision note answering their questions and routing each requirement to the right Apple framework.

## Output Specification

Save the result in `routing-boundary-decision.md`.

- A direct answer on whether `MediaDevice` or `AVSystemRouting` is needed.
- Framework assignments for standard AirPlay playback and external-speaker Lock Screen controls.
- Platform availability notes for Mac Catalyst and non-iOS Apple platforms.
