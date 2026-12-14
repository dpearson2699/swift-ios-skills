# USDKit Composition, Transforms, and RealityKit Bridge Recipes

Focused Swift recipes for multi-layer OpenUSD composition, variant sets, transform authoring, and rendering live `USDStage` instances through RealityKit on iOS 27+.

## Contents

- [References, Payloads, and Sublayers](#references-payloads-and-sublayers)
- [Authoring Variant Sets Safely](#authoring-variant-sets-safely)
- [Transform Stacks and Time Samples](#transform-stacks-and-time-samples)
- [Observing Stage Changes](#observing-stage-changes)
- [Rendering Live Stages with USDStageComponent](#rendering-live-stages-with-usdstagecomponent)
- [Custom Pipelines with USDPlayer](#custom-pipelines-with-usdplayer)

## References, Payloads, and Sublayers

Keep shared asset definitions modular with references, defer heavy geometry with payloads, and stack non-destructive overrides with sublayers (`subLayerPaths` are ordered strongest to weakest).

```swift
import Foundation
import USDKit

func composeAssemblyStage(propAssetPath: String, heavyScanPath: String, outputURL: URL) throws {
    let stage = USDStage(displayName: "Assembly")
    stage.upAxis = "Y"
    stage.metersPerUnit = 1.0

    let root = stage.definePrim(at: "/Scene", type: "Xform")
    stage.defaultPrim = root

    let prop = stage.definePrim(at: "/Scene/Prop", type: "Xform")
    try prop.references.add(USDPrim.Reference(assetPath: propAssetPath))

    let scan = stage.definePrim(at: "/Scene/Scan", type: "Xform")
    try scan.payloads.add(USDPrim.Payload(assetPath: heavyScanPath))

    try stage.exportPackage(
        to: outputURL,
        options: [.preferSmallTextureFiles(quality: .medium), .preferSmallMeshFiles]
    )
}
```

When layering temporary runtime overrides that should never overwrite the source file, open the stage with an anonymous `sessionLayer`.

```swift
import System
import USDKit

func openWithSessionOverlay(filePath: FilePath) throws -> USDStage {
    let sessionLayer = try USDLayer(displayName: "SessionOverrides")
    return try USDStage.open(filePath, sessionLayer: sessionLayer, options: [.loadRule(.all)])
}
```

## Authoring Variant Sets Safely

Select a registered option before writing its attributes. Validate dynamic names against `variantSet.variantNames` first. An unknown name can become the selection without throwing. `withEditTarget(layer:_:)` sets `stage.editTarget` for the closure and restores the previous target on return or throw.

Start with a cube that has no local `size` opinion. A value written directly on the cube masks the sizes in both variants.

```swift
import USDKit

func authorSizeVariants(on prim: USDPrim) throws {
    let variantSet = try prim.variantSets.add("sizePreset")
    try variantSet.add("compact")
    try variantSet.add("large")

    try variantSet.setSelection("compact")
    variantSet.withEditTarget { _ in
        prim["size", as: Double.self] = 0.25
    }

    try variantSet.setSelection("large")
    variantSet.withEditTarget { _ in
        prim["size", as: Double.self] = 1.0
    }

    try variantSet.setSelection("compact")
}
```

## Transform Stacks and Time Samples

`addTransformOperation(type:)` appends an operation to `prim.transformOperations` and returns `Void`. Write default or time-sampled values to the operation's backing `attribute`, then query the composed matrix with `prim.transform(at:)`.

```swift
import USDKit

func animateVerticalLift(on prim: USDPrim) {
    prim.clearTransformOperations()
    prim.addTransformOperation(type: .translate)
    guard let translateOp = prim.transformOperations.last else { return }

    translateOp.attribute.setValue(USDValue.Vec3d(0, 0, 0), at: USDStage.TimeCode(0))
    translateOp.attribute.setValue(USDValue.Vec3d(0, 1.5, 0), at: USDStage.TimeCode(48))
}
```

## Observing Stage Changes

Retain the returned `USDStage.ObservationToken` for as long as you want change notifications. Releasing the token unregisters the observer.

```swift
import USDKit

final class StageWatcher {
    private var token: USDStage.ObservationToken?

    func observe(stage: USDStage, onChange: @escaping () -> Void) {
        token = stage.addObserver(for: USDStage.ObjectsDidChange.self) { _ in
            onChange()
        }
    }
}
```

## Rendering Live Stages with USDStageComponent

Import both `USDKit` and `RealityKit` to use `USDStageComponent`. Keep stage mutations and component updates on `@MainActor`.

### Automatic Mode

Use automatic mode when RealityKit should re-render whenever the stage or `component.timeCode` changes.

```swift
import RealityKit
import USDKit

@MainActor
func attachAutomaticStage(_ stage: USDStage, to hostEntity: Entity) async -> USDStageComponent.RenderResult {
    let component = await USDStageComponent(stage, timeCode: .default, allowsHitTesting: true)
    hostEntity.components.set(component)
    return await USDStageComponent.waitForRenderCompletion(on: hostEntity)
}
```

### Manual Mode

Use manual mode when batching multiple stage edits and rendering explicitly at a chosen time code.

```swift
import RealityKit
import USDKit

@MainActor
func renderStageManually(
    _ stage: USDStage,
    into hostEntity: Entity,
    at timeCode: USDStage.TimeCode
) async -> USDStageComponent.RenderResult {
    if hostEntity.components[USDStageComponent.self] == nil {
        hostEntity.components.set(USDStageComponent(allowsHitTesting: false))
    }
    return await USDStageComponent.render(stage, to: hostEntity, at: timeCode)
}
```

Inspect `result.status` (`.completed` or `.failed`) and `result.errors` (`[USDRenderError]`). Do not call `USDStageComponent.coordinateSpace(on:at:timeCode:)` in iOS targets — it is visionOS 27.0+ only.

## Custom Pipelines with USDPlayer

Use `USDPlayer` when driving custom RealityKit `LowLevelMesh`/`LowLevelTexture`/`ShaderGraph` or Metal pipelines instead of `USDStageComponent`. `update(timeCode:)` returns a noncopyable (`~Copyable`) `USDPlayer.FrameUpdate` whose `take*` methods consume delta payloads once.

```swift
import RealityKit
import USDKit

func consumeFrameUpdate(player: USDPlayer, at timeCode: USDStage.TimeCode) -> [USDPlayer.MeshData] {
    guard var update = player.update(timeCode: timeCode) else { return [] }
    var addedMeshes: [USDPlayer.MeshData] = []
    for meshID in update.meshAdditions {
        if let meshData = update.takeMeshAddition(id: meshID) {
            addedMeshes.append(meshData)
        }
    }
    return addedMeshes
}
```
