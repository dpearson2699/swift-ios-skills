---
name: healthkit
description: "Read, write, and query Apple Health data with HealthKit. Use when requesting HKHealthStore authorization including iOS 27+ limited history access, running sample or statistics collection queries, saving HKQuantitySample records, recording workouts and workout zones with HKWorkoutSession and HKLiveWorkoutBuilder, or configuring background health delivery."
---

# HealthKit

Read and write health and fitness data from the Apple Health store. Covers authorization, queries, writing samples, background delivery, and workout sessions. Targets Swift 6.4 / iOS 26+.

## Contents

- [Setup and Availability](#setup-and-availability)
- [Authorization](#authorization)
- [Reading Data: Sample Queries](#reading-data-sample-queries)
- [Reading Data: Statistics Queries](#reading-data-statistics-queries)
- [Reading Data: Statistics Collection Queries](#reading-data-statistics-collection-queries)
- [Writing Data](#writing-data)
- [Background Delivery](#background-delivery)
- [Workout Sessions](#workout-sessions)
- [Common Data Types](#common-data-types)
- [HKUnit Reference](#hkunit-reference)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Setup and Availability

### Project Configuration

1. Enable the HealthKit capability in Xcode (adds the entitlement)
2. Add `NSHealthShareUsageDescription` (read) and `NSHealthUpdateUsageDescription` (write) to Info.plist
3. For background delivery, enable the "Background Delivery" sub-capability

### Availability Check

Always check availability before calling other HealthKit APIs. Health data is
available on iOS, watchOS, visionOS, iPadOS 17+, and iOS apps running on
Vision Pro. It is unavailable on iPadOS 16 or earlier and may be restricted by
managed device policy.

```swift
import HealthKit

guard HKHealthStore.isHealthDataAvailable() else {
    // Health data is unavailable or restricted on this device.
    return
}

let healthStore = HKHealthStore()
```

Create a single `HKHealthStore` instance and reuse it throughout your app. It
is thread-safe. If HealthKit is optional, review Xcode's generated
`UIRequiredDeviceCapabilities` `healthkit` entry so unsupported devices are not
excluded unintentionally.

## Authorization

Request only the types your app genuinely needs. App Review rejects apps that over-request.

```swift
func requestAuthorization() async throws {
    let typesToShare: Set<HKSampleType> = [
        HKQuantityType(.stepCount),
        HKQuantityType(.activeEnergyBurned)
    ]

    let typesToRead: Set<HKObjectType> = [
        HKQuantityType(.stepCount),
        HKQuantityType(.heartRate),
        HKQuantityType(.activeEnergyBurned),
        HKCharacteristicType(.dateOfBirth)
    ]

    try await healthStore.requestAuthorization(
        toShare: typesToShare,
        read: typesToRead
    )
}
```

### Checking Authorization Status

`authorizationStatus(for:)` reports write/share authorization. HealthKit does
not reveal whether read permission was granted or denied. If the user denies
read access, queries return only samples your app successfully saved, which may
look like empty or partial data.

```swift
let status = healthStore.authorizationStatus(
    for: HKQuantityType(.stepCount)
)

switch status {
case .notDetermined:
    // Haven't requested yet -- safe to call requestAuthorization
    break
case .sharingAuthorized:
    // User granted write access
    break
case .sharingDenied:
    // User denied write access (read denial is indistinguishable from "no data")
    break
@unknown default:
    break
}
```

### Limited history on iOS 27+

After requesting access, check each type’s earliest readable date. A date indicates limited history. An omitted type can mean full access, denial, or limited access without a known date. On iOS 26 and watchOS 26, this helper returns `nil`.

```swift
func historyBoundary(for type: HKSampleType, in store: HKHealthStore) async throws -> Date? {
    guard #available(iOS 27.0, watchOS 27.0, *) else { return nil }
    return try await store.earliestAuthorizedSampleDate(for: [type])[type]
}
```

HealthKit checks the sample’s **end date**. A sample that starts before the cutoff can still appear if it ends after it. Treat earlier history as unknown. Even a nonempty result may contain only the app’s own samples.

## Reading Data: Sample Queries

Use `HKSampleQueryDescriptor` (async/await) for one-shot reads. Prefer descriptors over the older callback-based `HKSampleQuery`.

```swift
func fetchRecentHeartRates(in healthStore: HKHealthStore) async throws -> [HKQuantitySample] {
    let heartRateType = HKQuantityType(.heartRate)

    let descriptor = HKSampleQueryDescriptor(
        predicates: [.quantitySample(type: heartRateType)],
        sortDescriptors: [SortDescriptor(\.endDate, order: .reverse)],
        limit: 20
    )

    return try await descriptor.result(for: healthStore)
}

func beatsPerMinute(_ sample: HKQuantitySample) -> Double {
    let unit = HKUnit.count().unitDivided(by: .minute())
    return sample.quantity.doubleValue(for: unit)
}
```

## Reading Data: Statistics Queries

Use `HKStatisticsQueryDescriptor` for one sum, average, minimum, or maximum. Pass the device’s current calendar with its time zone. On days when the clock jumps at midnight, adding a day to the first valid time can overshoot the next midnight.

```swift
func fetchTodayStepCount(
    for date: Date,
    calendar: Calendar,
    in healthStore: HKHealthStore
) async throws -> Double? {
    guard let day = calendar.dateInterval(of: .day, for: date) else { return nil }

    let stepType = HKQuantityType(.stepCount)
    let predicate = HKQuery.predicateForSamples(withStart: day.start, end: day.end)
    let query = HKStatisticsQueryDescriptor(
        predicate: .quantitySample(type: stepType, predicate: predicate),
        options: .cumulativeSum
    )
    return try await query.result(for: healthStore)?.sumQuantity()?.doubleValue(for: .count())
}
```

**Options by data type:**
- Cumulative types (steps, calories): `.cumulativeSum`
- Discrete types (heart rate, weight): `.discreteAverage`, `.discreteMin`, `.discreteMax`

## Reading Data: Statistics Collection Queries

For chart data, `result(for:)` returns an `HKStatisticsCollection` directly. Use the device’s current calendar to set the dates. The descriptor has no calendar parameter. `enumerateStatistics(from:to:)` includes the interval containing `to`, so stop just inside the last day. The anchor uses an actual midnight even when the first day starts later.

```swift
struct DailyStepBucket: Identifiable, Sendable {
    var id: Date { date }
    let date: Date
    let steps: Double?
    let isPartialBeforeCutoff: Bool
}

func fetchDailySteps(
    forLast days: Int,
    endingOn referenceDate: Date,
    calendar: Calendar,
    in healthStore: HKHealthStore
) async throws -> [DailyStepBucket] {
    guard
        days > 0,
        let today = calendar.dateInterval(of: .day, for: referenceDate),
        let shiftedStart = calendar.date(byAdding: .day, value: -(days - 1), to: today.start),
        let firstDay = calendar.dateInterval(of: .day, for: shiftedStart),
        let anchorDate = calendar.nextDate(
            after: firstDay.start.addingTimeInterval(-1),
            matching: DateComponents(hour: 0, minute: 0, second: 0),
            matchingPolicy: .strict
        )
    else { return [] }

    let stepType = HKQuantityType(.stepCount)
    let cutoff = try await historyBoundary(for: stepType, in: healthStore)
    let predicate = HKQuery.predicateForSamples(withStart: firstDay.start, end: today.end)
    let query = HKStatisticsCollectionQueryDescriptor(
        predicate: .quantitySample(type: stepType, predicate: predicate),
        options: .cumulativeSum,
        anchorDate: anchorDate,
        intervalComponents: DateComponents(day: 1)
    )

    let collection = try await query.result(for: healthStore)
    var dailySteps: [DailyStepBucket] = []

    collection.enumerateStatistics(from: firstDay.start, to: today.end.addingTimeInterval(-1)) { stats, _ in
        let steps = stats.sumQuantity()?.doubleValue(for: .count())
        let isPartial = cutoff.map { stats.startDate < $0 } ?? false
        dailySteps.append(DailyStepBucket(date: stats.startDate, steps: steps, isPartialBeforeCutoff: isPartial))
    }

    return dailySteps
}
```

Show `nil` as a gap and keep a measured zero. Exclude days that start before the known cutoff from trends, even if they contain readings. A false `isPartialBeforeCutoff` flag says nothing about read permission or total coverage.

### Long-Running Collection Query

Use `results(for:)` to stream an initial statistics collection followed by incremental updates. Run this function inside a SwiftUI `.task` modifier or a stored `Task` that you cancel when observation ends so HealthKit stops the query.

```swift
nonisolated(nonsending) func observeStatisticsUpdates(
    using descriptor: HKStatisticsCollectionQueryDescriptor,
    in healthStore: HKHealthStore,
    onUpdate: (HKStatisticsCollection, [HKStatistics]?) async -> Void
) async throws {
    for try await update in descriptor.results(for: healthStore) {
        try Task.checkCancellation()
        await onUpdate(update.statisticsCollection, update.updatedStatistics)
    }
}
```

## Writing Data

Create `HKQuantitySample` objects and save them to the store.

```swift
func saveSteps(count: Double, start: Date, end: Date) async throws {
    let stepType = HKQuantityType(.stepCount)
    let quantity = HKQuantity(unit: .count(), doubleValue: count)

    let sample = HKQuantitySample(
        type: stepType,
        quantity: quantity,
        start: start,
        end: end
    )

    try await healthStore.save(sample)
}
```

Treat `try await healthStore.save(sample)` returning as the save success gate;
only then report success or advance app state. On failure, surface the error and
correct the known authorization, type, unit, duration, or input problem before
constructing another sample. A bounded query or inspection in the Health app is
useful as an integration-test check when persistence evidence is required, but
is not a mandatory production read after every save.

Your app can only delete samples it created. Samples from other apps or Apple Watch are read-only.

## Background Delivery

Register for background updates so your app is launched when new data arrives. Requires the background delivery entitlement.

```swift
func enableStepCountBackgroundDelivery() async throws {
    let stepType = HKQuantityType(.stepCount)

    try await healthStore.enableBackgroundDelivery(
        for: stepType,
        frequency: .hourly
    )
}
```

**Pair with an `HKObserverQuery`** to handle notifications. Always call the completion handler:

```swift
let observerQuery = HKObserverQuery(
    sampleType: HKQuantityType(.stepCount),
    predicate: nil
) { query, completionHandler, error in
    defer { completionHandler() }  // Must call to signal done
    guard error == nil else { return }
    // Fetch new data, update UI, etc.
}
healthStore.execute(observerQuery)
```

**Frequencies:** `.immediate`, `.hourly`, `.daily`, `.weekly`

Set up observer queries as soon as the app launches, then call
`enableBackgroundDelivery` once for the same sample type. The system persists
the registration, wakes the app at most once per requested frequency, and
enforces tighter caps for some types such as hourly step-count delivery on iOS.
Background delivery is not supported on Simulator; test it on device.

## Workout Sessions

Use `HKWorkoutSession` and `HKLiveWorkoutBuilder` to track live workouts.
`HKWorkoutSession` is available on iOS/iPadOS 17+, visionOS 1+, and watchOS 2+.
`HKLiveWorkoutBuilder` is available on iOS/iPadOS 26+ and watchOS 5+, so gate
live-builder code if supporting older iOS/iPadOS releases.

On iPhone and iPad, live heart-rate collection requires a paired external heart
rate sensor. Apple Watch sessions can collect high-frequency heart-rate data.
For locked iPhone workouts, plan for the system's workout-data access flow
before showing health metrics on the Lock Screen.

1. Keep the session, its associated builder and both delegates alive. Reject overlapping starts and ignore callbacks from earlier sessions.
2. Call `startActivity(with:)`, then await `beginCollection(at:)`. On failure, discard the builder’s workout, end the session and report the error.
3. Defer a stop requested during startup. Once collection starts and the session is running, call `stopActivity(with:)`.
4. Wait for `.stopped`. Use the delegate’s date for `endCollection(at:)`, then await `finishWorkout()`. A `nil` result without an error means the workout was saved while the device was locked.
5. Call `session.end()` and release state even if saving fails. A stopped session keeps the system in workout mode until it ends.

Load the [full workout manager](references/healthkit-patterns.md#full-workout-manager) for live tracking, pause and resume, or cleanup after a failed start or save.

### Workout zones on iOS 27+

Request workout access and the relevant quantity types (`.heartRate` or `.cyclingPower`). HealthKit derives time in each zone from samples added to the builder. Read `workout.zoneGroupsByType` or the activity’s groups for multisport workouts. Compare `HKWorkoutZoneGroup.configuration` before comparing durations.

Use `preferredWorkoutZoneConfiguration(for:)` for Health Settings preferences. Set a workout-specific configuration with `setCustomZoneConfiguration(_:for:)` before `beginCollection(at:)`. Handle live zone transitions in `workoutBuilder(_:didUpdateWorkoutZone:)`.

## Common Data Types

### HKQuantityTypeIdentifier

| Identifier | Category | Unit |
|---|---|---|
| `.stepCount` | Fitness | `.count()` |
| `.distanceWalkingRunning` | Fitness | `.meter()` |
| `.activeEnergyBurned` | Fitness | `.kilocalorie()` |
| `.basalEnergyBurned` | Fitness | `.kilocalorie()` |
| `.heartRate` | Vitals | `.count()/.minute()` |
| `.restingHeartRate` | Vitals | `.count()/.minute()` |
| `.oxygenSaturation` | Vitals | `.percent()` |
| `.bodyMass` | Body | `.gramUnit(with: .kilo)` |
| `.bodyMassIndex` | Body | `.count()` |
| `.height` | Body | `.meter()` |
| `.bodyFatPercentage` | Body | `.percent()` |
| `.bloodGlucose` | Lab | `.gramUnit(with: .milli).unitDivided(by: .literUnit(with: .deci))` |

### HKCategoryTypeIdentifier

Common types include `.sleepAnalysis`, `.mindfulSession` and `.appleStandHour`. On iOS 27+, `.menopausalState` records a point in time and requires equal start and end dates. `HKCategoryValueMenopausalState.none` is an explicit value. Never infer it from missing history. Use `HKCategoryValueVaginalBleeding` for `.bleedingAfterMenopause`.

### HKCharacteristicType

Read-only user characteristics include `.dateOfBirth`, `.biologicalSex`,
`.bloodType`, `.fitzpatrickSkinType`, `.wheelchairUse`, and `.activityMoveMode`.

## HKUnit Reference

| Measurement | Unit |
|---|---|
| Steps, counts | `HKUnit.count()` |
| Distance | `HKUnit.meter()` |
| Distance (imperial) | `HKUnit.mile()` |
| Energy | `HKUnit.kilocalorie()` |
| Energy (SI) | `HKUnit.jouleUnit(with: .kilo)` |
| Mass (kg) | `HKUnit.gramUnit(with: .kilo)` |
| Mass (imperial) | `HKUnit.pound()` |
| Percentage | `HKUnit.percent()` |
| Heart rate (bpm) | `HKUnit.count().unitDivided(by: .minute())` |
| Speed (m/s) | `HKUnit.meter().unitDivided(by: .second())` |
| Milligrams | `HKUnit.gramUnit(with: .milli)` |
| Deciliters | `HKUnit.literUnit(with: .deci)` |

## Common Mistakes

1. **Over-requesting data types.** Request only the read/write types the feature
   actually uses; broad HealthKit permission sheets are an App Review risk.
2. **Treating read authorization like write authorization.** You can check
   `.sharingAuthorized` before saving, but read denial is privacy-protected and
   looks like app-owned-only, empty, or partial results.
3. **Skipping `isHealthDataAvailable()`.** Check before HealthKit access and
   handle unavailable or restricted stores without crashing.
4. **Using callback queries for new async code.** Prefer async descriptors for
   one-shot reads and statistics, and keep broad queries off the main actor.
5. **Forgetting observer completion handlers.** Always call the handler; missed
   completions can delay or stop future background deliveries.
6. **Assuming `.immediate` means immediate.** Background delivery is capped by
   the system and must be tested on device.
7. **Using cumulative stats for discrete values.** Match statistics options to
   the data type: cumulative sums for steps/energy, discrete average/min/max for
   heart rate, weight, and similar samples.
8. **Replacing missing readings with zero.** Show missing data and query errors separately. A recorded zero is a measurement.
9. **Including tomorrow in a daily chart.** An enumeration ending at midnight includes the next day’s bucket.
10. **Leaving a stopped session open.** End the session after finishing the builder, including when saving throws.

## Review Checklist

- [ ] `HKHealthStore.isHealthDataAvailable()` checked before any HealthKit access
- [ ] Only necessary data types requested in authorization
- [ ] `Info.plist` includes `NSHealthShareUsageDescription` and/or `NSHealthUpdateUsageDescription`
- [ ] HealthKit capability enabled in Xcode project
- [ ] Write authorization checked before saving; read denial handled as partial
      or empty query results
- [ ] Empty results, errors, zero values, and limited history distinguished
- [ ] Calendar boundaries checked across daylight saving changes
- [ ] Single `HKHealthStore` instance reused (not created per query)
- [ ] Async query descriptors used instead of callback-based queries
- [ ] Heavy queries not blocking main thread
- [ ] Statistics options match data type (cumulative vs. discrete)
- [ ] Background delivery paired with app-launch `HKObserverQuery` setup and
      `completionHandler` called
- [ ] Background delivery entitlement enabled if using `enableBackgroundDelivery`
- [ ] Background delivery tested on device and frequency caps considered
- [ ] Workout finalization waits for `.stopped`, handles locked-device success and ends the session on every exit path
- [ ] Long-running HealthKit `AsyncSequence` queries run inside `.task` or a stored `Task` cancelled when observation ends
- [ ] Workout API availability and live heart-rate sensor requirements handled
- [ ] Delete operations target only objects the app previously saved

## References

- [Read-access boundaries](https://sosumi.ai/documentation/healthkit/hkhealthstore/getearliestauthorizedsampledate(for:completion:)), [workout zones](https://sosumi.ai/documentation/healthkit/accessing-workout-zone-data), and [menopausal state](https://sosumi.ai/documentation/healthkit/recording-and-querying-menopausal-state)
- Extended patterns (workouts, anchored queries, SwiftUI integration): [references/healthkit-patterns.md](references/healthkit-patterns.md)
- [HealthKit framework](https://sosumi.ai/documentation/healthkit)
- [HKHealthStore](https://sosumi.ai/documentation/healthkit/hkhealthstore)
- [HKSampleQueryDescriptor](https://sosumi.ai/documentation/healthkit/hksamplequerydescriptor)
- [HKStatisticsQueryDescriptor](https://sosumi.ai/documentation/healthkit/hkstatisticsquerydescriptor)
- [HKStatisticsCollectionQueryDescriptor](https://sosumi.ai/documentation/healthkit/hkstatisticscollectionquerydescriptor)
- [HKWorkoutSession](https://sosumi.ai/documentation/healthkit/hkworkoutsession)
- [HKLiveWorkoutBuilder](https://sosumi.ai/documentation/healthkit/hkliveworkoutbuilder)
- [Setting up HealthKit](https://sosumi.ai/documentation/healthkit/setting-up-healthkit)
- [Authorizing access to health data](https://sosumi.ai/documentation/healthkit/authorizing-access-to-health-data)
- [Configuring HealthKit access](https://sosumi.ai/documentation/xcode/configuring-healthkit-access)
