---
name: usdkit
description: "Author, inspect, compose, transform, and package OpenUSD scenes in Swift with USDKit on iOS 27+. Use when editing USDStage, USDLayer, USDPrim, attributes, references, payloads, or variant sets, exporting flattened USD or USDZ archives, or bridging a live USDStage into RealityKit via USDStageComponent or USDPlayer."
---

# USDKit (iOS 27+)

Author, inspect, compose, and export Universal Scene Description (OpenUSD) scenes directly in Swift with `USDKit` (iOS 27.0+, iPadOS 27.0+, Mac Catalyst 27.0+, macOS 27.0+, tvOS 27.0+, visionOS 27.0+).

Load [references/composition-and-rendering.md](references/composition-and-rendering.md) for variant-set authoring, sublayers, references/payloads, transform stacks, and `USDStageComponent`/`USDPlayer` RealityKit rendering recipes.

For iOS 26, ship prepared USDZ assets and load them with RealityKit. Gate live stage authoring and the USDKit bridge with `#available(iOS 27, *)`.

## Contents

- [Scope and Boundary with RealityKit](#scope-and-boundary-with-realitykit)
- [Core Model and Concurrency Rules](#core-model-and-concurrency-rules)
- [Creating, Opening, and Traversing a USDStage](#creating-opening-and-traversing-a-usdstage)
- [Authoring Prims, Attributes, and Transforms](#authoring-prims-attributes-and-transforms)
- [Composition and Packaging](#composition-and-packaging)
- [Bridging Live Stages to RealityKit](#bridging-live-stages-to-realitykit)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Scope and Boundary with RealityKit

Use `USDKit` to describe and compose a scene. Use RealityKit to render it or place it in AR.

- **Use `usdkit`** for procedural USD generation, inspecting or modifying prim hierarchies and attributes, managing layers/references/payloads/variant sets, and exporting flattened `.usd`/`.usda`/`.usdc` files or `.usdz` packages.
- **Use `realitykit`** for `RealityView`, `AnchorEntity`, ARKit world tracking, raycasting, entity gestures, physics, and simply loading static pre-authored USDZ models (`ModelEntity(named:)` / `Entity(named:)`).
- **Bridge only when rendering a live `USDStage`** by importing both `USDKit` and `RealityKit`, which loads the cross-import overlay exposing `USDStageComponent` and `USDPlayer`.

Apple documents no `USDKit`-specific entitlement or Info.plist usage description. Follow iOS file-access and security-scoped URL rules for external documents. Declare camera access separately when using ARKit.

## Core Model and Concurrency Rules

- **`USDLayer`** represents a single USD document (file-backed or anonymous in-memory).
- **`USDStage`** represents a live composed scene graph assembled from a root layer, optional session layer, and referenced layers.
- **`USDPrim`** represents a node in a `USDStage` holding attributes, relationships, metadata, composition arcs, and child prims.

Under Swift 6.4 concurrency, `USDStage`, `USDLayer`, `USDPrim`, `USDPrim.Attribute`, `USDPrim.Relationship`, `USDTransformOperation`, `USDStage.EditTarget`, and prim composition collections (`ReferenceCollection`, `PayloadCollection`, `VariantSetCollection`) are explicitly **non-`Sendable`**.

- Keep a `USDStage` and every handle derived from it isolated to a single actor (a dedicated `actor` for offline authoring/export, or `@MainActor` when bound to `USDStageComponent`).
- Pass only `Sendable` values across actor boundaries (`URL`, `Data`, `USDLayer.Path`, `USDToken`, `USDStage.TimeCode`, `USDValue.Vec3f`, `USDValue.Matrix4d`, `USDArray<T>`, `USDStageComponent.RenderResult`, `USDRenderError`).
- Check `isValid` on `USDPrim`, `Attribute`, and `Relationship` handles that outlive structural edits or stage reloads, because they are views owned by their `USDStage`.

## Creating, Opening, and Traversing a USDStage

Create an in-memory stage, open an existing file, or parse `.usda` text directly. When inspecting metadata on large scenes without pulling heavy referenced geometry, pass `loadingPayloads: .none`.

```swift
import Foundation
import USDKit

actor USDInspector {
    func listMeshPaths(in fileURL: URL) throws -> [USDLayer.Path] {
        let stage = try USDStage.open(fileURL, loadingPayloads: .none)
        return stage.descendants
            .filter { $0.isSchema("Mesh") }
            .map(\.path)
    }
}
```

Use `stage.descendants` (active, loaded, defined, non-abstract prims) by default, `stage.allDescendants` to include inactive or abstract prims, or `stage.descendants(where:)` with `USDPrim.Predicate` (`.isActive`, `.isLoaded`, `.isDefined`, `.isModel`, `.isAbstract`).

Validate dynamic or user-supplied paths with `USDLayer.Path(validating:)` and identifiers with `USDToken.isValidIdentifier(_:namespaced:)` before authoring.

## Authoring Prims, Attributes, and Transforms

Always set stage metrics (`upAxis`, `metersPerUnit`, and `defaultPrim`) when creating new assets so downstream tools and RealityKit compose them at the intended scale and orientation.

Use explicit fixed-width integer types (`Int32`, `Int64`, `UInt32`, `UInt64`), `Float`, `Double`, `USDValue.Vec3f`, and `USDValue.Vec3d`. Swift `Int` and `UInt` attribute subscripts and `USDArray<Int>` / `USDArray<UInt>` initializers are deprecated in `USDKit`.

```swift
import Foundation
import USDKit

func buildBoxStage(exportURL: URL) throws {
    let stage = USDStage(displayName: "GeneratedBox")
    stage.upAxis = "Y"
    stage.metersPerUnit = 1.0

    let root = stage.definePrim(at: "/World", type: "Xform")
    stage.defaultPrim = root

    let cube = stage.definePrim(at: "/World/Crate", type: "Cube")
    cube["size", as: Double.self] = 0.5

    let countAttr = cube.makeAttribute(named: "custom:lodCount", as: .int32, custom: true)
    countAttr.setValue(Int32(3))

    cube.addTransformOperation(type: .translate)
    cube.transformOperations.last?.attribute.setValue(USDValue.Vec3d(0.0, 0.25, 0.0))

    try stage.exportPackage(to: exportURL, options: [.preferSmallMeshFiles])
}
```

- Call `definePrim(at:type:)` to create a concrete `def` prim, or `overridePrim(at:)` to author an `over` opinion over referenced content without defining missing prims.
- Write transform values through the appended `USDTransformOperation.attribute` after calling `addTransformOperation(type:)`, which returns `Void` and appends an `xformOp:*` attribute.
- Author time-varying values by passing a `USDStage.TimeCode` to `attribute.setValue(_:at:)` (e.g., `USDStage.TimeCode(24.0)`).

## Composition and Packaging

- Order sublayers in `layer.subLayerPaths` from strongest to weakest opinion, and mute or unmute layers on a stage with `muteLayer(_:)` and `unmuteLayer(_:)`.
- Manage reference and payload arcs on a prim via `prim.references` and `prim.payloads` (`add(_:position:)`, `remove(_:)`, `clear()`, `set(_:)`). Prefer payloads for heavy geometry that tools should be able to defer via `loadingPayloads: .none`.
- Register options with `prim.variantSets.add(_:)` and `variantSet.add(_:)`. Select each option with `setSelection(_:)` and write its attributes inside `variantSet.withEditTarget { _ in ... }`. USDKit restores the previous edit target when the closure exits.
- For temporary edits outside the root layer, open the stage with a `sessionLayer` or write to a `USDLayer`.
- Choose the export format based on how the scene will be used.
  - `stage.exportPackage(to: url, options:)` (or `exportPackage(options:) -> Data`) bundles layers and dependencies into a self-contained `.usdz` archive. Options include `.preferSmallTextureFiles(quality:)` (`.standard`, `.medium`, `.low`) and `.preferSmallMeshFiles`.
  - `stage.exportFlattened(to:)` collapses composed opinions into a single `.usda` or `.usdc` file.
  - `stage.save()` persists dirty file-backed layers in place (`saveSessionLayers()` for session layers).

Load [references/composition-and-rendering.md](references/composition-and-rendering.md) for complete examples of variant sets, references, and layer operations.

## Bridging Live Stages to RealityKit

Import both `USDKit` and `RealityKit` to access `USDStageComponent` and `USDPlayer`.

- Use automatic mode (`await USDStageComponent(stage, timeCode: .default, allowsHitTesting: true)`) to await the initial render and automatically re-render when the stage or `component.timeCode` changes.
- Use manual mode (`USDStageComponent(allowsHitTesting: true)` with `await USDStageComponent.render(stage, to: entity, at: timeCode)`) for explicit control over when re-rendering happens and to receive a `RenderResult` (`.completed` / `.failed` plus `[USDRenderError]`).
- `allowsHitTesting` is fixed at initialization and cannot be toggled afterward.
- `USDStageComponent.coordinateSpace(on:at:timeCode:)` is **visionOS 27.0+ only** (`@available(iOS, unavailable)`). Do not call it in iOS targets.
- Use `USDPlayer` only when building a custom low-level renderer (`LowLevelMesh`, `LowLevelTexture`, `ShaderGraph`, or Metal). `update(timeCode:)` returns a noncopyable `USDPlayer.FrameUpdate`.

Hand off `RealityView`, camera permission, `ARWorldTrackingConfiguration.isSupported` checks on iPhone, `AnchorEntity` plane anchoring, raycasting, and RealityKit gestures to `realitykit`.

## Common Mistakes

- **Sending `USDStage`, `USDLayer`, or `USDPrim` across actors or `Task.detached`.** All live USDKit scene handles are explicitly non-`Sendable` (`@available(*, unavailable)`). Isolate stage ownership to one actor and pass `Sendable` paths, tokens, or exported files/data across boundaries.
- **Using Swift `Int` or `UInt` with `USDPrim` subscripts or `USDArray`.** Those overloads are deprecated because USD schemas require explicit 32-bit or 64-bit integer widths (`Int32`, `Int64`, `UInt32`, `UInt64`).
- **Calling `USDStageComponent.coordinateSpace(on:at:timeCode:)` on iOS.** That helper is visionOS 27.0+ only.
- **Trying to construct `USDStage.EditTarget(layer:)` directly.** `USDStage.EditTarget` exposes no public layer initializer in iOS 27.2. Use `variantSet.withEditTarget` for variant edits, `sessionLayer` in `USDStage.open`, or `USDLayer` authoring methods.
- **Masking variant sizes.** A local `size` value wins over the variants. When adding size variants to `buildBoxStage`, replace the local `0.5` assignment with the call to `authorSizeVariants(on:)`.
- **Forgetting `upAxis`, `metersPerUnit`, or `defaultPrim` on generated stages.** Referenced assets without `defaultPrim` fail targetless references, and mismatched units/axes produce mis-scaled or rotated models in RealityKit.
- **Assuming `addTransformOperation(type:)` returns the created `USDTransformOperation`.** It returns `Void`. Read the appended operation from `prim.transformOperations`.
- **Using `USDKit` + `USDStageComponent` merely to display an unchanging bundled USDZ.** Prefer RealityKit's `ModelEntity(named:)` / `Entity(named:)` when no runtime USD authoring or composition is needed.
- **Ignoring `USDStageComponent.RenderResult.errors` or leaving `USDStage.ObservationToken` unretained.** Dropping the observation token unregisters stage change observers immediately.

## Review Checklist

- [ ] Task requires USD authoring, inspection, composition, or export (not just static USDZ rendering in `realitykit`)
- [ ] `USDStage`, `USDLayer`, and `USDPrim` handles stay confined to a single actor, and only `Sendable` types cross concurrency boundaries
- [ ] Generated stages author `upAxis`, `metersPerUnit`, and `defaultPrim`
- [ ] Attribute values and `USDArray` elements use explicit fixed-width types (`Int32`/`Int64`/`UInt32`/`UInt64`/`Float`/`Double`/`USDValue.Vec*`) instead of deprecated `Int`/`UInt`
- [ ] Dynamic paths and identifiers validated with `USDLayer.Path(validating:)` and `USDToken.isValidIdentifier(_:namespaced:)`
- [ ] Large read-only inspections use `loadingPayloads: .none` when geometry is unnecessary
- [ ] Variant edits select each option, author inside `variantSet.withEditTarget`, and omit stronger local opinions on the prim for variant-controlled attributes
- [ ] `USDStageComponent` chooses automatic vs. manual mode intentionally, sets `allowsHitTesting` at init, inspects `RenderResult.errors`, and avoids visionOS-only `coordinateSpace(on:at:timeCode:)` on iOS
- [ ] Any `USDStage.ObservationToken` is retained for the lifetime of observation

## References

- Read [references/composition-and-rendering.md](references/composition-and-rendering.md) for composition, transforms, export, and RealityKit bridge recipes
- [USDKit](https://sosumi.ai/documentation/usdkit)
- [USDStage](https://sosumi.ai/documentation/usdkit/usdstage)
- [USDPrim](https://sosumi.ai/documentation/usdkit/usdprim)
- [USDLayer](https://sosumi.ai/documentation/usdkit/usdlayer)
- [USDValue](https://sosumi.ai/documentation/usdkit/usdvalue)
- [USDToken](https://sosumi.ai/documentation/usdkit/usdtoken)
- [USDArray](https://sosumi.ai/documentation/usdkit/usdarray)
- [USDTransformOperation](https://sosumi.ai/documentation/usdkit/usdtransformoperation)
- [USDStageComponent](https://sosumi.ai/documentation/usdkit/usdstagecomponent)
- [USDPlayer](https://sosumi.ai/documentation/usdkit/usdplayer)
- [USDRenderError](https://sosumi.ai/documentation/usdkit/usdrendererror)
