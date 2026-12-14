# Procedural OpenUSD Scene Builder and USDZ Exporter

## Problem/Feature Description

An iOS 27 3D design tool needs a Swift 6.4 utility using `USDKit`, gated for iOS 27 availability, that generates a self-contained OpenUSD asset in memory and exports a compact `.usdz` archive. Use the following scene and export requirements.

- Configure Y-up orientation and 1.0 meter-per-unit stage metrics.
- Define `/World` as the default `Xform` root prim and a child `/World/Crate` `Cube` prim with a custom 32-bit integer attribute (`custom:lodCount`).
- Author a `"sizePreset"` variant set on the cube with `"compact"` and `"large"` size options so switching selections changes the resolved cube size, while keeping the stage's edit target scoped to each variant.
- Apply a vertical translation transform on the cube.
- Export a size-optimized `.usdz` package (to a file URL or as in-memory `Data`) off the main thread.

Write the Swift utility and short authoring notes covering availability, type safety, and actor isolation.

## Output Specification

Save the result in `procedural-usd-utility.md`.

- A complete Swift implementation gated for iOS 27 availability and isolated to a dedicated actor for offline work for Swift 6 concurrency.
- Concise notes explaining stage metrics, integer types, variant edit target scoping and local opinion precedence, transform authoring, and package export options.

Do not create an Xcode project.
