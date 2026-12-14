# RealityKit + ARKit Extended Patterns

Use these recipes to add physics, interaction, lighting and accessible controls to an iOS scene.

## Contents

- [Physics Simulation](#physics-simulation)
- [Entity Animations](#entity-animations)
- [Custom Materials and Lighting](#custom-materials-and-lighting)
- [Entity Component System](#entity-component-system)
- [Occlusion and Environment](#occlusion-and-environment)
- [RealityKit + SwiftUI Integration](#realitykit--swiftui-integration)
- [Performance Tips](#performance-tips)

## Physics Simulation

### Rigid Body Physics

```swift
import RealityKit
import SwiftUI

@MainActor
func createPhysicsScene(content: RealityViewCameraContent) {
    // Ground plane (static body)
    let ground = ModelEntity(
        mesh: .generatePlane(width: 2, depth: 2),
        materials: [SimpleMaterial(color: .gray, isMetallic: false)]
    )
    ground.components.set(PhysicsBodyComponent(
        massProperties: .default,
        material: .default,
        mode: .static
    ))
    ground.components.set(CollisionComponent(
        shapes: [.generateBox(size: [2, 0.01, 2])]
    ))
    ground.position = [0, -0.5, -1]
    content.add(ground)

    // Falling box (dynamic body)
    let box = ModelEntity(
        mesh: .generateBox(size: 0.1),
        materials: [SimpleMaterial(color: .red, isMetallic: true)]
    )
    box.components.set(PhysicsBodyComponent(
        massProperties: .init(mass: 1.0),
        material: PhysicsMaterialResource.generate(
            staticFriction: 0.5,
            dynamicFriction: 0.5,
            restitution: 0.7
        ),
        mode: .dynamic
    ))
    box.components.set(CollisionComponent(
        shapes: [.generateBox(size: [0.1, 0.1, 0.1])]
    ))
    box.position = [0, 0.5, -1]
    content.add(box)
}
```

### Applying Forces and Impulses

```swift
// Apply a continuous force (in Newtons)
if var physics = entity.components[PhysicsBodyComponent.self] {
    // Forces are applied per-frame via the physics simulation
}

// Apply an instantaneous impulse
if let physicsEntity = entity as? HasPhysicsBody {
    physicsEntity.addForce([0, 10, 0], relativeTo: nil)
    physicsEntity.applyLinearImpulse([5, 0, 0], relativeTo: nil)
}
```

### Collision Detection

```swift
RealityView { content in
    // Setup entities...

    _ = content.subscribe(to: CollisionEvents.Began.self) { event in
        print("Collision between \(event.entityA.name) and \(event.entityB.name)")
    }

    _ = content.subscribe(to: CollisionEvents.Ended.self) { event in
        print("Collision ended between \(event.entityA.name) and \(event.entityB.name)")
    }
}
```

## Entity Animations

### Transform Animation

```swift
@MainActor
func animateEntity(_ entity: Entity) {
    // Move to a new position over 2 seconds
    var transform = entity.transform
    transform.translation = [0.5, 0, -0.5]

    entity.move(
        to: transform,
        relativeTo: entity.parent,
        duration: 2.0,
        timingFunction: .easeInOut
    )
}
```

### Orbit Animation

```swift
@MainActor
func orbitAnimation(
    entity: Entity,
    content: RealityViewCameraContent
) {
    var angle: Float = 0
    let radius: Float = 0.3
    let center = SIMD3<Float>(0, 0, -0.8)

    _ = content.subscribe(to: SceneEvents.Update.self) { event in
        angle += Float(event.deltaTime) * 1.5
        entity.position = center + SIMD3<Float>(
            cos(angle) * radius,
            0,
            sin(angle) * radius
        )
    }
}
```

### Playing USDZ Animations

```swift
RealityView { content in
    if let character = try? await ModelEntity(named: "character") {
        content.add(character)

        // Play all available animations
        if let animation = character.availableAnimations.first {
            character.playAnimation(
                animation.repeat(duration: .infinity),
                transitionDuration: 0.5,
                startsPaused: false
            )
        }
    }
}
```

## Custom Materials and Lighting

### Metallic, Transparent and Textured Materials

Use `SimpleMaterial` for a metallic or textured surface. Use [`UnlitMaterial`](https://sosumi.ai/documentation/realitykit/unlitmaterial) when a translucent surface should ignore scene lighting.

```swift
import RealityKit
import SwiftUI

@MainActor
func makeMaterials(wood: TextureResource) -> [any RealityKit.Material] {
    let metallic = SimpleMaterial(color: UIColor.gray, roughness: 0.1, isMetallic: true)
    var transparent = UnlitMaterial(color: .blue)
    transparent.blending = .transparent(opacity: 0.5)
    var textured = SimpleMaterial()
    textured.color = .init(tint: .white, texture: .init(wood))
    return [metallic, transparent, textured]
}
```

### Environment Lighting

Attach [`ImageBasedLightComponent`](https://sosumi.ai/documentation/realitykit/imagebasedlightcomponent) to a light source. Point each receiver at that entity. A single model can host both components.

```swift
@MainActor
func light(_ model: Entity, with resource: EnvironmentResource) {
    model.components.set(ImageBasedLightComponent(
        source: .single(resource), intensityExponent: 1.0
    ))
    model.components.set(ImageBasedLightReceiverComponent(imageBasedLight: model))
}
```

## Entity Component System

### Custom Components

Define custom components to attach data to entities:

```swift
import RealityKit

struct HealthComponent: Component {
    var currentHealth: Float
    var maxHealth: Float

    var healthPercentage: Float {
        currentHealth / maxHealth
    }
}

// Register the component (once, at app launch)
HealthComponent.registerComponent()

// Attach to an entity
let enemy = ModelEntity(
    mesh: .generateBox(size: 0.1),
    materials: [SimpleMaterial(color: .red, isMetallic: false)]
)
enemy.components.set(HealthComponent(
    currentHealth: 100,
    maxHealth: 100
))
```

### Custom Systems

Systems process entities with matching components each frame:

```swift
struct HealthColorSystem: System {
    static let query = EntityQuery(where: .has(HealthComponent.self))

    init(scene: Scene) { }

    func update(context: SceneUpdateContext) {
        for entity in context.entities(
            matching: Self.query,
            updatingSystemWhen: .rendering
        ) {
            guard let health = entity.components[HealthComponent.self],
                  var model = entity.components[ModelComponent.self]
            else { continue }

            let ratio = health.healthPercentage
            let color = UIColor(
                red: CGFloat(1 - ratio),
                green: CGFloat(ratio),
                blue: 0,
                alpha: 1
            )
            model.materials = [SimpleMaterial(
                color: color,
                isMetallic: false
            )]
            entity.components.set(model)
        }
    }
}

// Register the system
HealthColorSystem.registerSystem()
```

## Occlusion and Environment

### Occlusion Material

Use occlusion materials to hide virtual content behind real-world surfaces:

```swift
let occlusionPlane = ModelEntity(
    mesh: .generatePlane(width: 1, depth: 1),
    materials: [OcclusionMaterial()]
)
occlusionPlane.position = [0, -0.5, -1]
content.add(occlusionPlane)
```

This makes virtual objects appear to go behind real-world surfaces.

### Environment Configuration

Use `content.camera = .spatialTracking` for an AR camera on a supported iPhone.
For a virtual product preview, set the camera to `.virtual` and assign a
[skybox](https://sosumi.ai/documentation/realitykit/realityviewenvironment/skybox(_:)).

```swift
struct PreviewScene: View {
    let resource: EnvironmentResource

    var body: some View {
        RealityView { content in
            content.camera = .virtual
            content.environment = .skybox(resource)
        }
    }
}
```

## RealityKit + SwiftUI Integration

### AR Model Viewer with Controls

Add `NSCameraUsageDescription` and bundle the named models. Here the view
owns all the root entities. Replace only the previous model if your scene
also owns anchors or lights. Changing the picker cancels the old load and
keeps the last successful model visible until its replacement is ready.

```swift
import AVFoundation
import RealityKit
import SwiftUI

struct ARModelViewer: View {
    @State private var name = "robot"
    @State private var scale: Float = 0.01
    @State private var cameraAuthorized: Bool?
    @State private var model: ModelEntity?
    @State private var loadError: String?

    var body: some View {
        Group {
            if cameraAuthorized == true {
                scene
            } else if cameraAuthorized == false {
                ContentUnavailableView("Camera access required", systemImage: "camera")
            } else {
                ProgressView()
            }
        }
        .task {
            cameraAuthorized = await AVCaptureDevice.requestAccess(for: .video)
        }
    }

    private var scene: some View {
        RealityView { content in
            content.camera = .spatialTracking
        } update: { content in
            guard let model else { return }
            for old in content.entities where old !== model {
                content.remove(old)
            }
            if !content.entities.contains(where: { $0 === model }) {
                content.add(model)
            }
            model.scale = [scale, scale, scale]
        }
        .gesture(DragGesture().targetedToAnyEntity().onChanged { value in
            if let point = value.unproject(\.location, to: .scene) {
                model?.setPosition(point, relativeTo: nil)
            }
        })
        .safeAreaInset(edge: .bottom) {
            VStack {
                Picker("Model", selection: $name) {
                    Text("Robot").tag("robot")
                    Text("Chair").tag("chair")
                    Text("Lamp").tag("lamp")
                }
                .pickerStyle(.segmented)
                Slider(value: $scale, in: 0.001...0.05) { Text("Scale") }
                if let loadError { Text(loadError) }
            }
            .padding()
            .background(.regularMaterial)
        }
        .task(id: name) {
            loadError = nil
            do {
                let loaded = try await ModelEntity(named: name)
                try Task.checkCancellation()
                loaded.position = model?.position ?? [0, -0.2, -0.8]
                loaded.generateCollisionShapes(recursive: true)
                loaded.components.set(InputTargetComponent())
                model = loaded
            } catch {
                if !Task.isCancelled { loadError = error.localizedDescription }
            }
        }
    }
}
```

### Entity Accessibility

Make AR content accessible to assistive technologies:

```swift
let model = ModelEntity(
    mesh: .generateBox(size: 0.1),
    materials: [SimpleMaterial(color: .blue, isMetallic: false)]
)
var accessibility = AccessibilityComponent()
accessibility.isAccessibilityElement = true
accessibility.label = "Blue cube"
accessibility.value = "Interactive 3D object"
accessibility.traits = [.button]
accessibility.systemActions = [.activate]
model.components.set(accessibility)
```

## Performance Tips

### Entity Pooling

Reuse entities instead of creating and destroying them repeatedly:

```swift
@MainActor
final class EntityPool {
    private var available: [ModelEntity] = []
    private let mesh: MeshResource
    private let materials: [any Material]

    init(mesh: MeshResource, materials: [any Material], initialCount: Int) {
        self.mesh = mesh
        self.materials = materials
        for _ in 0..<initialCount {
            let entity = ModelEntity(mesh: mesh, materials: materials)
            entity.isEnabled = false
            available.append(entity)
        }
    }

    func acquire() -> ModelEntity {
        if let entity = available.popLast() {
            entity.isEnabled = true
            return entity
        }
        return ModelEntity(mesh: mesh, materials: materials)
    }

    func release(_ entity: ModelEntity) {
        entity.isEnabled = false
        entity.removeFromParent()
        available.append(entity)
    }
}
```

### Reducing Draw Calls

- Merge static entities into a single entity when possible
- Use instancing for repeated identical geometry
- Limit the number of unique materials in a scene
- Use LOD (level of detail) models for objects at varying distances

### Memory Management

- Unload entities that are no longer visible
- Use `ModelEntity(named:in:)` with a specific bundle to control resource loading
- Monitor memory with Instruments (RealityKit Trace template)
- Set `entity.isEnabled = false` instead of removing entities you will reuse
