---
name: swiftdata
description: "Build SwiftData persistence. Use when defining @Model schemas and relationships, fetching with @Query or #Predicate, grouping results or observing changes on iOS 27, isolating ModelContext access, migrating persistent stores, syncing with CloudKit, or sharing a store with Core Data."
---

# SwiftData

Persist, query, and manage structured data in iOS 26+ and iOS 27+ apps using SwiftData with Swift 6.4.

## Contents

- [Model Definition](#model-definition)
- [ModelContainer Setup](#modelcontainer-setup)
- [CloudKit Sync](#cloudkit-sync)
- [CRUD Operations](#crud-operations)
- [`@Query` in SwiftUI](#query-in-swiftui)
- [Real-Time and Remote Observation (iOS 27+)](#real-time-and-remote-observation-ios-27)
- [#Predicate](#predicate)
- [FetchDescriptor](#fetchdescriptor)
- [Schema Versioning and Migration](#schema-versioning-and-migration)
- [Core Data Coexistence Boundary](#core-data-coexistence-boundary)
- [Concurrency (`@ModelActor`)](#concurrency-modelactor)
- [SwiftUI Integration](#swiftui-integration)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Model Definition

Apply `@Model` to a **class** (not struct). It synthesizes `PersistentModel`
conformance. Model instances remain context/actor-bound; pass their
`PersistentIdentifier`, not the instance, across actors.

```swift
@Model
class Trip {
    var name: String
    var destination: String
    var startDate: Date
    var endDate: Date
    var isFavorite: Bool = false
    var isProcessed = false
    @Attribute(.externalStorage) var imageData: Data?
    @Relationship(deleteRule: .cascade, inverse: \LivingAccommodation.trip)
    var accommodation: LivingAccommodation?
    @Transient var isSelected: Bool = false  // Always provide default

    init(name: String, destination: String, startDate: Date, endDate: Date) {
        self.name = name; self.destination = destination
        self.startDate = startDate; self.endDate = endDate
    }
}
```

Common `@Attribute` options include `.externalStorage`, `.unique`, `.spotlight`, `.allowsCloudEncryption`, `.preserveValueOnDeletion`, `.ephemeral`, `.transformable(by:)`, and `.codable` (iOS 27.0+). Rename stored properties with `@Attribute(originalName: "old_name")`.

Use `@Attribute(.codable)` on iOS 27+ for opaque values such as
`MKMapItem.Identifier`. Compatible structs can already use composite
attributes on iOS 17+. Before changing representation, check [schema and
migration implications](references/swiftdata-advanced.md#composite-attributes-and-codable-values).

For list performance, measure what the store reads. Keep large detail text
and binary data in related models when the list doesn’t need them. See
[partial fetch caveats](references/swiftdata-queries.md#propertiestofetch-partial-loading).

**`@Relationship`**: `deleteRule:` `.cascade`/`.nullify`(default)/`.deny`/`.noAction`. Specify `inverse:` for reliable behavior. Unidirectional (iOS 18+): `inverse: nil`.

**#Unique (iOS 18+)**: `#Unique<Person>([\.firstName, \.lastName])` -- compound uniqueness.

**Inheritance (iOS 26+)**: `@Model class BusinessTrip: Trip { var company: String }`.

Supported types: `Bool`, `Int`/`UInt` variants, `Float`, `Double`, `String`, `Date`, `Data`, `URL`, `UUID`, `Decimal`, `Array`, `Dictionary`, `Set`, `Codable` enums, `Codable` structs and other compatible `Codable` value types, and relationships to `@Model` classes.

## ModelContainer Setup

```swift
// Basic
let container = try ModelContainer(for: Trip.self, LivingAccommodation.self)

// Configured
let config = ModelConfiguration("Store", isStoredInMemoryOnly: false,
    groupContainer: .identifier("group.com.example.app"),
    cloudKitDatabase: .private("iCloud.com.example.app"))
let container = try ModelContainer(for: Trip.self, configurations: config)

// With migration plan
let container = try ModelContainer(for: SchemaV2.Trip.self,
    migrationPlan: TripMigrationPlan.self)

// In-memory (previews/tests)
let container = try ModelContainer(for: Trip.self,
    configurations: ModelConfiguration(isStoredInMemoryOnly: true))
```

## CloudKit Sync

`ModelConfiguration(..., cloudKitDatabase:)` opts a SwiftData store into
automatic CloudKit sync, but app entitlements still gate sync.

For any SwiftData CloudKit setup or schema-review task, include a separate
**Capabilities** verdict before schema findings:

- **Capabilities**: Xcode target has the iCloud capability with CloudKit enabled
  and the intended container selected, plus Background Modes > Remote
  notifications. Without these entitlements, automatic sync is not fully
  configured even if `cloudKitDatabase` is set.
- **Schema compatibility**: no `@Attribute(.unique)` or `#Unique`;
  relationships are optional, have explicit inverses where needed, and avoid
  `.deny`; large `Data` uses `@Attribute(.externalStorage)`.
- **Scalar attributes**: do not make every scalar optional just for CloudKit.
  Give nonoptional fields a schema default that can populate records from
  other clients. Verify the generated schema on an existing store.
- **Schema rollout**: initialize the development schema only in nonproduction
  builds, verify it in CloudKit Dashboard, promote before release, and treat
  production changes as additive only.

## CRUD Operations

For destructive batches and migrations, first run the exact predicate or
version hop against a disposable copy and record affected identifiers/counts.
Execute with explicit transaction/save semantics, refetch, and verify values,
relationships, counts, and invariants. On failure, fix the predicate/schema and
restore a pristine fixture before retrying; never blindly replay a destructive
operation.

```swift
func addFavorite(_ trip: Trip, in context: ModelContext) throws {
    try context.transaction {
        context.insert(trip)
        trip.isFavorite = true
    }
}

func removeTrip(_ trip: Trip, from context: ModelContext) throws {
    context.delete(trip)
    try context.save()
}
```

Update managed objects in their own context. Use `try context.save()` at
a boundary where the caller must know about persistence errors.

## `@Query` in SwiftUI

```swift
struct TripListView: View {
    @Query(filter: #Predicate<Trip> { $0.isFavorite == true },
           sort: \Trip.startDate, order: .reverse)
    private var favorites: [Trip]

    var body: some View { List(favorites) { trip in Text(trip.name) } }
}

// Dynamic query via init
struct SearchView: View {
    @Query private var trips: [Trip]
    init(search: String) {
        _trips = Query(filter: #Predicate<Trip> { trip in
            search.isEmpty || trip.name.localizedStandardContains(search)
        }, sort: [SortDescriptor(\Trip.name)])
    }
    var body: some View { List(trips) { trip in Text(trip.name) } }
}

// FetchDescriptor query
struct RecentView: View {
    static var desc: FetchDescriptor<Trip> {
        var descriptor = FetchDescriptor<Trip>(sortBy: [SortDescriptor(\Trip.startDate, order: .reverse)])
        descriptor.fetchLimit = 5
        return descriptor
    }
    @Query(RecentView.desc) private var recent: [Trip]
    var body: some View { List(recent) { trip in Text(trip.name) } }
}
```

### Sectioned Queries (iOS 27.0+)

Use `@Query(sort: \Trip.name, sectionBy: \Trip.destination)` with
`SectionedResults<Trip, String>`. An optional string key maps `nil` to
an empty title. For an array query with `sectionBy:`, read `_trips.sections`.
For iOS 26 or computed keys, [group the results in Swift](references/swiftdata-queries.md#sectioned-queries-pattern).

## Real-Time and Remote Observation (iOS 27+)

- Use `ResultsObserver<Trip, Never>` outside SwiftUI for live matching
  models. Keep the observer on the model context’s isolation domain.
  Its `results` is a `FetchResultsCollection<Trip>`. Use a `String` title
  for sections.
- Use `HistoryObserver` for relevant remote transactions. Scope it by model
  or author, observe `eventCounter` and refresh the affected data. On iOS 26
  use `@Query` in views or explicit fetches and persistent history elsewhere.

For observer lifetime and remote changes, see [ResultsObserver and HistoryObserver](references/swiftdata-queries.md#real-time-and-remote-observation-ios-27).

## #Predicate

```swift
#Predicate<Trip> { $0.destination.localizedStandardContains("paris") }  // String
let now = Date()
#Predicate<Trip> { $0.startDate > now }                                 // Date
#Predicate<Trip> { $0.isFavorite && $0.destination != "Unknown" }       // Compound
#Predicate<Trip> { $0.accommodation?.name != nil }                      // Optional
#Predicate<Trip> { $0.tags.contains { $0.name == "adventure" } }        // Collection
```

Supported: `==`, `!=`, `<`, `<=`, `>`, `>=`, `&&`, `||`, `!`, `contains()`, `allSatisfy()`, `filter()`, `starts(with:)`, `localizedStandardContains()`, `caseInsensitiveCompare()`, arithmetic, conditional expressions, optional chaining and binding, nil coalescing, type casting. **Avoid**: loops, nested declarations, mutations, and arbitrary unsupported method calls.

## FetchDescriptor

For [batched fetches or sorted identifiers](references/swiftdata-queries.md#includependingchanges),
set `includePendingChanges = false`. Save first if new rows must qualify.

```swift
func favoriteTripIDs(in context: ModelContext) throws -> [PersistentIdentifier] {
    var descriptor = FetchDescriptor<Trip>(
        predicate: #Predicate<Trip> { $0.isFavorite },
        sortBy: [SortDescriptor(\Trip.startDate), SortDescriptor(\Trip.name)]
    )
    descriptor.includePendingChanges = false
    return try context.fetchIdentifiers(descriptor)
}
```

Use `fetchCount` for a count and `fetch` for models. Check [predicate
limitations](references/predicate-pitfalls.md) for translation failures
and [indexing](references/indexing.md) before optimizing frequent filters.

## Schema Versioning and Migration

```swift
enum SchemaV1: VersionedSchema {
    static let versionIdentifier = Schema.Version(1, 0, 0)
    static var models: [any PersistentModel.Type] { [Trip.self] }
    @Model final class Trip {
        var name: String
        init(name: String) { self.name = name }
    }
}

enum SchemaV2: VersionedSchema {
    static let versionIdentifier = Schema.Version(2, 0, 0)
    static var models: [any PersistentModel.Type] { [Trip.self] }
    @Model final class Trip {
        var name: String
        var startDate: Date?
        init(name: String) { self.name = name }
    }
}

enum TripMigrationPlan: SchemaMigrationPlan {
    static var schemas: [any VersionedSchema.Type] { [SchemaV1.self, SchemaV2.self] }
    static var stages: [MigrationStage] { [migrateV1toV2] }
    static let migrateV1toV2 = MigrationStage.lightweight(
        fromVersion: SchemaV1.self, toVersion: SchemaV2.self)
}
```

Use a [lightweight stage](https://sosumi.ai/documentation/swiftdata/migrationstage)
for compatible changes, such as adding an optional property. If data must
change, put a `.custom` stage in the plan. Use the source schema in
`willMigrate` and the destination schema in `didMigrate`. Save changes in
the appropriate context.
Verify the stage list covers every supported version hop, then migrate a fresh
copy of each old store and assert post-migration data before release.

## Core Data Coexistence Boundary

Use this skill when the work is to run SwiftData alongside an existing Core
Data store or migrate screens from Core Data to SwiftData over time. Keep pure
Core Data stack setup, `NSManagedObjectContext`, `NSFetchRequest`, and batch
Core Data operations in the sibling `core-data` skill.

For coexistence, give boundary guidance before detailed migration advice:

- Point SwiftData and Core Data at the same SQLite store URL.
- Match Core Data entity names, property names, types, and relationship shapes
  in the SwiftData `@Model` definitions, using distinct Swift class names (for
  example `CDTrip` vs `Trip`) so namespaces do not collide.
- Enable `NSPersistentHistoryTrackingKey` on the Core Data store description so
  SwiftData history (`fetchHistory(_:)` or iOS 27.0+ `HistoryObserver`) can
  detect cross-stack changes.
- Use `@Attribute(originalName:)` for SwiftData properties whose persisted Core
  Data names differ from the Swift names.
- Do not write the same entity from both stacks at the same time; assign one
  stack as the writer for each entity during migration.

## Concurrency (`@ModelActor`)

```swift
nonisolated struct TripRecord: Sendable {
    let name, destination: String
    let startDate, endDate: Date
}

@ModelActor
actor DataHandler {
    func importTrips(_ records: [TripRecord]) throws {
        for record in records {
            modelContext.insert(Trip(
                name: record.name, destination: record.destination,
                startDate: record.startDate, endDate: record.endDate
            ))
        }
        try modelContext.save()
    }

    func process(tripID: PersistentIdentifier) throws {
        guard let trip = self[tripID, as: Trip.self] else { return }
        trip.isProcessed = true
        try modelContext.save()
    }
}

func importTrips(_ records: [TripRecord], into container: ModelContainer) async throws {
    let handler = DataHandler(modelContainer: container)
    try await handler.importTrips(records)
}
```

`ModelContainer` is `Sendable`, whereas `ModelContext` is not and must stay on its creating actor. Pass `PersistentIdentifier` (Sendable) across boundaries, and on iOS 27.0+ check `id.isTemporary` before persisting or sharing an identifier from an unsaved insert. Never pass `@Model` objects across actors. Batch related writes inside `modelContext.transaction` or a single save instead of saving in tight loops ([Using Transactions Instead of Save](https://fatbobman.com/en/posts/using-transactions-instead-of-save-in-swiftdata-and-core-data/)).

## SwiftUI Integration

```swift
@main
struct MyApp: App {
    var body: some Scene {
        WindowGroup { ContentView() }
            .modelContainer(for: [Trip.self, LivingAccommodation.self])
    }
}

struct DetailView: View {
    @Environment(\.modelContext) private var modelContext
    let trip: Trip
    var body: some View {
        Text(trip.name)
        Button("Delete") { modelContext.delete(trip) }
    }
}

#Preview {
    let config = ModelConfiguration(isStoredInMemoryOnly: true)
    let container = try! ModelContainer(for: Trip.self, configurations: config)
    container.mainContext.insert(Trip(name: "Preview", destination: "London",
        startDate: .now, endDate: .now + 86400))
    return TripListView().modelContainer(container)
}
```

## Common Mistakes

**1. `@Model` on struct** -- Use class. `@Model` requires reference semantics.

**2. `@Transient` without default** -- Always provide default: `@Transient var x: Bool = false`.

**3. Missing .modelContainer** -- `@Query` returns empty without a container on the view hierarchy.

**4. Passing model objects across actors:**
```swift
// WRONG: await handler.process(trip: trip)
// CORRECT: await handler.process(tripID: trip.persistentModelID)
```

**5. ModelContext on wrong actor:**
```swift
// WRONG: Task.detached { context.fetch(...) }
// CORRECT: Use @ModelActor for background work
```

**6. Unsupported #Predicate expressions:**
```swift
// WRONG: #Predicate<Trip> { $0.name.uppercased() == "PARIS" }
// CORRECT: #Predicate<Trip> { $0.name.localizedStandardContains("paris") }
```

**7. Flow control in #Predicate:**
```swift
// WRONG: #Predicate<Trip> { for tag in $0.tags { ... } }
// CORRECT: #Predicate<Trip> { $0.tags.contains { $0.name == "x" } }
```

**8. No save in `@ModelActor`** -- Always call `try modelContext.save()` explicitly.

**9. ObservableObject with `@Model`** -- Never use `ObservableObject`/`@Published`. `@Model` generates `Observable`. Use `@Query` in views.

**10. Non-optional relationship without default:**
```swift
// WRONG: var accommodation: LivingAccommodation  // crashes on reconstitution
// CORRECT: var accommodation: LivingAccommodation?
```

**11. Cascade without inverse** -- Specify `inverse:` for reliable cascade delete behavior.

**12. DispatchQueue for background data work:**
```swift
// WRONG: DispatchQueue.global().async { ModelContext(container).fetch(...) }
// CORRECT: @ModelActor actor Handler { func fetch() throws { ... } }
```

## Review Checklist

- [ ] Every `@Model` is a class with a designated initializer
- [ ] All `@Transient` properties have default values
- [ ] Relationships specify `deleteRule` and `inverse`
- [ ] `.modelContainer` attached at scene/root view level
- [ ] `@Query` used for reactive data display in SwiftUI (`sectionBy:` / `SectionedResults`, `ResultsObserver`, and `HistoryObserver` gated to iOS 27.0+ with iOS 26 fallbacks where needed)
- [ ] `@Attribute(.codable)` gated to iOS 27.0+ when storing opaque/external `Codable` types, with heavy detail blobs on large list entities kept in lazy relationships
- [ ] `#Predicate` uses only supported operators
- [ ] Background work uses `@ModelActor`
- [ ] `PersistentIdentifier` used across actor boundaries
- [ ] Schema changes have `VersionedSchema` + `SchemaMigrationPlan`
- [ ] Large data uses `@Attribute(.externalStorage)`
- [ ] CloudKit models avoid uniqueness, use optional relationships, avoid `.deny`, and do not blanket-optionalize scalars
- [ ] CloudKit sync has iCloud + CloudKit, Remote notifications, and production schema rollout checked
- [ ] Explicit `save()` in `@ModelActor` methods
- [ ] Previews use `ModelConfiguration(isStoredInMemoryOnly: true)`
- [ ] Views use the main context. Background model actors exchange IDs or Sendable snapshots with the UI.

## References

- [references/swiftdata-advanced.md](references/swiftdata-advanced.md) — custom data stores, history tracking, CloudKit, composite attributes, model inheritance, undo/redo, performance
- [references/swiftdata-queries.md](references/swiftdata-queries.md) — `@Query` variants, FetchDescriptor deep dive, sectioned queries, dynamic queries, background fetch
- [references/core-data-coexistence.md](references/core-data-coexistence.md) — Core Data + SwiftData coexistence and migration boundaries
- [references/predicate-pitfalls.md](references/predicate-pitfalls.md) — #Predicate runtime crashes, unsupported expressions, safe patterns
- [references/indexing.md](references/indexing.md) — #Index macro, compound indexes, when to index, migration
