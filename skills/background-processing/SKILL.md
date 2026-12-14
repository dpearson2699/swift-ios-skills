---
name: background-processing
description: "Run background work with BGTaskScheduler. Use when scheduling refresh or processing tasks, continuing a user-initiated export, adopting iOS 27 async submission or background inference, coordinating background transfers and silent pushes, handling expiration, or debugging launches."
---

# Background Processing

Register, schedule, and execute background work on iOS using the BackgroundTasks
framework, background URLSession, and background push notifications.

## Contents

- [Info.plist Configuration](#infoplist-configuration)
- [BGTaskScheduler Registration](#bgtaskscheduler-registration)
- [BGAppRefreshTask Patterns](#bgapprefreshtask-patterns)
- [BGProcessingTask Patterns](#bgprocessingtask-patterns)
- [BGContinuedProcessingTask (iOS 26+)](#bgcontinuedprocessingtask-ios-26)
- [Background URLSession Downloads](#background-urlsession-downloads)
- [Background Push Triggers](#background-push-triggers)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Info.plist Configuration

Declare exact refresh and processing identifiers in `BGTaskSchedulerPermittedIdentifiers`.
For continued jobs declare the permitted wildcard prefix. A missing or mismatched
identifier can cause registration to fail or submission to throw `.notPermitted`.

```xml
<key>BGTaskSchedulerPermittedIdentifiers</key>
<array>
    <string>com.example.app.refresh</string>
    <string>com.example.app.db-cleanup</string>
    <string>com.example.app.export.*</string>
</array>
```

Also enable the required `UIBackgroundModes`:

```xml
<key>UIBackgroundModes</key>
<array>
    <string>fetch</string>       <!-- Required for BGAppRefreshTask -->
    <string>processing</string>  <!-- Required for BGProcessingTask -->
</array>
```

In Xcode: target > Signing & Capabilities > Background Modes > enable "Background fetch" and "Background processing".

## BGTaskScheduler Registration

Register refresh and processing handlers once before launch finishes,
in SwiftUI `App.init()` or UIKit `application(_:didFinishLaunchingWithOptions:)`.
A view’s `.task` is too late. A duplicate registration terminates the app.
Continued processing is exempt from launch-time registration.

Choose `using: .main` and register from `@MainActor` so each non-`Sendable` `BGTask` stays on that actor. Use it only for coordination and progress. Run expensive work on a separate worker with transferable inputs.
Check each registration result. Diagnose a false result against the plist
and avoid retrying identifiers already registered.

```swift
import BackgroundTasks
import Foundation

@MainActor
func registerScheduledTasks(
    refresh: @escaping @MainActor (BGTask) -> Void,
    cleanup: @escaping @MainActor (BGTask) -> Void
) throws {
    let scheduler = BGTaskScheduler.shared
    guard scheduler.register(forTaskWithIdentifier: "com.example.app.refresh",
                             using: .main, launchHandler: { refresh($0) }),
          scheduler.register(forTaskWithIdentifier: "com.example.app.db-cleanup",
                             using: .main, launchHandler: { cleanup($0) }) else {
        throw BGTaskScheduler.Error(.notPermitted)
    }
}
```

## BGAppRefreshTask Patterns

Submit requests off the main thread. The async iOS 27 API surfaces all
submission errors. Use the synchronous call on iOS 26. Keep refresh work
short. `earliestBeginDate` sets a lower bound and the system chooses when to run.

```swift
@concurrent
func submitBackgroundRequest(_ request: sending BGTaskRequest) async throws {
    if #available(iOS 27.0, *) {
        try await BGTaskScheduler.shared.submitTaskRequest(request)
    } else {
        try BGTaskScheduler.shared.submit(request)
    }
}

@MainActor
func runBackgroundTask<T: BGTask>(
    _ task: T,
    operation: @escaping @MainActor (T) async throws -> Void,
    cleanupOnFailure: @escaping @Sendable () async -> Void = {}
) {
    let work = Task { @MainActor in
        do {
            try Task.checkCancellation()
            try await operation(task)
            try Task.checkCancellation()
            task.setTaskCompleted(success: true)
        } catch {
            await cleanupOnFailure()
            task.setTaskCompleted(success: false)
        }
    }
    task.expirationHandler = { @Sendable in work.cancel() }
}

nonisolated func scheduleAppRefresh(earliest: Date) async throws {
    let request = BGAppRefreshTaskRequest(identifier: "com.example.app.refresh")
    request.earliestBeginDate = earliest
    try await submitBackgroundRequest(request)
}
```

Install the expiration handler synchronously before returning from the launch handler. The new task runs on the same actor, so it cannot start before that assignment. The `@Sendable` handler can cancel from any queue. Only the task calls `setTaskCompleted(success:)`.

Submit the first request when the feature needs updates. In the registered
`refresh` handler, call `runBackgroundTask` and schedule the next refresh
inside the operation before fetching. Handle rescheduling errors separately
so a rejected future request does not prevent the current refresh. Cancellation
must reach the network request or loop. Keep cleanup short and safe even
when the calling task is already cancelled.

## BGProcessingTask Patterns

Use a processing task for deferrable maintenance. Request network or power
only when needed. Run the registered `cleanup` operation through the same
`runBackgroundTask` helper. Save a checkpoint after each completed batch.

```swift
nonisolated func scheduleProcessingTask(earliest: Date) async throws {
    let request = BGProcessingTaskRequest(identifier: "com.example.app.db-cleanup")
    request.requiresNetworkConnectivity = false
    request.requiresExternalPower = true
    request.earliestBeginDate = earliest
    try await submitBackgroundRequest(request)
}
```

Load [background task patterns](references/background-task-patterns.md#advanced-bgprocessingtask-patterns)
for conditional requests and resumable migrations.

## BGContinuedProcessingTask (iOS 26+)

Start a continued task in response to a foreground user action. Register one
concrete identifier per job under the declared wildcard, then submit that
same identifier. `.queue` waits for capacity and `.fail` rejects an ineligible
immediate start. The system ignores `earliestBeginDate` for these jobs.

```swift
@MainActor
func startContinuedExport(
    items: [URL],
    exportItem: @escaping @Sendable (URL) async throws -> Void,
    cleanupPartialExport: @escaping @Sendable () async -> Void
) async throws {
    let jobIdentifier = "com.example.app.export.\(UUID().uuidString)"
    let registered = BGTaskScheduler.shared.register(
        forTaskWithIdentifier: jobIdentifier,
        using: .main
    ) { task in
        guard let continuedTask = task as? BGContinuedProcessingTask else {
            task.setTaskCompleted(success: false)
            return
        }

        runBackgroundTask(continuedTask, operation: { continuedTask in
            continuedTask.progress.totalUnitCount = Int64(items.count)
            for (index, item) in items.enumerated() {
                try Task.checkCancellation()
                try await exportItem(item)
                continuedTask.progress.completedUnitCount = Int64(index + 1)
                continuedTask.updateTitle(
                    "Exporting Photos",
                    subtitle: "\(index + 1) of \(items.count) complete"
                )
            }
        }, cleanupOnFailure: cleanupPartialExport)
    }

    guard registered else {
        throw BGTaskScheduler.Error(.notPermitted)
    }

    let request = BGContinuedProcessingTaskRequest(
        identifier: jobIdentifier,
        title: "Exporting Photos",
        subtitle: "Preparing \(items.count) items"
    )
    request.strategy = .queue
    try await submitBackgroundRequest(request)
}
```

Progress appears in the system’s Live Activity. Update `progress` and
`updateTitle(_:subtitle:)` as work advances. User cancellation and system
expiration both reach the expiration handler. Use the same cleanup path.

- For GPU work, enable Background GPU Access
  (`com.apple.developer.background-tasks.continued-processing.gpu`).
  Check `BGTaskScheduler.supportedResources.contains(.gpu)` before setting
  `request.requiredResources = .gpu`. If unsupported, offer a CPU path or
  keep the work in the foreground.
- On iOS 27+, any background Neural Engine use through Core AI, Core ML
  or MPSGraph requires `com.apple.developer.background-tasks.continued-processing.inference`,
  even outside a continued task. It is an entitlement. The iOS 27.2 SDK
  has no `.inference` or `.neuralEngine` task resource.

## Background URLSession Downloads

Use a [background session](https://sosumi.ai/documentation/foundation/downloading-files-in-the-background)
for HTTP uploads and downloads that can continue during suspension or
system termination. A user force-quit cancels outstanding transfers.
Keep one app-owned coordinator per stable identifier. The session retains
its delegate until invalidation.

Choose a unique local filename before starting a task. Treat
`taskDescription` as a lookup hint. Persist task IDs and destinations in
app storage if recovery after relaunch is required. This example reports
a missing name or existing file as an error. Move the temporary file
before returning from the download callback.

```swift
import Foundation
import UIKit

@MainActor
final class BackgroundDownloadCoordinator: NSObject {
    nonisolated let sessionIdentifier: String
    private nonisolated let destinationDirectory: URL
    private nonisolated let onResult: @MainActor (Int, Result<URL, any Error>) -> Void
    private var completionHandlers: [() -> Void] = []

    private lazy var session: URLSession = {
        let config = URLSessionConfiguration.background(withIdentifier: sessionIdentifier)
        config.isDiscretionary = true
        config.sessionSendsLaunchEvents = true
        return URLSession(configuration: config, delegate: self, delegateQueue: nil)
    }()

    init(
        identifier: String,
        destinationDirectory: URL,
        onResult: @escaping @MainActor (Int, Result<URL, any Error>) -> Void
    ) {
        self.sessionIdentifier = identifier
        self.destinationDirectory = destinationDirectory
        self.onResult = onResult
        super.init()
    }

    @discardableResult
    func startDownload(
        from url: URL,
        filename: String,
        earliestBeginDate: Date? = nil
    ) throws -> URLSessionDownloadTask {
        guard Self.isValidFilename(filename) else { throw URLError(.badURL) }
        let task = session.downloadTask(with: url)
        task.taskDescription = filename
        task.earliestBeginDate = earliestBeginDate
        task.resume()
        return task
    }

    func handleBackgroundSessionEvents(
        identifier: String,
        completionHandler: @escaping () -> Void
    ) -> Bool {
        guard identifier == sessionIdentifier else { return false }
        completionHandlers.append(completionHandler)
        _ = session
        return true
    }

    private func finishBackgroundEvents() {
        let handlers = completionHandlers
        completionHandlers.removeAll()
        for handler in handlers { handler() }
    }

    private nonisolated static func isValidFilename(_ name: String) -> Bool {
        !name.isEmpty && name != "." && name != ".."
            && !name.contains("/") && !name.utf8.contains(0)
    }
}

extension BackgroundDownloadCoordinator: URLSessionDownloadDelegate {
    nonisolated func urlSession(
        _ session: URLSession,
        downloadTask: URLSessionDownloadTask,
        didFinishDownloadingTo location: URL
    ) {
        let taskID = downloadTask.taskIdentifier
        let result: Result<URL, any Error>
        do {
            guard let response = downloadTask.response as? HTTPURLResponse,
                  (200..<300).contains(response.statusCode) else {
                throw URLError(.badServerResponse)
            }
            guard let filename = downloadTask.taskDescription,
                  Self.isValidFilename(filename) else {
                throw URLError(.cannotCreateFile)
            }
            let destination = destinationDirectory.appending(component: filename, directoryHint: .notDirectory)
            try FileManager().moveItem(at: location, to: destination)
            result = .success(destination)
        } catch {
            result = .failure(error)
        }

        let report = onResult
        DispatchQueue.main.async {
            report(taskID, result)
        }
    }

    nonisolated func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        didCompleteWithError error: (any Error)?
    ) {
        guard let error else { return }
        let taskID = task.taskIdentifier
        let report = onResult
        DispatchQueue.main.async {
            report(taskID, .failure(error))
        }
    }

    nonisolated func urlSessionDidFinishEvents(forBackgroundURLSession session: URLSession) {
        guard session.configuration.identifier == sessionIdentifier else { return }
        DispatchQueue.main.async { [self] in
            finishBackgroundEvents()
        }
    }
}
```

Store the system completion handler before reconnecting its session.
The default delegate queue is serial. Enqueue results and the finish
callback on the main queue in that order. Invoke each handler once
after the app has processed the events. Route other identifiers to
their owners if the app uses more than one session.

```swift
import SwiftUI
import UIKit

@MainActor
final class AppDelegate: NSObject, UIApplicationDelegate {
    private(set) var downloads: BackgroundDownloadCoordinator?
    private(set) var results: [Int: Result<URL, any Error>] = [:]

    func configureDownloads(destinationDirectory: URL) -> BackgroundDownloadCoordinator {
        if let downloads { return downloads }
        let coordinator = BackgroundDownloadCoordinator(
            identifier: "com.example.app.background-download",
            destinationDirectory: destinationDirectory,
            onResult: { [weak self] taskID, result in
                self?.results[taskID] = result
            }
        )
        downloads = coordinator
        return coordinator
    }

    func application(
        _ application: UIApplication,
        didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]? = nil
    ) -> Bool {
        _ = configureDownloads(destinationDirectory: .documentsDirectory)
        return true
    }

    func application(
        _ application: UIApplication,
        handleEventsForBackgroundURLSession identifier: String,
        completionHandler: @escaping () -> Void
    ) {
        let handled = downloads?.handleBackgroundSessionEvents(
            identifier: identifier,
            completionHandler: completionHandler
        ) ?? false
        if !handled { completionHandler() }
    }
}

struct DownloadApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) private var appDelegate

    var body: some Scene {
        WindowGroup { EmptyView() }
    }
}
```
## Background Push Triggers

Silent push notifications wake your app briefly to fetch new content. Set
`content-available: 1` in the push payload.

```json
{ "aps": { "content-available": 1 }, "custom-data": "new-messages" }
```

Send the APNs request with `apns-push-type: background` and
`apns-priority: 5`. Background push delivery is low priority and not
guaranteed; keep sends infrequent, generally no more than two or three per
hour.

Handle in AppDelegate:

```swift
func application(
    _ application: UIApplication,
    didReceiveRemoteNotification userInfo: [AnyHashable: Any],
    fetchCompletionHandler completionHandler:
        @escaping (UIBackgroundFetchResult) -> Void
) {
    Task {
        do {
            let hasNew = try await MessageStore.shared.fetchNewMessages()
            completionHandler(hasNew ? .newData : .noData)
        } catch {
            completionHandler(.failed)
        }
    }
}
```

Enable "Remote notifications" in Background Modes and register:

```swift
UIApplication.shared.registerForRemoteNotifications()
```

## Common Mistakes

| Mistake | Correction |
|---|---|
| Registering a wildcard or reusing a job ID | Put the wildcard in the plist. Register the exact ID once per job. |
| Completing in both expiration and the worker | Expiration cancels the work. One owner cleans up and calls `setTaskCompleted(success:)` exactly once. |
| Assuming a periodic timer | Reschedule from the handler and tolerate skipped or delayed launches. |
| Blocking until a long export ends | Report progress, check cancellation between items and remove partial output on failure. |

## Review Checklist

- [ ] All task identifiers listed in `BGTaskSchedulerPermittedIdentifiers`
- [ ] Required `UIBackgroundModes` enabled (`fetch`, `processing`)
- [ ] `BGAppRefreshTask` and `BGProcessingTask` registered before app launch completes, and `BGContinuedProcessingTask` registered once per unique job identifier before submission
- [ ] Task requests submitted off the main thread with `try await submitTaskRequest(_:)` on iOS 27+ (iOS 26 fallback `submit(_:)`)
- [ ] `expirationHandler` cancels in-flight work and one owner calls `setTaskCompleted(success:)` once across every path
- [ ] Recurring refresh or maintenance schedules the next request in its handler
- [ ] `earliestBeginDate` uses reasonable intervals and is treated as a hint
- [ ] Background URLSession uses delegate (not async/closures)
- [ ] Background URLSession file moved in `didFinishDownloadingTo` before return
- [ ] `handleEventsForBackgroundURLSession` stores and calls completion handler
- [ ] Background push payload includes `content-available: 1`
- [ ] Background push APNs request uses `apns-push-type: background` and `apns-priority: 5`
- [ ] `fetchCompletionHandler` called promptly with correct result
- [ ] BGContinuedProcessingTask reports progress via `ProgressReporting`
- [ ] Work is incremental and cancellation-safe (`Task.checkCancellation()`)
- [ ] No blocking synchronous work in task handlers

## References

- See [references/background-task-patterns.md](references/background-task-patterns.md) for extended patterns, background
  URLSession edge cases, debugging with simulated launches, and background push
  best practices.
- [BGTaskScheduler](https://sosumi.ai/documentation/backgroundtasks/bgtaskscheduler)
- [submitTaskRequest(_:completionHandler:)](https://sosumi.ai/documentation/backgroundtasks/bgtaskscheduler/submittaskrequest(_:completionhandler:))
- [Background Inference entitlement](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.background-tasks.continued-processing.inference)
- [BGAppRefreshTask](https://sosumi.ai/documentation/backgroundtasks/bgapprefreshtask)
- [BGProcessingTask](https://sosumi.ai/documentation/backgroundtasks/bgprocessingtask)
- [BGContinuedProcessingTask](https://sosumi.ai/documentation/backgroundtasks/bgcontinuedprocessingtask) (iOS 26+)
- [BGContinuedProcessingTaskRequest](https://sosumi.ai/documentation/backgroundtasks/bgcontinuedprocessingtaskrequest) (iOS 26+)
- [Using background tasks to update your app](https://sosumi.ai/documentation/uikit/using-background-tasks-to-update-your-app)
- [Performing long-running tasks on iOS and iPadOS](https://sosumi.ai/documentation/backgroundtasks/performing-long-running-tasks-on-ios-and-ipados)
