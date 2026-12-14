# Staged Core Data Migration

Use `NSStagedMigrationManager` on iOS 17+ to sequence lightweight and custom
schema migrations. Use compiled model-version checksums, not model names, when
constructing stages and model references.

## Define the Stages

```swift
import CoreData

let checksumV1 = "<ModelV1 version checksum>"
let checksumV2 = "<ModelV2 version checksum>"
let checksumV3 = "<ModelV3 version checksum>"

let stage1to2 = NSLightweightMigrationStage([checksumV1, checksumV2])
stage1to2.label = "Add isFavorite property"

let modelV2 = NSManagedObjectModelReference(
    name: "ModelV2", in: Bundle.main, versionChecksum: checksumV2
)
let modelV3 = NSManagedObjectModelReference(
    name: "ModelV3", in: Bundle.main, versionChecksum: checksumV3
)
let stage2to3 = NSCustomMigrationStage(migratingFrom: modelV2, to: modelV3)
stage2to3.label = "Split name into firstName/lastName"
stage2to3.willMigrateHandler = { migrationManager, currentStage in
    guard let container = migrationManager.container else { return }
    let context = container.newBackgroundContext()
    try context.performAndWait {
        let request = NSFetchRequest<NSManagedObject>(entityName: "Person")
        for person in try context.fetch(request) {
            let fullName = person.value(forKey: "name") as? String ?? ""
            let parts = fullName.split(separator: " ", maxSplits: 1)
            person.setValue(String(parts.first ?? ""), forKey: "firstName")
            person.setValue(
                parts.count > 1 ? String(parts.last!) : "",
                forKey: "lastName"
            )
        }
        try context.save()
    }
}
```

## Configure the Store

```swift
let manager = NSStagedMigrationManager([stage1to2, stage2to3])
let description = NSPersistentStoreDescription()
description.setOption(
    manager,
    forKey: NSPersistentStoreStagedMigrationManagerOptionKey
)
container.persistentStoreDescriptions = [description]
container.loadPersistentStores { _, error in
    if let error { fatalError("Migration failed: \(error)") }
}
```

For systems below iOS 17, use lightweight migration
(`NSInferMappingModelAutomaticallyOption`) or mapping models.

## WAL Checkpointing and Launch Timeouts

Keep Core Data’s default SQLite settings. Avoid direct SQLite changes to a live Core Data store. When reviewing custom settings, distinguish two [SQLite pragmas](https://www.sqlite.org/pragma.html#pragma_wal_checkpoint).

- `wal_checkpoint=PASSIVE` makes one checkpoint attempt. Readers or writers can prevent it from processing every frame.
- `journal_size_limit` limits the WAL file retained when the log resets. A reader holding an older snapshot can let the active log grow past that limit.

Neither setting disables automatic checkpointing. In [Core Data Migration Incident Analysis](https://fatbobman.com/en/posts/core-data-migration-incident-analysis/), a backlog of several gigabytes stalled a synchronous migration during launch.

Store loading runs synchronously on the calling thread by default. Set `description.shouldAddStoreAsynchronously = true` before calling `loadPersistentStores`. Show a loading state until the store opens and handle errors before starting queries. Rehearse the migration with a representative copy of the previous store, including its sidecar files.

## References

- [NSStagedMigrationManager](https://sosumi.ai/documentation/coredata/nsstagedmigrationmanager)
- [NSPersistentStoreDescription.shouldAddStoreAsynchronously](https://sosumi.ai/documentation/coredata/nspersistentstoredescription/shouldaddstoreasynchronously)
- [NSSQLitePragmasOption](https://sosumi.ai/documentation/coredata/nssqlitepragmasoption)
