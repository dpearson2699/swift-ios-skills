# Persistent History Across Targets

Use persistent history when an app, extension, widget, or other process writes
the same store and each consumer must merge transactions it has not processed.

## Contents

- [Enable History Tracking](#enable-history-tracking)
- [Observe, Fetch, Merge, and Purge](#observe-fetch-merge-and-purge)
- [Checkpoint Recovery](#checkpoint-recovery)
- [Safe Purging](#safe-purging)
- [References](#references)

## Enable History Tracking

Pass `trackHistory: true` to the store factory in [Stack Setup](../SKILL.md#stack-setup)
in each writing target. Configure `NSPersistentHistoryTrackingKey` and
`NSPersistentStoreRemoteChangeNotificationPostOptionKey` **before** loading
the same shared SQLite store. Keep a separate checkpoint for each consumer
and store.

## Observe, Fetch, Merge, and Purge

Use one consumer per store and target. Pass the URL of the loaded store.
Start `observeRemoteChanges()` in a task owned by the feature. It registers
before reading the backlog. Notifications are wake-ups, so coalescing them
cannot drop transactions. On iOS 27 the typed `.remoteChange` observer
filters by store URL. The iOS 26 path uses `.NSPersistentStoreRemoteChange`
and `NSPersistentStoreURLKey`.

Pass `NotificationCenter.default` to receive store events. The observer
lives until task cancellation or an error. Wait for the task
to finish before restarting it. Report failures and retry from the last
durable token. The token store must distinguish absence from read errors
and replace its archive atomically.

```swift
import CoreData
import Foundation

protocol PersistentHistoryTokenStore: Sendable {
    nonisolated func loadToken() throws -> NSPersistentHistoryToken?
    nonisolated func saveToken(_ token: NSPersistentHistoryToken) throws
}

enum HistoryError: Error {
    case alreadyObserving, missingStore, unexpectedResult, incompleteChanges
}

actor PersistentHistoryConsumer {
    private struct TransactionBatch: Sendable {
        let objectIDsByKey: [String: [NSManagedObjectID]]
        let token: NSPersistentHistoryToken
    }

    private let container: NSPersistentContainer
    private let storeURL: URL
    private let tokenStore: any PersistentHistoryTokenStore
    private let notificationCenter: NotificationCenter
    private var lastToken: NSPersistentHistoryToken?
    private var isObserving = false

    init(
        container: NSPersistentContainer,
        storeURL: URL,
        tokenStore: any PersistentHistoryTokenStore,
        notificationCenter: NotificationCenter
    ) {
        self.container = container
        self.storeURL = storeURL
        self.tokenStore = tokenStore
        self.notificationCenter = notificationCenter
    }

    func observeRemoteChanges() async throws {
        try Task.checkCancellation()
        guard !isObserving else { throw HistoryError.alreadyObserving }
        isObserving = true
        defer { isObserving = false }

        let coordinator = container.persistentStoreCoordinator
        let targetStoreURL = storeURL
        let (signals, continuation) = AsyncStream<Void>.makeStream(
            bufferingPolicy: .bufferingNewest(1)
        )
        let typed: NotificationCenter.ObservationToken?
        let legacy: (any NSObjectProtocol)?
        if #available(iOS 27.0, macOS 27.0, *) {
            typed = notificationCenter.addObserver(
                of: coordinator,
                for: .remoteChange
            ) { message in
                if message.storeURL == targetStoreURL {
                    continuation.yield(())
                }
            }
            legacy = nil
        } else {
            typed = nil
            legacy = notificationCenter.addObserver(
                forName: .NSPersistentStoreRemoteChange,
                object: coordinator,
                queue: nil
            ) { notification in
                if notification.userInfo?[NSPersistentStoreURLKey] as? URL == targetStoreURL {
                    continuation.yield(())
                }
            }
        }
        defer {
            if let typed { notificationCenter.removeObserver(typed) }
            if let legacy { notificationCenter.removeObserver(legacy) }
            continuation.finish()
        }

        lastToken = try tokenStore.loadToken()
        continuation.yield(())
        for await _ in signals {
            try Task.checkCancellation()
            try await consumePendingHistory()
        }
    }

    private func consumePendingHistory() async throws {
        let afterToken = lastToken
        let targetStoreURL = storeURL
        let backgroundContext = container.newBackgroundContext()
        let batches: [TransactionBatch] = try await backgroundContext.perform {
            guard let store = backgroundContext.persistentStoreCoordinator?
                .persistentStore(for: targetStoreURL) else {
                throw HistoryError.missingStore
            }
            let request = NSPersistentHistoryChangeRequest.fetchHistory(after: afterToken)
            request.affectedStores = [store]
            request.resultType = .transactionsAndChanges
            guard let result = try backgroundContext.execute(request) as? NSPersistentHistoryResult,
                  let transactions = result.result as? [NSPersistentHistoryTransaction] else {
                throw HistoryError.unexpectedResult
            }

            return try transactions.map { transaction in
                guard let changes = transaction.changes else {
                    throw HistoryError.incompleteChanges
                }
                var ids: [String: [NSManagedObjectID]] = [:]
                for change in changes {
                    let key: String
                    switch change.changeType {
                    case .insert: key = NSInsertedObjectsKey
                    case .update: key = NSUpdatedObjectsKey
                    case .delete: key = NSDeletedObjectsKey
                    @unknown default: throw HistoryError.incompleteChanges
                    }
                    ids[key, default: []].append(change.changedObjectID)
                }
                return TransactionBatch(objectIDsByKey: ids, token: transaction.token)
            }
        }

        try Task.checkCancellation()
        guard let latestToken = batches.last?.token else { return }
        let viewContext = container.viewContext
        await viewContext.perform {
            for batch in batches where !batch.objectIDsByKey.isEmpty {
                NSManagedObjectContext.mergeChanges(
                    fromRemoteContextSave: batch.objectIDsByKey,
                    into: [viewContext]
                )
            }
        }
        try Task.checkCancellation()
        try tokenStore.saveToken(latestToken)
        lastToken = latestToken
    }
}
```

## Checkpoint Recovery

On the background queue, extract only object IDs and tokens. Merge each
transaction on the receiving context's queue before saving the last token.
Encode tokens with
`NSKeyedArchiver.archivedData(withRootObject:requiringSecureCoding:)`
using secure coding and restore with
`NSKeyedUnarchiver.unarchivedObject(ofClass:from:)`. A failed write or
cancellation can replay changes. Keep any extra side effects idempotent.

If the archive is corrupt or Core Data reports
`NSPersistentHistoryTokenExpiredError`, rebuild just that consumer.
Resolve pending edits and capture a baseline with
`currentPersistentHistoryToken(fromStores:)` **before** rebuilding the
view from a fresh store fetch. Save that baseline only after the rebuild
succeeds. Restart observation to catch writes made during recovery.
If no baseline is available, retry recovery without advancing the token.

## Safe Purging

Purge only after every relevant consumer for the store has persisted a token at
or beyond `safeCutoff`. Each target advances independently, so one target's
latest token can still be ahead of a widget or extension.

```swift
import CoreData
import Foundation

nonisolated func purgeHistory(
    before safeCutoff: NSPersistentHistoryToken,
    in container: NSPersistentContainer,
    storeURL: URL
) async throws {
    let backgroundContext = container.newBackgroundContext()
    try await backgroundContext.perform {
        guard let store = backgroundContext.persistentStoreCoordinator?
            .persistentStore(for: storeURL) else {
            throw HistoryError.missingStore
        }
        let purge = NSPersistentHistoryChangeRequest.deleteHistory(before: safeCutoff)
        purge.affectedStores = [store]
        try backgroundContext.execute(purge)
    }
}
```

## References

- [Consuming relevant store changes](https://sosumi.ai/documentation/coredata/consuming-relevant-store-changes)
- [NSPersistentStoreCoordinator.RemoteChangeMessage](https://sosumi.ai/documentation/coredata/nspersistentstorecoordinator/remotechangemessage)
- [NSPersistentHistoryChange](https://sosumi.ai/documentation/coredata/nspersistenthistorychange)
- [Merging object IDs into receiving contexts](https://sosumi.ai/documentation/coredata/nsmanagedobjectcontext/mergechanges(fromremotecontextsave:into:))
- [Capturing the current history token](https://sosumi.ai/documentation/coredata/nspersistentstorecoordinator/currentpersistenthistorytoken(fromstores:))
- [NSPersistentHistoryChangeRequest](https://sosumi.ai/documentation/coredata/nspersistenthistorychangerequest)
