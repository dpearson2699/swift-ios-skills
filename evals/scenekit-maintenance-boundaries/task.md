# SceneKit Maintenance Snippet Audit

## Problem/Feature Description

During maintenance of an existing SceneKit app, a review finds these snippets
and a broader feature proposal:

```swift
scene.setAttribute(["UnitMetersPerUnit": 1.0],
                   forKey: SCNScene.Attribute.unit.rawValue)

node.physicsBody = SCNPhysicsBody(
    type: .dynamic,
    shape: SCNPhysicsShape(geometry: mesh)
)
```

The same change list also proposes rewriting gameplay scoring with GameKit
while touching the 3D scene graph.

Audit the snippets and proposal. Address what should change, which real
`SCNScene.Attribute` metadata keys exist, whether the
`SCNPhysicsShape(geometry:)` spelling is accepted in Swift, what resulting shape
it produces, whether that setup suits a dynamic body, and where related work
should be handed off.

## Output Specification

Create a file named `scenekit-maintenance-audit.md` with the items below.

- Corrections for the scene attribute and unit handling, plus the real `SCNScene.Attribute` metadata keys.
- An assessment of the `SCNPhysicsShape(geometry:)` spelling, the resulting collision shape, dynamic body suitability, and a recommended physics-shape snippet.
- A short note on GameKit scope and handoff.
- Any SceneKit maintenance caveats needed for the review.

Do not create a full game architecture document.
