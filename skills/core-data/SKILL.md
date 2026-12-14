---
name: core-data
description: "Build and maintain Core Data stores. Use when modeling NSManagedObject relationships, isolating context work, driving NSFetchedResultsController, batching changes, merging persistent history across targets, or staging schema migrations. For sharing a store with SwiftData, also use swiftdata."
---

# Core Data

Build and maintain data persistence using Core Data for apps that have not
adopted SwiftData. Covers stack setup, concurrency, batch operations,
NSFetchedResultsController, persistent history tracking, staged migration,
and testing.

## Contents

- [Stack Setup](#stack-setup)
- [Concurrency and Threading](#concurrency-and-threading)
- [NSFetchedResultsController](#nsfetchedresultscontroller)
- [Batch Operations](#batch-operations)
- [Persistent History Tracking](#persistent-history-tracking)
- [Staged Migration](#staged-migration)
- [Composite Attributes](#composite-attributes)
- [Model Shape and SwiftUI Observation](#model-shape-and-swiftui-observation)
- [SwiftData Boundary](#swiftdata-boundary)
- [Testing](#testing)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Stack Setup

Load the store once and inject the resulting `NSPersistentContainer`.
Surface failures before exposing the UI that uses it. This continuation
requires one store description because the callback fires once per store.

Docs: [NSPersistentContainer](https://sosumi.ai/documentation/coredata/nspersistentcontainer)

```swift
import CoreData

@MainActor
func loadPersistentContainer(
    name: String,
    model: NSManagedObjectModel,
    storeURL: URL,
    trackHistory: Bool = false
) async throws -> NSPersistentContainer {
    let container = NSPersistentContainer(name: name, managedObjectModel: model)
    let description = NSPersistentStoreDescription(url: storeURL)
    description.shouldAddStoreAsynchronously = true
    if trackHistory {
        description.setOption(true as NSNumber, forKey: NSPersistentHistoryTrackingKey)
        description.setOption(true as NSNumber, forKey: NSPersistentStoreRemoteChangeNotificationPostOptionKey)
    }
    container.persistentStoreDescriptions = [description]

    try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, any Error>) in
        container.loadPersistentStores { @Sendable _, error in
            if let error {
                continuation.resume(throwing: error)
            } else {
                continuation.resume()
            }
        }
    }
    container.viewContext.automaticallyMergesChangesFromParent = true
    container.viewContext.mergePolicy = NSMergePolicy.mergeByPropertyObjectTrump
    return container
}
```

For CloudKit sync, use `NSPersistentCloudKitContainer`.

## Concurrency and Threading

`viewContext` runs on the main queue. Background contexts run on private
queues. Save new objects before handing their permanent IDs to another
context. Resolve each ID on the receiving context's queue.

Docs: [NSManagedObjectContext](https://sosumi.ai/documentation/coredata/nsmanagedobjectcontext)

```swift
import CoreData

enum PersistenceError: Error { case notFound }

nonisolated func updateTrip(
    id: NSManagedObjectID,
    newName: String,
    in container: NSPersistentContainer
) async throws {
    let context = container.newBackgroundContext()
    try await context.perform {
        guard let trip = try context.existingObject(with: id) as? CDTrip else {
            throw PersistenceError.notFound
        }
        trip.name = newName
        if context.hasChanges { try context.save() }
    }
}
```

### Swift Concurrency Integration

Keep `NSManagedObject` subclasses confined to their context. The async overload of `perform(_:)` requires iOS 15+.

The SDK marks `NSManagedObjectContext` with `NS_SWIFT_NONISOLATED NS_SWIFT_SENDABLE`.
[Passing a context between actors](https://fatbobman.com/en/posts/sendable-nsmanagedobjectcontext/)
can compile under Swift 6. Keep each context on its queue. Use `perform(_:)`
or `performAndWait(_:)` for its work and pass `NSManagedObjectID` across
isolation boundaries.

## NSFetchedResultsController

Efficiently drives `UITableView` / `UICollectionView` from a Core Data fetch
request, with built-in change tracking and optional caching.

Docs: [NSFetchedResultsController](https://sosumi.ai/documentation/coredata/nsfetchedresultscontroller)

```swift
import CoreData
import UIKit

final class TripsViewController: UITableViewController, @MainActor NSFetchedResultsControllerDelegate {
    private let viewContext: NSManagedObjectContext
    private var dataSource: UITableViewDiffableDataSource<String, NSManagedObjectID>?
    private lazy var fetchedResultsController: NSFetchedResultsController<CDTrip> = {
        let request: NSFetchRequest<CDTrip> = CDTrip.fetchRequest()
        request.sortDescriptors = [
            NSSortDescriptor(keyPath: \CDTrip.startDate, ascending: false)
        ]
        request.fetchBatchSize = 20

        let controller = NSFetchedResultsController(
            fetchRequest: request,
            managedObjectContext: viewContext,
            sectionNameKeyPath: nil,
            cacheName: nil
        )
        controller.delegate = self
        return controller
    }()

    init(viewContext: NSManagedObjectContext) {
        precondition(viewContext.concurrencyType == .mainQueueConcurrencyType)
        self.viewContext = viewContext
        super.init(style: .plain)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { return nil }

    override func viewDidLoad() {
        super.viewDidLoad()
        tableView.register(UITableViewCell.self, forCellReuseIdentifier: "TripCell")

        let viewContext = self.viewContext
        dataSource = UITableViewDiffableDataSource<String, NSManagedObjectID>(
            tableView: tableView
        ) { tableView, indexPath, objectID in
            let cell = tableView.dequeueReusableCell(withIdentifier: "TripCell", for: indexPath)
            var content = cell.defaultContentConfiguration()
            do {
                if let trip = try viewContext.existingObject(with: objectID) as? CDTrip {
                    content.text = trip.name
                }
            } catch {
                content.secondaryText = error.localizedDescription
            }
            cell.contentConfiguration = content
            return cell
        }

        do {
            try fetchedResultsController.performFetch()
        } catch {
            var unavailable = UIContentUnavailableConfiguration.empty()
            unavailable.text = "Unable to Load Trips"
            unavailable.secondaryText = error.localizedDescription
            contentUnavailableConfiguration = unavailable
        }
    }

    func controller(
        _ controller: NSFetchedResultsController<any NSFetchRequestResult>,
        didChangeContentWith snapshot: NSDiffableDataSourceSnapshotReference
    ) {
        contentUnavailableConfiguration = nil
        guard let dataSource else { return }
        var changes = snapshot as NSDiffableDataSourceSnapshot<String, NSManagedObjectID>
        let visible = (tableView.indexPathsForVisibleRows ?? []).compactMap {
            dataSource.itemIdentifier(for: $0)
        }
        changes.reconfigureItems(visible.filter { changes.indexOfItem($0) != nil })
        dataSource.apply(changes, animatingDifferences: viewIfLoaded?.window != nil)
    }
}
```

**Key points:**
- Confine the fetched results controller and its context to the main queue.
- Reconfigure visible IDs that remain in the snapshot so a changed name
  appears even when the object's position stays the same.
- The fetch request **must** have at least one sort descriptor.
- Call `deleteCache(withName:)` before changing the fetch request predicate or
  sort descriptors, or set `cacheName` to `nil`.
- The diffable snapshot delegate method (`didChangeContentWith:`) is available
  iOS 13+ and is preferred over the older per-change callbacks.
- After a context `reset()`, call `performFetch()` again.

## Batch Operations

Batch requests run at the SQL level and bypass context change tracking, so merge returned object IDs into live contexts or consume persistent history.

### NSBatchInsertRequest (iOS 13+)

Docs: [NSBatchInsertRequest](https://sosumi.ai/documentation/coredata/nsbatchinsertrequest)

Pass `Sendable` values into `context.perform`. Build dictionaries there or
use `dictionaryHandler` or `managedObjectHandler`. Request `.objectIDs`
and merge the IDs under `NSInsertedObjectsKey` on the receiving queue.

### NSBatchDeleteRequest (iOS 9+)

Docs: [NSBatchDeleteRequest](https://sosumi.ai/documentation/coredata/nsbatchdeleterequest)

```swift
import CoreData

enum BatchError: Error { case missingObjectIDs }

nonisolated func deleteOldTrips(before cutoff: Date, in container: NSPersistentContainer) async throws {
    let context = container.newBackgroundContext()
    let deletedIDs: [NSManagedObjectID] = try await context.perform {
        let fetch = NSFetchRequest<any NSFetchRequestResult>(entityName: "CDTrip")
        fetch.predicate = NSPredicate(format: "endDate < %@", cutoff as NSDate)
        let request = NSBatchDeleteRequest(fetchRequest: fetch)
        request.resultType = .resultTypeObjectIDs
        guard let result = try context.execute(request) as? NSBatchDeleteResult,
              let ids = result.result as? [NSManagedObjectID] else {
            throw BatchError.missingObjectIDs
        }
        return ids
    }
    guard !deletedIDs.isEmpty else { return }
    let viewContext = container.viewContext
    await viewContext.perform {
        NSManagedObjectContext.mergeChanges(
            fromRemoteContextSave: [NSDeletedObjectsKey: deletedIDs],
            into: [viewContext]
        )
    }
}
```

### NSBatchUpdateRequest (iOS 8+)

Build `propertiesToUpdate` inside `context.perform` from `Sendable`
inputs. Request `.updatedObjectIDsResultType` and merge the IDs under
`NSUpdatedObjectsKey` on the receiving queue.

Always merge batch changes into relevant contexts. Batch deletes bypass
model validation and are incompatible with the Deny delete rule.

Check the predicate and expected count before deleting. Merge, refetch
and verify the outcome. If the merge or result decoding fails, the store
may already have changed. Restore the fixture or prove that retrying is safe.

## Persistent History Tracking

Track store-level changes across targets (app, extensions, widgets) and
processes. Follow these steps.

Docs: [NSPersistentHistoryChangeRequest](https://sosumi.ai/documentation/coredata/nspersistenthistorychangerequest)

1. Enable persistent history and remote-change notifications before loading the
   store.
2. Observe changes and fetch transactions after the target's durable token.
3. Merge transaction changes into live contexts, then persist the new
   token.
4. Purge only history that every relevant consumer has processed.

Load [persistent-history.md](references/persistent-history.md) when implementing
the store options, observer, token persistence, merge loop, or purge policy. On iOS 27.0+, Core Data also exposes typed `NotificationCenter.MessageIdentifier` messages (`NSPersistentStoreCoordinator.RemoteChangeMessage`, `StoresDidChangeMessage`, `NSPersistentCloudKitContainer.EventChangedMessage`, and `NSManagedObjectContext` save/change messages). Keep `Notification.Name` observers for iOS 26 and earlier.

## Staged Migration

`NSStagedMigrationManager` (iOS 17+) sequences schema migrations through
ordered lightweight or custom stages. Stage inputs use compiled model-version
checksums, not model names. Apps supporting systems below iOS 17 need the
lightweight migration or mapping-model path.

Docs: [NSStagedMigrationManager](https://sosumi.ai/documentation/coredata/nsstagedmigrationmanager)

Load [staged-migration.md](references/staged-migration.md) for ordered stages,
model references, custom handlers and store configuration. Keep Core Data’s
default SQLite settings. A large write-ahead log (WAL) can stall a synchronous
launch migration. Set `shouldAddStoreAsynchronously` before loading a large
store and wait for successful loading before exposing its data. See
[Core Data Migration Incident Analysis](https://fatbobman.com/en/posts/core-data-migration-incident-analysis/).

## Composite Attributes

iOS 17+ composite attributes group nested sub-attributes on an entity as one logical unit in the model editor.

Docs: [NSCompositeAttributeDescription](https://sosumi.ai/documentation/coredata/nscompositeattributedescription)

Composite attributes map to `Codable` structs in SwiftData coexistence
scenarios.

## Model Shape and SwiftUI Observation

- Keep boxed values such as `NSNumber?`, raw enum values and bitmasks in private or internal `@NSManaged` properties. Expose typed computed properties such as `Double?` and use the stored keys in predicates.
- On the context queue, validate inputs before a throwing convenience initializer delegates to `self.init(context: context)`. This initializer inserts the object and requires a subclass mapped to one entity. If you deliberately use `insertInto: nil`, call `context.insert(_:)` before assigning relationships or saving. See [Building Type-Safe, High-Performance SwiftData / Core Data Models](https://fatbobman.com/en/posts/building-typesafe-highperformance-swiftdata-core-data-models/).
- Drive SwiftUI lists from `@FetchRequest` / `NSFetchedResultsController` or explicit value snapshots instead of expecting `@Observable`-style tracking on raw managed objects, because unlike SwiftData `@Model`, `NSManagedObject` does not provide built-in Swift `Observation` property-level tracking for SwiftUI views ([Core Data + Observation](https://fatbobman.com/en/posts/core-data-observation-freer-mental-model/)).

## SwiftData Boundary

Use the `swiftdata` skill for Core Data + SwiftData coexistence or migration and preserve these boundaries at handoff.

- Point SwiftData at the existing store URL when sharing or migrating a Core Data store.
- Keep entity names, property names, types, and schema compatible with `@Model` classes.
- Map renamed properties with `@Attribute(originalName:)`.

## Testing

### In-Memory Store for Tests

```swift
import CoreData
import Testing

enum CoreDataTestError: Error {
    case modelNotFound(String)
    case modelLoadFailed(URL)
}

func loadManagedObjectModel(
    named name: String,
    in bundle: Bundle
) throws -> NSManagedObjectModel {
    guard let url = bundle.url(forResource: name, withExtension: "momd") else {
        throw CoreDataTestError.modelNotFound(name)
    }
    guard let model = NSManagedObjectModel(contentsOf: url) else {
        throw CoreDataTestError.modelLoadFailed(url)
    }
    return model
}

struct CoreDataTestStore {
    let model: NSManagedObjectModel

    func makeContainer(name: String = "MyAppModel") throws -> NSPersistentContainer {
        let container = NSPersistentContainer(name: name, managedObjectModel: model)
        let description = NSPersistentStoreDescription()
        description.type = NSInMemoryStoreType
        description.shouldAddStoreAsynchronously = false
        container.persistentStoreDescriptions = [description]

        var loadError: (any Error)?
        container.loadPersistentStores { _, error in
            loadError = error
        }
        if let loadError { throw loadError }
        return container
    }
}

struct CoreDataTests {
    @Test func createAndFetchTrip() throws {
        let model = try loadManagedObjectModel(
            named: "MyAppModel",
            in: Bundle(for: CDTrip.self)
        )
        let store = CoreDataTestStore(model: model)
        let container = try store.makeContainer()
        let context = container.viewContext

        try context.performAndWait {
            let trip = CDTrip(context: context)
            trip.name = "Test Trip"
            trip.startDate = Date(timeIntervalSinceReferenceDate: 0)
            try context.save()

            let request: NSFetchRequest<CDTrip> = CDTrip.fetchRequest()
            let trips = try context.fetch(request)
            #expect(trips.count == 1)
            #expect(trips.first?.name == "Test Trip")
        }
    }
}
```

**Tips:**
- Share the `NSManagedObjectModel` instance across tests to avoid "duplicate
  entity" warnings.
- Load the model from the bundle containing the compiled `.momd` and inject it into `CoreDataTestStore`.

## Common Mistakes

| Mistake | Fix |
|---------|-----|
| Passing `NSManagedObject` across threads | Pass `objectID` and re-fetch on the target queue |
| Forgetting to merge batch results | Merge returned IDs with `mergeChanges(fromRemoteContextSave:into:)` |
| Saving without checking `hasChanges` | Guard with `context.hasChanges` |
| Using deprecated confinement concurrency type | Use `.privateQueueConcurrencyType` or `.mainQueueConcurrencyType` |
| Assuming local edits always win | Choose a merge policy for the conflict behavior you need |
| Changing a cached `NSFetchedResultsController` request | Call `deleteCache(withName:)` first or use `cacheName: nil` |
| Using a batch delete with a Deny rule | Delete through the context and handle validation errors |
| Marking `NSManagedObject` `@unchecked Sendable` | Pass `NSManagedObjectID` across isolation boundaries |
| Calling an `NS_SWIFT_SENDABLE` context off-queue | Wrap work in `perform` or `performAndWait` and pass `objectID` |
| Treating `journal_size_limit` as a live WAL cap | It applies on reset. Keep default SQLite settings and test large migrations |
| Pointing SwiftData at a new store in coexistence | Reuse the existing store URL and compatible schema |

## Review Checklist

- [ ] Load the store asynchronously, handle failure and inject the ready container
- [ ] `viewContext` configured on main (`automaticallyMergesChangesFromParent`, `mergePolicy`) and writes on background contexts
- [ ] Off-queue context work uses `perform(_:)` or `performAndWait(_:)`, even when Swift 6 accepts passing a context across actors
- [ ] `NSManagedObjectID` crosses thread and actor boundaries
- [ ] Batch results merged into live contexts via object IDs or persistent history
- [ ] `NSFetchedResultsController` requests specify sort descriptors
- [ ] Persistent history enabled with per-target tokens for multi-target stores
- [ ] SwiftData handoff preserves store URL, schema, names, and `@Attribute(originalName:)`
- [ ] Tests use in-memory stores with a shared `NSManagedObjectModel`
- [ ] Slow migrations run off main and data access waits for store loading

## References

- [Merge extension changes, advance history tokens and purge transactions](references/persistent-history.md)
- [Choose migration stages and diagnose launch timeouts](references/staged-migration.md)
- Apple docs: [Core Data](https://sosumi.ai/documentation/coredata) | [NSPersistentContainer](https://sosumi.ai/documentation/coredata/nspersistentcontainer) | [NSFetchedResultsController](https://sosumi.ai/documentation/coredata/nsfetchedresultscontroller) | [NSStagedMigrationManager](https://sosumi.ai/documentation/coredata/nsstagedmigrationmanager)
