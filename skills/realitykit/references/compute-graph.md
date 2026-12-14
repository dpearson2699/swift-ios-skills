# Compute Graph in RealityKit (iOS 27+)

Build and drive programmable GPU particle effects and compute simulations in RealityKit using the `ComputeGraph` framework and the `RealityKit` + `ComputeGraph` cross-import overlay (iOS 27.0+, iPadOS 27.0+, Mac Catalyst 27.0+, macOS 27.0+, tvOS 27.0+, visionOS 27.0+, Reality Composer Pro 3.0+).

## Contents

- [When to Use Compute Graph vs. ParticleEmitterComponent](#when-to-use-compute-graph-vs-particleemittercomponent)
- [Hosting a Compute Graph on a RealityKit Entity](#hosting-a-compute-graph-on-a-realitykit-entity)
- [Runtime Controls, Spawning, and Uniforms](#runtime-controls-spawning-and-uniforms)
- [Programmatic Compilation Pipeline and Standalone Metal](#programmatic-compilation-pipeline-and-standalone-metal)
- [Common Mistakes](#common-mistakes)
- [References](#references)

## When to Use Compute Graph vs. ParticleEmitterComponent

- Use `ParticleEmitterComponent` for standard built-in particle presets where fixed emitter parameters are enough.
- Use `ComputeGraph` + `ComputeGraphComponent` when you need custom per-stage GPU simulation logic (emission, initialization, forces, modules, outputs, custom MSL functions) authored in Reality Composer Pro 3.0+ or constructed programmatically in Swift.
- Use standalone `ComputeGraphSimulation` (with `import ComputeGraph` and Metal, without RealityKit) for custom Metal renderers or headless simulation testing.

Apple documents no `ComputeGraph`-specific entitlement or Info.plist key. Check the host app’s RealityKit, ARKit and Metal requirements separately.

## Hosting a Compute Graph on a RealityKit Entity

Import both `RealityKit` and `ComputeGraph` to bring in `ComputeGraphResource`, `ComputeGraphComponent`, `ComputeGraphRuntimeComponent`, `ComputeGraphSharedUniforms`, and `ComputeGraphViewpointComponent`.

Load pre-authored graph assets asynchronously with `ComputeGraphResource(contentsOf:bundle:)` inside the `RealityView` `make` closure and attach `ComputeGraphComponent(resource:)` to an entity. RealityKit automatically creates child entities (each with `ComputeGraphOutputComponent`, `ModelComponent`, and materials) and attaches `ComputeGraphRuntimeComponent` on the first active frame.

```swift
import ComputeGraph
import RealityKit
import SwiftUI

struct ComputeGraphEntityView: View {
    let graphURL: URL

    var body: some View {
        RealityView { content in
            guard let resource = try? await ComputeGraphResource(
                contentsOf: graphURL,
                bundle: .main
            ) else {
                return
            }

            let emitterEntity = Entity()
            emitterEntity.name = "particleGraph"
            emitterEntity.position = [0, 0, -0.8]

            var graphComponent = ComputeGraphComponent(resource: resource)
            graphComponent.play()
            emitterEntity.components.set(graphComponent)
            content.add(emitterEntity)
        }
    }
}
```

To build a `ComputeGraphResource` programmatically on `@MainActor` from Swift-authored graphs, compile `ComputeNodeGraph.Pipelines` asynchronously first, then call `try ComputeGraphResource(graph:pipelines:dependencies:)`.

## Runtime Controls, Spawning, and Uniforms

Mutate `ComputeGraphComponent` on the entity to control playback, spawn elements, and update typed uniforms.

- Control playback with `play()`, `pause()`, `step()`, `fastForward()`, `fastForward(stepCount:stepDeltaTime:)`, `state` (`.playing`, `.paused`, `.stepping`), `simulationRate`, and `randomSeed`.
- Spawn elements programmatically with `spawn(element:in:)` or `spawn(elements:in:)` using `ElementSpawnParameters(position:velocity:size:color:lifetime:)`.
- Update uniforms by caching `let handle = component.uniformHandle(named: "windStrength")` once and calling `component.setUniformValue(value, for: handle)` per frame (values must conform to `BitwiseCopyable`). For values shared across multiple compute-graph entities, use `ComputeGraphSharedUniforms`.
- Toggle individual output nodes with `setOutputEnabled(_:enabled:)`, override materials or meshes via `materials` / `models`, and bind custom Metal resources via `setTexture(_:port:)` or `setBuffer(_:bufferOffset:elementCount:at:)`.
- Perform live GPU readback once active by reading `entity.components[ComputeGraphRuntimeComponent.self]` to inspect `.simulation` or calling `readOutput(_:)` / `readOutputs(_:)` for output `MTLBuffer`s. Never add `ComputeGraphRuntimeComponent` manually.
- Attach `ComputeGraphViewpointComponent` with `viewPosition` and `viewDirection` when a graph consumes the `viewpoint` node outside default camera tracking.

```swift
import ComputeGraph
import RealityKit

@MainActor
func burstParticles(on entity: Entity, windStrength: Float) {
    guard var component = entity.components[ComputeGraphComponent.self] else { return }

    if let windHandle = component.uniformHandle(named: "windStrength") {
        component.setUniformValue(windStrength, for: windHandle)
    }

    let burst = [
        ElementSpawnParameters(
            position: [0, 0.1, 0],
            velocity: [0, 0.4, 0],
            size: [0.02, 0.02],
            color: [1, 0.8, 0.3, 1],
            lifetime: 1.5
        )
    ]
    component.spawn(elements: burst)
    entity.components.set(component)
}
```

## Programmatic Compilation Pipeline and Standalone Metal

Follow this three-step pipeline when authoring graphs in code or running Compute Graph directly on a Metal command queue without RealityKit.

1. Describe the graph with `ComputeNodeGraph` by adding nodes and edges (using built-in stage namespaces `emitter`, `initialize`, `force`, `module`, `output`, `graph`, `group`, `texture`, `random`, or custom MSL functions supplied via `ComputeNodeGraph.Library` / `LibraryReference`), or decode serialized graph data with `ComputeNodeGraph(data:)`.
2. Construct `try ComputeNodeGraph.Assembly(graph)` when you need to inspect `constantBuffers`, `deviceBuffers`, `textures`, `namedUniforms`, and `uniformBufferSize` before shader compilation.
3. Compile reusable shaders asynchronously via `try await ComputeNodeGraph.Pipelines(graph)` (or `init(descriptor:)` with `PipelinesDescriptor`). `Pipelines` is `Sendable` and can back multiple concurrent `ComputeGraphSimulation` instances.

At runtime, drive a standalone simulation each frame with `ComputeGraphSimulation`.

```swift
import ComputeGraph
import Metal

func runSimulationStep(
    graph: ComputeNodeGraph,
    commandQueue: any MTLCommandQueue,
    deltaTime: Float
) async throws {
    let pipelines = try await ComputeNodeGraph.Pipelines(graph)
    let simulation = ComputeGraphSimulation(pipelines: pipelines, commandQueue: commandQueue)
    _ = simulation.setUniform(Float(9.81), named: "gravity")

    guard let commandBuffer = commandQueue.makeCommandBuffer(),
          let computeEncoder = commandBuffer.makeComputeCommandEncoder() else {
        return
    }

    let params = ComputeGraphSimulation.AdvanceParams(
        deltaTime: deltaTime,
        commandBuffer: commandBuffer,
        computeEncoder: computeEncoder
    )
    simulation.advance(params)
    computeEncoder.endEncoding()
    commandBuffer.commit()
}
```

## Common Mistakes

- **Calling deprecated `ComputeGraphResource(contentsOf:)` without `bundle:`.** Use `ComputeGraphResource(contentsOf: url, bundle:)` instead.
- **Adding `ComputeGraphRuntimeComponent` or `ComputeGraphOutputComponent` manually.** Both are framework-managed `TransientComponent`s created automatically once `ComputeGraphComponent` becomes active.
- **Recompiling `ComputeNodeGraph.Pipelines` per entity instance.** Compile once asynchronously and share the `Sendable` `Pipelines` (or `ComputeGraphResource`) across entities.
- **Looking up uniforms by string on every frame.** Resolve `uniformHandle(named:)` once and reuse the handle in `setUniformValue(_:for:)`.
- **Passing non-`BitwiseCopyable` or misaligned Swift structs as uniforms.** Match the layout declared in `ComputeNodeGraph.Assembly.namedUniforms` / `StructureLayout`.

## References

- [Compute Graph](https://sosumi.ai/documentation/computegraph)
- [ComputeNodeGraph](https://sosumi.ai/documentation/computegraph/computenodegraph)
- [ComputeNodeGraph.Assembly](https://sosumi.ai/documentation/computegraph/computenodegraph/assembly)
- [ComputeNodeGraph.Pipelines](https://sosumi.ai/documentation/computegraph/computenodegraph/pipelines)
- [ComputeGraphSimulation](https://sosumi.ai/documentation/computegraph/computegraphsimulation)
- [ComputeGraphComponent](https://sosumi.ai/documentation/realitykit/computegraphcomponent)
- [ComputeGraphResource](https://sosumi.ai/documentation/realitykit/computegraphresource)
- [ComputeGraphRuntimeComponent](https://sosumi.ai/documentation/realitykit/computegraphruntimecomponent)
- [ComputeGraphSharedUniforms](https://sosumi.ai/documentation/realitykit/computegraphshareduniforms)
- [ComputeGraphViewpointComponent](https://sosumi.ai/documentation/realitykit/computegraphviewpointcomponent)
