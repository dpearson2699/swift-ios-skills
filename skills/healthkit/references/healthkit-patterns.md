# HealthKit Extended Patterns

Overflow reference for the `healthkit` skill. Contains advanced patterns that exceed the main skill file's scope.

## Contents

- [Workout Session Lifecycle](#workout-session-lifecycle)
- [Platform and Authorization Edge Cases](#platform-and-authorization-edge-cases)
- [Background Delivery Details](#background-delivery-details)
- [Anchored Object Queries](#anchored-object-queries)
- [Predicate-Based Filtering](#predicate-based-filtering)
- [Statistics Collection for Charts](#statistics-collection-for-charts)
- [HealthKit + SwiftUI Integration](#healthkit--swiftui-integration)
- [Characteristic Types](#characteristic-types)

## Workout Session Lifecycle

`HKWorkoutSession` is available on iOS/iPadOS 17+, visionOS 1+, and watchOS
2+. `HKLiveWorkoutBuilder` is available on iOS/iPadOS 26+ and watchOS 5+.
When supporting iOS or iPadOS earlier than 26, gate live-builder code and use a
non-live workout save path where appropriate.

iPhone and iPad do not provide built-in live heart-rate samples. They require a
paired external heart-rate sensor for live heart-rate collection, while Apple
Watch workout sessions collect high-frequency heart-rate samples. iPhone also
often locks during workouts; if the app shows health metrics on the Lock
Screen, design around the system's workout-data access prompt and Live Activity
surface.

### Full Workout Manager

Keep one manager alive for the workout. It queues delegate callbacks in delivery order, ignores stale callbacks and defers early stop requests. This example discards an unfinished workout on failure and exposes the error to the UI. Choose a recovery policy before adopting it for user data.

```swift
import Dispatch
import HealthKit
import Observation

enum WorkoutManagerError: Error {
    case sessionAlreadyActive
}

@Observable
@MainActor
final class WorkoutManager: NSObject {
    private enum Phase {
        case idle
        case starting(pendingStop: Date?, stoppedAt: Date?)
        case active(pendingStop: Date?)
        case stopping
        case finalizing
    }

    let healthStore: HKHealthStore

    private var session: HKWorkoutSession?
    private var builder: HKLiveWorkoutBuilder?
    private var sessionStartDate: Date?
    private var phase: Phase = .idle

    var heartRate: Double?
    var activeCalories: Double?
    var distance: Double?
    var elapsedTime: TimeInterval = 0
    var isActive = false
    var workoutError: (any Error)?

    init(healthStore: HKHealthStore) {
        self.healthStore = healthStore
        super.init()
    }

    func startWorkout(activityType: HKWorkoutActivityType, at startDate: Date) async throws {
        guard case .idle = phase, session == nil else {
            throw WorkoutManagerError.sessionAlreadyActive
        }

        let configuration = HKWorkoutConfiguration()
        configuration.activityType = activityType
        configuration.locationType = .outdoor

        let session = try HKWorkoutSession(healthStore: healthStore, configuration: configuration)
        let builder = session.associatedWorkoutBuilder()
        builder.dataSource = HKLiveWorkoutDataSource(healthStore: healthStore, workoutConfiguration: configuration)
        session.delegate = self
        builder.delegate = self

        self.session = session
        self.builder = builder
        sessionStartDate = startDate
        phase = .starting(pendingStop: nil, stoppedAt: nil)
        heartRate = nil
        activeCalories = nil
        distance = nil
        elapsedTime = 0
        isActive = false
        workoutError = nil

        session.startActivity(with: startDate)

        do {
            try await builder.beginCollection(at: startDate)
        } catch {
            if self.session === session {
                workoutError = workoutError ?? error
                discardAndEnd(session: session, builder: builder)
            }
            throw error
        }

        guard self.session === session else { throw CancellationError() }

        guard case .starting(let pendingStop, let stoppedAt) = phase else { return }

        if let stoppedAt {
            await finalizeStoppedWorkout(for: session, builder: builder, at: stoppedAt)
        } else if let pendingStop {
            if session.state == .running || session.state == .paused {
                stopSession(session, at: pendingStop)
            } else {
                phase = .active(pendingStop: pendingStop)
            }
        } else {
            phase = .active(pendingStop: nil)
            isActive = session.state == .running
        }
    }

    func pause() {
        guard let session, case .active(nil) = phase else { return }
        session.pause()
    }

    func resume() {
        guard let session, case .active(nil) = phase else { return }
        session.resume()
    }

    func end(at endDate: Date) {
        guard let session else { return }
        switch phase {
        case .starting(let pendingStop, nil):
            phase = .starting(pendingStop: pendingStop ?? endDate, stoppedAt: nil)
        case .active(nil):
            if session.state == .running || session.state == .paused {
                stopSession(session, at: endDate)
            } else if session.state == .notStarted || session.state == .prepared {
                phase = .active(pendingStop: endDate)
            }
        default:
            break
        }
    }

    private func stopSession(_ session: HKWorkoutSession, at endDate: Date) {
        phase = .stopping
        let clampedEnd = sessionStartDate.map { max(endDate, $0) } ?? endDate
        session.stopActivity(with: clampedEnd)
    }

    private func clearSession(_ session: HKWorkoutSession, builder: HKLiveWorkoutBuilder) {
        session.delegate = nil
        builder.delegate = nil
        self.session = nil
        self.builder = nil
        sessionStartDate = nil
        phase = .idle
        isActive = false
    }

    private func discardAndEnd(session: HKWorkoutSession, builder: HKLiveWorkoutBuilder) {
        guard self.session === session else { return }
        clearSession(session, builder: builder)
        builder.discardWorkout()
        if session.state != .ended {
            session.end()
        }
    }

    private func finalizeStoppedWorkout(
        for session: HKWorkoutSession,
        builder: HKLiveWorkoutBuilder,
        at date: Date
    ) async {
        guard self.session === session, self.builder === builder else { return }
        phase = .finalizing
        isActive = false
        let endDate = sessionStartDate.map { max(date, $0) } ?? date

        defer {
            clearSession(session, builder: builder)
            if session.state != .ended {
                session.end()
            }
        }

        do {
            try await builder.endCollection(at: endDate)
            _ = try await builder.finishWorkout()
        } catch {
            workoutError = error
            builder.discardWorkout()
        }
    }

    private func handleStateChange(
        to toState: HKWorkoutSessionState,
        for workoutSession: HKWorkoutSession,
        at date: Date
    ) {
        guard session === workoutSession, let builder else { return }

        switch toState {
        case .running:
            if case .active(let pendingStop) = phase {
                if let pendingStop {
                    stopSession(workoutSession, at: pendingStop)
                } else {
                    isActive = true
                }
            }
        case .paused:
            isActive = false
            if case .active(let pendingStop?) = phase {
                stopSession(workoutSession, at: pendingStop)
            }
        case .stopped:
            isActive = false
            switch phase {
            case .starting(let pendingStop, _):
                phase = .starting(pendingStop: pendingStop, stoppedAt: date)
            case .active, .stopping:
                phase = .finalizing
                Task {
                    await finalizeStoppedWorkout(for: workoutSession, builder: builder, at: date)
                }
            case .idle, .finalizing:
                break
            }
        case .ended:
            if case .finalizing = phase { return }
            discardAndEnd(session: workoutSession, builder: builder)
        default:
            break
        }
    }

    private func handleSessionFailure(_ error: any Error, for workoutSession: HKWorkoutSession) {
        guard session === workoutSession else { return }
        workoutError = error
        isActive = false
        if case .finalizing = phase { return }
        if let builder {
            discardAndEnd(session: workoutSession, builder: builder)
        }
    }

    private func handleCollectedData(
        _ collectedTypes: Set<HKSampleType>,
        from workoutBuilder: HKLiveWorkoutBuilder
    ) {
        guard builder === workoutBuilder else { return }

        for type in collectedTypes {
            guard let quantityType = type as? HKQuantityType else { continue }
            let statistics = workoutBuilder.statistics(for: quantityType)

            switch quantityType {
            case HKQuantityType(.heartRate):
                heartRate = statistics?.mostRecentQuantity()?
                    .doubleValue(for: HKUnit.count().unitDivided(by: .minute()))
            case HKQuantityType(.activeEnergyBurned):
                activeCalories = statistics?.sumQuantity()?
                    .doubleValue(for: .kilocalorie())
            case HKQuantityType(.distanceWalkingRunning):
                distance = statistics?.sumQuantity()?
                    .doubleValue(for: .meter())
            default:
                break
            }
        }

        elapsedTime = workoutBuilder.elapsedTime
    }

    private func handleCollectedEvent(from workoutBuilder: HKLiveWorkoutBuilder) {
        guard builder === workoutBuilder else { return }
        elapsedTime = workoutBuilder.elapsedTime
    }

    private nonisolated func onMain(_ work: @escaping @MainActor @Sendable (WorkoutManager) -> Void) {
        DispatchQueue.main.async { [weak self] in
            guard let self else { return }
            work(self)
        }
    }
}

extension WorkoutManager: HKWorkoutSessionDelegate {
    nonisolated func workoutSession(
        _ workoutSession: HKWorkoutSession,
        didChangeTo toState: HKWorkoutSessionState,
        from fromState: HKWorkoutSessionState,
        date: Date
    ) {
        onMain { $0.handleStateChange(to: toState, for: workoutSession, at: date) }
    }

    nonisolated func workoutSession(
        _ workoutSession: HKWorkoutSession,
        didFailWithError error: any Error
    ) {
        onMain { $0.handleSessionFailure(error, for: workoutSession) }
    }
}

extension WorkoutManager: HKLiveWorkoutBuilderDelegate {
    nonisolated func workoutBuilderDidCollectEvent(_ workoutBuilder: HKLiveWorkoutBuilder) {
        onMain { $0.handleCollectedEvent(from: workoutBuilder) }
    }

    nonisolated func workoutBuilder(
        _ workoutBuilder: HKLiveWorkoutBuilder,
        didCollectDataOf collectedTypes: Set<HKSampleType>
    ) {
        onMain { $0.handleCollectedData(collectedTypes, from: workoutBuilder) }
    }
}
```

### Multi-Device Mirroring (watchOS + iOS)

Start mirroring from the primary watchOS session. In the iOS companion app,
assign `workoutSessionMirroringStartHandler` as the app launches so it can
receive mirrored sessions even when launched in the background. The handler runs
on an arbitrary background queue and may be called more than once if the devices
disconnect and reconnect during a workout.

```swift
// On watchOS: start mirroring to companion iPhone
func startMirroring() async throws {
    try await session?.startMirroringToCompanionDevice()
}

// On iOS: receive the mirrored session
func setupMirroredSessionHandler() {
    healthStore.workoutSessionMirroringStartHandler = { mirroredSession in
        // mirroredSession is an HKWorkoutSession with type == .mirrored
        mirroredSession.delegate = self
        let builder = mirroredSession.associatedWorkoutBuilder()
        builder.delegate = self
    }
}

// Send data between devices
func sendDataToRemote(_ data: Data) async throws {
    try await session?.sendToRemoteWorkoutSession(data: data)
}
```

## Platform and Authorization Edge Cases

- Call `HKHealthStore.isHealthDataAvailable()` before any other HealthKit API.
  Current Apple docs say Health data is available on iOS, watchOS, visionOS,
  iPadOS 17+, and iOS apps running on Vision Pro. It is unavailable on iPadOS
  16 or earlier and may be restricted by managed device policy.
- Enabling the HealthKit capability for an iOS app can add `healthkit` to
  `UIRequiredDeviceCapabilities`, preventing installation on unsupported
  devices. Remove that entry only when HealthKit is optional and the app has a
  useful non-HealthKit mode.
- `authorizationStatus(for:)` is for write/share authorization. HealthKit does
  not reveal whether read access was granted or denied. If read access is
  denied, queries return samples your app saved successfully, which can look
  like partial or empty data.
- People can change HealthKit permissions later in Settings or the Health app.
  Refresh permission-sensitive UI and write paths instead of assuming the
  original authorization outcome still applies.
- In Vision Pro Guest User sessions, previously authorized data may be readable,
  but new authorization and writes can fail. Treat HealthKit writes as
  best-effort unless the user explicitly initiated a save action that needs an
  explanation.

## Background Delivery Details

Background delivery requires the HealthKit Background Delivery capability
(`com.apple.developer.healthkit.background-delivery` on current Apple docs) and
an executed `HKObserverQuery` for the same sample type. Set up observer queries
when the app launches, then call `enableBackgroundDelivery` once; the system
persists the registration.

```swift
func configureHealthKitBackgroundDelivery() async throws {
    let stepType = HKQuantityType(.stepCount)

    let query = HKObserverQuery(
        sampleType: stepType,
        predicate: nil
    ) { _, completionHandler, error in
        defer { completionHandler() }
        guard error == nil else { return }
        Task {
            // Run an anchored query or statistics refresh here.
        }
    }

    healthStore.execute(query)

    try await healthStore.enableBackgroundDelivery(
        for: stepType,
        frequency: .hourly
    )
}
```

Treat `HKUpdateFrequency` as a maximum delivery rate, not a guarantee. Some
types have tighter system caps; for example, iOS step-count background delivery
is capped at hourly even if `.immediate` is requested. Background server queries
are not supported on Simulator, so validate delivery on real hardware. If the
observer completion handler is not called, HealthKit backs off and can stop
sending background updates after repeated failures.

## Anchored Object Queries

Use `HKAnchoredObjectQueryDescriptor` to receive samples added or deleted since a saved `HKQueryAnchor`. Calling `results(for:)` yields the initial changes since the anchor and continues streaming updates until the caller cancels the enclosing task, such as when a SwiftUI `.task` ends. Use `result(for:)` on its own for one-shot syncs such as background observer wakes.

Apply additions and deletions by UUID and save the new anchor in the same transaction. Keep one anchor per query and allow a cancelled or failed batch to replay. Use `HKStatisticsQueryDescriptor` or `HKStatisticsCollectionQueryDescriptor` for deduplicated totals like daily steps.

```swift
import HealthKit

struct SyncedHeartRate: Sendable {
    let id: UUID
    let bpm: Double
    let endDate: Date
}

protocol HeartRateSyncStore: Sendable {
    nonisolated func loadAnchor() async throws -> HKQueryAnchor?
    nonisolated func commit(
        added: [SyncedHeartRate], deletedIDs: [UUID], anchor: HKQueryAnchor
    ) async throws
}

func streamHeartRateChanges(
    in healthStore: HKHealthStore,
    syncStore: some HeartRateSyncStore
) async throws {
    let savedAnchor = try await syncStore.loadAnchor()
    let descriptor = HKAnchoredObjectQueryDescriptor(
        predicates: [.quantitySample(type: HKQuantityType(.heartRate))],
        anchor: savedAnchor
    )
    let bpmUnit = HKUnit.count().unitDivided(by: .minute())

    for try await update in descriptor.results(for: healthStore) {
        try Task.checkCancellation()
        let added = update.addedSamples.map { sample in
            SyncedHeartRate(
                id: sample.uuid,
                bpm: sample.quantity.doubleValue(for: bpmUnit),
                endDate: sample.endDate
            )
        }
        let deletedIDs = update.deletedObjects.map(\.uuid)
        try await syncStore.commit(added: added, deletedIDs: deletedIDs, anchor: update.newAnchor)
    }
}
```

## Predicate-Based Filtering

### Time-Based Predicates

Use the device’s current calendar. This week covers today and the preceding six calendar days. The strict start option checks when a sample begins.

```swift
func sampleDatePredicates(
    for referenceDate: Date,
    calendar: Calendar
) -> (today: NSPredicate, lastSevenDays: NSPredicate, strictStartToday: NSPredicate)? {
    guard
        let today = calendar.dateInterval(of: .day, for: referenceDate),
        let shiftedStart = calendar.date(byAdding: .day, value: -6, to: today.start),
        let firstDay = calendar.dateInterval(of: .day, for: shiftedStart)
    else { return nil }

    let todayPredicate = HKQuery.predicateForSamples(withStart: today.start, end: today.end)
    let weekPredicate = HKQuery.predicateForSamples(withStart: firstDay.start, end: today.end)
    let strictPredicate = HKQuery.predicateForSamples(
        withStart: today.start,
        end: today.end,
        options: .strictStartDate
    )
    return (todayPredicate, weekPredicate, strictPredicate)
}
```

### Source-Based Predicates

```swift
// Only samples from the current app
let sourcePredicate = HKQuery.predicateForObjects(
    from: HKSource.default()
)

// Only samples from Apple Watch
let devicePredicate = HKQuery.predicateForObjects(
    withDeviceProperty: HKDevicePropertyKeyModel,
    allowedValues: ["Watch"]
)
```

### Compound Predicates

```swift
func todayWatchStepsDescriptor(
    for referenceDate: Date,
    calendar: Calendar
) -> HKSampleQueryDescriptor<HKQuantitySample>? {
    guard let todayPredicate = sampleDatePredicates(for: referenceDate, calendar: calendar)?.today else {
        return nil
    }

    let stepType = HKQuantityType(.stepCount)
    let devicePredicate = HKQuery.predicateForObjects(
        withDeviceProperty: HKDevicePropertyKeyModel,
        allowedValues: ["Watch"]
    )
    let todayFromWatch = NSCompoundPredicate(
        andPredicateWithSubpredicates: [todayPredicate, devicePredicate]
    )

    return HKSampleQueryDescriptor(
        predicates: [.quantitySample(type: stepType, predicate: todayFromWatch)],
        sortDescriptors: [SortDescriptor(\.endDate, order: .reverse)]
    )
}
```

## Statistics Collection for Charts

### Weekly Step Count Chart Data

Use the [daily step query](../SKILL.md#reading-data-statistics-collection-queries) and its [history cutoff helper](../SKILL.md#limited-history-on-ios-27). Preserve the optional value and partial-history flag when plotting each day.

```swift
func fetchWeeklyStepData(
    endingOn referenceDate: Date,
    calendar: Calendar,
    in healthStore: HKHealthStore
) async throws -> [DailyStepBucket] {
    try await fetchDailySteps(forLast: 7, endingOn: referenceDate, calendar: calendar, in: healthStore)
}
```

### Hourly Heart Rate Averages

Include the [history cutoff helper](../SKILL.md#limited-history-on-ios-27). Anchor the hours to the start of the day. Stop just before the next day to avoid a trailing bucket and preserve gaps in the chart.

```swift
struct HourlyHeartRateBucket: Identifiable, Sendable {
    var id: Date { hour }
    let hour: Date
    let averageBPM: Double?
    let isPartialBeforeCutoff: Bool
}

func fetchHourlyHeartRate(
    for date: Date,
    calendar: Calendar,
    in healthStore: HKHealthStore
) async throws -> [HourlyHeartRateBucket] {
    guard let day = calendar.dateInterval(of: .day, for: date) else { return [] }

    let heartRateType = HKQuantityType(.heartRate)
    let cutoff = try await historyBoundary(for: heartRateType, in: healthStore)
    let predicate = HKQuery.predicateForSamples(withStart: day.start, end: day.end)
    let query = HKStatisticsCollectionQueryDescriptor(
        predicate: .quantitySample(type: heartRateType, predicate: predicate),
        options: .discreteAverage,
        anchorDate: day.start,
        intervalComponents: DateComponents(hour: 1)
    )

    let collection = try await query.result(for: healthStore)
    let unit = HKUnit.count().unitDivided(by: .minute())
    var hourlyData: [HourlyHeartRateBucket] = []

    collection.enumerateStatistics(from: day.start, to: day.end.addingTimeInterval(-1)) { stats, _ in
        let bpm = stats.averageQuantity()?.doubleValue(for: unit)
        let isPartial = cutoff.map { stats.startDate < $0 } ?? false
        hourlyData.append(HourlyHeartRateBucket(hour: stats.startDate, averageBPM: bpm, isPartialBeforeCutoff: isPartial))
    }

    return hourlyData
}
```

## HealthKit + SwiftUI Integration

### HealthKit Manager with `@Observable`

Use `statusForAuthorizationRequest(toShare:read:)` to decide whether to offer a request. Neither `.unnecessary` nor completion of the request reveals read permission. Include the [history cutoff](../SKILL.md#limited-history-on-ios-27) and [single-day step query](../SKILL.md#reading-data-statistics-queries) helpers.

```swift
import HealthKit
import SwiftUI

enum MetricLoadState<Value: Sendable>: Sendable {
    case loading
    case loaded(Value)
    case failed(String)
}

struct HealthMetric<Value: Sendable>: Sendable {
    let value: Value?
    let isPartialHistory: Bool
}

struct HeartRateReading: Sendable {
    let bpm: Double
    let measuredAt: Date
}

@Observable
@MainActor
final class HealthManager {
    let healthStore: HKHealthStore?

    var requestStatus: HKAuthorizationRequestStatus?
    var authorizationError: String?
    var todaySteps: MetricLoadState<HealthMetric<Double>> = .loading
    var latestHeartRate: MetricLoadState<HealthMetric<HeartRateReading>> = .loading

    private let readTypes: Set<HKObjectType> = [
        HKQuantityType(.stepCount),
        HKQuantityType(.heartRate)
    ]

    init(healthStore: HKHealthStore?) { self.healthStore = healthStore }

    var isAvailable: Bool { healthStore != nil }

    func checkAuthorizationRequestStatus() async {
        guard let healthStore else { return }
        do {
            requestStatus = try await healthStore.statusForAuthorizationRequest(toShare: [], read: readTypes)
            authorizationError = nil
        } catch {
            requestStatus = nil
            authorizationError = error.localizedDescription
        }
    }

    func requestAuthorization() async {
        guard let healthStore else { return }
        do {
            try await healthStore.requestAuthorization(toShare: [], read: readTypes)
            authorizationError = nil
            requestStatus = .unnecessary
        } catch {
            authorizationError = error.localizedDescription
        }
    }

    func refreshData(asOf now: Date, calendar: Calendar) async {
        guard let healthStore else { return }
        todaySteps = .loading
        latestHeartRate = .loading

        async let steps = load { try await self.fetchTodaySteps(for: now, calendar: calendar, in: healthStore) }
        async let heartRate = load { try await self.fetchLatestHeartRate(in: healthStore) }

        let results = await (steps, heartRate)
        guard !Task.isCancelled else { return }
        (todaySteps, latestHeartRate) = results
    }

    private func load<Value: Sendable>(_ operation: () async throws -> Value) async -> MetricLoadState<Value> {
        do {
            return .loaded(try await operation())
        } catch {
            return .failed(error.localizedDescription)
        }
    }

    private nonisolated func fetchTodaySteps(
        for date: Date,
        calendar: Calendar,
        in healthStore: HKHealthStore
    ) async throws -> HealthMetric<Double> {
        let cutoff = try await historyBoundary(for: HKQuantityType(.stepCount), in: healthStore)
        let steps = try await fetchTodayStepCount(for: date, calendar: calendar, in: healthStore)
        let dayStart = calendar.dateInterval(of: .day, for: date)?.start
        let isPartial = if let dayStart, let cutoff { dayStart < cutoff } else { false }
        return HealthMetric(value: steps, isPartialHistory: isPartial)
    }

    private nonisolated func fetchLatestHeartRate(
        in healthStore: HKHealthStore
    ) async throws -> HealthMetric<HeartRateReading> {
        let heartRateType = HKQuantityType(.heartRate)
        let cutoff = try await historyBoundary(for: heartRateType, in: healthStore)
        let descriptor = HKSampleQueryDescriptor(
            predicates: [.quantitySample(type: heartRateType)],
            sortDescriptors: [SortDescriptor(\.endDate, order: .reverse)],
            limit: 1
        )
        let unit = HKUnit.count().unitDivided(by: .minute())
        let reading = try await descriptor.result(for: healthStore).first.map {
            HeartRateReading(bpm: $0.quantity.doubleValue(for: unit), measuredAt: $0.endDate)
        }
        return HealthMetric(value: reading, isPartialHistory: cutoff != nil)
    }
}
```

### SwiftUI View with HealthKit

Show when the latest heart rate was measured. It may be older than today.

```swift
private struct MetricStateView<Value: Sendable, Content: View>: View {
    let state: MetricLoadState<HealthMetric<Value>>
    let emptyLimitedMessage: String
    @ViewBuilder let content: (Value, Bool) -> Content

    var body: some View {
        switch state {
        case .loading:
            ProgressView()
        case .failed(let message):
            Text(message).foregroundStyle(.red)
        case .loaded(let metric):
            if let value = metric.value {
                content(value, metric.isPartialHistory)
            } else {
                Text(metric.isPartialHistory ? emptyLimitedMessage : "No accessible data")
                    .foregroundStyle(.secondary)
            }
        }
    }
}

struct HealthDashboardView: View {
    let now: @MainActor () -> Date
    @Environment(HealthManager.self) private var healthManager
    @Environment(\.calendar) private var calendar

    var body: some View {
        NavigationStack {
            Group {
                if !healthManager.isAvailable {
                    ContentUnavailableView(
                        "HealthKit Unavailable",
                        systemImage: "heart.slash",
                        description: Text("This device does not support HealthKit.")
                    )
                } else if healthManager.requestStatus == nil && healthManager.authorizationError == nil {
                    ProgressView().task { await healthManager.checkAuthorizationRequestStatus() }
                } else if healthManager.requestStatus == .unnecessary {
                    healthDataView
                } else {
                    authorizationPrompt
                }
            }
            .navigationTitle("Health")
        }
    }

    private var authorizationPrompt: some View {
        ContentUnavailableView {
            Label("Health Access", systemImage: "heart.text.square")
        } description: {
            Text(healthManager.authorizationError ?? "Request access to check your health data.")
        } actions: {
            Button("Request Access") {
                Task { await healthManager.requestAuthorization() }
            }
            .buttonStyle(.borderedProminent)
        }
    }

    private var healthDataView: some View {
        List {
            Section("Today") {
                LabeledContent("Steps") {
                    MetricStateView(
                        state: healthManager.todaySteps,
                        emptyLimitedMessage: "No samples in partial window"
                    ) { steps, isPartial in
                        VStack(alignment: .trailing) {
                            Text(steps, format: .number.precision(.fractionLength(0)))
                            if isPartial {
                                Text("Partial history").font(.caption).foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
            Section("Latest Heart Rate") {
                LabeledContent("Heart Rate") {
                    MetricStateView(
                        state: healthManager.latestHeartRate,
                        emptyLimitedMessage: "No samples since cutoff"
                    ) { reading, _ in
                        VStack(alignment: .trailing) {
                            Text("\(reading.bpm.formatted(.number.precision(.fractionLength(0)))) bpm")
                            Text(reading.measuredAt, format: .dateTime.year().month().day().hour().minute())
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
        }
        .task { await healthManager.refreshData(asOf: now(), calendar: calendar) }
        .refreshable { await healthManager.refreshData(asOf: now(), calendar: calendar) }
    }
}
```

### App Entry Point Wiring

```swift
@main
struct MyHealthApp: App {
    @State private var healthManager = HealthManager(
        healthStore: HKHealthStore.isHealthDataAvailable() ? HKHealthStore() : nil
    )

    var body: some Scene {
        WindowGroup {
            HealthDashboardView(now: Date.init)
                .environment(healthManager)
        }
    }
}
```

## Characteristic Types

Characteristic types are read-only values set by the user in the Health app. They do not require sample queries.

```swift
func readCharacteristics() throws {
    // Date of birth
    let dobComponents = try healthStore.dateOfBirthComponents()
    let calendar = Calendar.current
    if let dob = calendar.date(from: dobComponents) {
        let age = calendar.dateComponents([.year], from: dob, to: Date()).year ?? 0
        print("Age: \(age)")
    }

    // Biological sex
    let biologicalSex = try healthStore.biologicalSex().biologicalSex
    switch biologicalSex {
    case .female: print("Female")
    case .male: print("Male")
    case .other: print("Other")
    case .notSet: print("Not set")
    @unknown default: break
    }

    // Blood type
    let bloodType = try healthStore.bloodType().bloodType
    switch bloodType {
    case .aPositive: print("A+")
    case .aNegative: print("A-")
    case .bPositive: print("B+")
    case .bNegative: print("B-")
    case .abPositive: print("AB+")
    case .abNegative: print("AB-")
    case .oPositive: print("O+")
    case .oNegative: print("O-")
    case .notSet: print("Not set")
    @unknown default: break
    }

    // Fitzpatrick skin type
    let skinType = try healthStore.fitzpatrickSkinType().skinType
    print("Skin type: \(skinType.rawValue)")

    // Wheelchair use
    let wheelchair = try healthStore.wheelchairUse().wheelchairUse
    print("Wheelchair: \(wheelchair == .yes)")
}
```

**Important:** These throw an error if the value is not set, so always use `try` and handle the `HKError.errorNoData` case.

```swift
do {
    let dob = try healthStore.dateOfBirthComponents()
    // Use dob
} catch let error as HKError where error.code == .errorNoData {
    // User hasn't set date of birth in Health app
} catch {
    // Other error
}
```
