# SwiftData Queries Reference

Deep reference for all `@Query` initializer variants, FetchDescriptor options,
sort descriptors, sectioned queries, dynamic query switching, background fetch
patterns, and aggregate queries.

---

## Contents

- [`@Query Initializer Variants`](#query-initializer-variants)
- [FetchDescriptor Deep Dive](#fetchdescriptor-deep-dive)
- [Complex Sort Descriptors](#complex-sort-descriptors)
- [Sectioned Queries Pattern](#sectioned-queries-pattern)
- [Dynamic Query Switching](#dynamic-query-switching)
- [Background Fetch Patterns with `@ModelActor`](#background-fetch-patterns-with-modelactor)
- [Aggregate Queries](#aggregate-queries)
- [Enumerate for Large Datasets](#enumerate-for-large-datasets)
- [Real-Time and Remote Observation (iOS 27+)](#real-time-and-remote-observation-ios-27)

## `@Query` Initializer Variants

`@Query` is a SwiftUI property wrapper (`DynamicProperty`) that automatically
fetches and observes persistent model data. All variants are `@MainActor`.

### Basic (No Filter, No Sort)

```swift
// Fetch all, default order
@Query private var trips: [Trip]

// With animation
@Query(animation: .default) private var trips: [Trip]

// With transaction
@Query(transaction: Transaction(animation: .spring)) private var trips: [Trip]
```

### Filter + SortDescriptor Array

```swift
@Query(
    filter: #Predicate<Trip> { $0.isFavorite == true },
    sort: [SortDescriptor(\Trip.startDate, order: .reverse)]
)
private var favoriteTrips: [Trip]

@Query(
    filter: #Predicate<Trip> { $0.isFavorite == true },
    sort: [SortDescriptor(\Trip.startDate, order: .reverse)],
    animation: .default
)
private var animatedFavoriteTrips: [Trip]
```

### Filter + KeyPath Sort

Name the root type in `@Query(sort:)` when no typed `#Predicate` supplies the element type.

```swift
@Query(
    filter: #Predicate<Trip> { $0.destination != "" },
    sort: \Trip.startDate,
    order: .forward
)
private var namedDestinationTrips: [Trip]

@Query(
    sort: \Trip.endDate,
    order: .reverse
)
private var tripsByEndDate: [Trip]
```

### FetchDescriptor

```swift
struct RecentTripsView: View {
    static var recentDescriptor: FetchDescriptor<Trip> {
        var descriptor = FetchDescriptor<Trip>(
            sortBy: [SortDescriptor(\Trip.startDate, order: .reverse)]
        )
        descriptor.fetchLimit = 10
        return descriptor
    }

    @Query(RecentTripsView.recentDescriptor)
    private var recentTrips: [Trip]

    var body: some View {
        List(recentTrips) { trip in
            Text(trip.name)
        }
    }
}
```

Pass `animation: .default` as the second argument to `@Query(RecentTripsView.recentDescriptor, animation: .default)` to animate updates.

### Query Properties

| Property | Type | Description |
|----------|------|-------------|
| `wrappedValue` | `Result` (typically `[Element]`) | Most recent fetched results |
| `modelContext` | `ModelContext` | The context used for fetching |
| `fetchError` | `(any Error)?` | Error from most recent fetch, if any |

Read `fetchError` from the `_`-prefixed `Query` storage property inside `body`. When a fetch fails, `wrappedValue` keeps results from the last successful fetch until a later fetch succeeds.

```swift
struct TripFetchStatusView: View {
    @Query private var trips: [Trip]

    var body: some View {
        Group {
            if let error = _trips.fetchError {
                ContentUnavailableView(
                    "Fetch Error",
                    systemImage: "exclamationmark.triangle",
                    description: Text(error.localizedDescription)
                )
            } else {
                List(trips) { trip in
                    Text(trip.name)
                }
            }
        }
    }
}
```

---

## FetchDescriptor Deep Dive

### Full Property Reference

```swift
var descriptor = FetchDescriptor<Trip>()
```

| Property | Type | Default | Description |
|----------|------|---------|-------------|
| `predicate` | `Predicate<T>?` | `nil` | Filter condition |
| `sortBy` | `[SortDescriptor<T>]` | `[]` | Sort order |
| `fetchLimit` | `Int?` | `nil` | Maximum results |
| `fetchOffset` | `Int?` | `nil` | Skip first N results |
| `includePendingChanges` | `Bool` | `true` | Include unsaved in-memory changes |
| `propertiesToFetch` | `[PartialKeyPath<T>]` | all | Specific properties to load |
| `relationshipKeyPathsForPrefetching` | `[PartialKeyPath<T>]` | `[]` | Related models to eagerly load |

### fetchLimit and fetchOffset (Pagination)

```swift
func fetchPage(page: Int, pageSize: Int) throws -> [Trip] {
    var descriptor = FetchDescriptor<Trip>(
        sortBy: [SortDescriptor(\.startDate)]
    )
    descriptor.fetchLimit = pageSize
    descriptor.fetchOffset = page * pageSize
    return try modelContext.fetch(descriptor)
}
```

### includePendingChanges

By default, a fetch matches unsaved changes in the context. Set
[`includePendingChanges`](https://sosumi.ai/documentation/swiftdata/fetchdescriptor/includependingchanges)
to `false` to match persisted values. Save first if unsaved rows must qualify.

```swift
var descriptor = FetchDescriptor<Trip>()
descriptor.includePendingChanges = false
```

Set `includePendingChanges = false` before calling `fetch(_:batchSize:)`,
`fetchIdentifiers(_:batchSize:)`, or `fetchIdentifiers(_:)` with `sortBy`.
Leaving the default `true` throws `SwiftDataError.includePendingChangesWithBatchSize`
for batched fetches and `SwiftDataError.sortingPendingChangesWithIdentifiers`
for sorted identifier fetches.

### propertiesToFetch (Partial Loading)

Request a subset using [`propertiesToFetch`](https://sosumi.ai/documentation/swiftdata/fetchdescriptor/propertiestofetch).
An empty list requests all attributes. Reading an omitted attribute can incur
a second fetch. The property describes which values you need, without
guaranteeing a particular SQL projection.

```swift
var descriptor = FetchDescriptor<Trip>()
descriptor.propertiesToFetch = [\.name, \.destination, \.startDate]
let trips = try modelContext.fetch(descriptor)
```

If the fetch still reads large blobs, inspect the generated SQL and allocations
on the target OS. [Fatbobman observed full-row reads](https://fatbobman.com/en/posts/swiftdata-optimization-starts-with-modeling/)
even with a narrow request. Move expensive detail fields behind a relationship
or use `fetchIdentifiers(_:)` when only identity is needed.

### relationshipKeyPathsForPrefetching

Eagerly load related objects to avoid N+1 query patterns:

```swift
var descriptor = FetchDescriptor<Trip>()
descriptor.relationshipKeyPathsForPrefetching = [
    \.accommodation,
    \.tags
]
let trips = try modelContext.fetch(descriptor)
// Accessing trip.accommodation does not trigger a separate fetch
```

### Fetch Variants on ModelContext

| Method | Returns | Use Case |
|--------|---------|----------|
| `fetch(_:)` | `[T]` | Standard fetch, all results in memory |
| `fetch(_:batchSize:)` | `FetchResultsCollection<T>` | Lazy batched loading |
| `fetchCount(_:)` | `Int` | Count only, no objects loaded |
| `fetchIdentifiers(_:)` | `[PersistentIdentifier]` | IDs only, lightweight |
| `fetchIdentifiers(_:batchSize:)` | `FetchResultsCollection<PersistentIdentifier>` | Batched ID loading |
| `enumerate(_:batchSize:...)` | `Void` | Process large sets in batches |

### FetchResultsCollection (Batched Fetch)

```swift
var descriptor = FetchDescriptor<Trip>(
    sortBy: [SortDescriptor(\Trip.name)]
)
descriptor.includePendingChanges = false

let results: FetchResultsCollection<Trip> = try modelContext.fetch(
    descriptor,
    batchSize: 100
)

for trip in results {
    print(trip.name)
}
```

`FetchResultsCollection` loads batches on demand during iteration or
subscripting. Restrict each batch to saved rows using the same descriptor
for models and identifiers.

---

## Complex Sort Descriptors

### Single Sort

```swift
SortDescriptor(\Trip.name, order: .forward)
SortDescriptor(\Trip.name, order: .reverse)
SortDescriptor(\Trip.startDate)
```

### Multi-Level Sort

For a SwiftData model such as `Trip`, sort on comparable values. The
`Bool` overload requires an `NSObject` subclass. To prioritize favorites,
use a numeric rank or group by `isFavorite` after fetching.

```swift
let descriptor = FetchDescriptor<Trip>(
    sortBy: [
        SortDescriptor(\Trip.destination, order: .forward),
        SortDescriptor(\Trip.startDate, order: .forward),
        SortDescriptor(\Trip.name, order: .forward)
    ]
)
```

### Dynamic Sort Switching

```swift
struct TripListView: View {
    @State private var sortOrder: SortOrder = .forward
    @State private var sortKey: TripSortKey = .name

    var body: some View {
        SortedTripList(sortKey: sortKey, sortOrder: sortOrder)
            .toolbar {
                Picker("Sort", selection: $sortKey) {
                    Text("Name").tag(TripSortKey.name)
                    Text("Date").tag(TripSortKey.date)
                    Text("Destination").tag(TripSortKey.destination)
                }
            }
    }
}

enum TripSortKey: String, CaseIterable {
    case name, date, destination
}

struct SortedTripList: View {
    @Query private var trips: [Trip]

    init(sortKey: TripSortKey, sortOrder: SortOrder) {
        let sortDescriptor: SortDescriptor<Trip> = switch sortKey {
        case .name: SortDescriptor(\Trip.name, order: sortOrder)
        case .date: SortDescriptor(\Trip.startDate, order: sortOrder)
        case .destination: SortDescriptor(\Trip.destination, order: sortOrder)
        }
        _trips = Query(sort: [sortDescriptor])
    }

    var body: some View {
        List(trips) { trip in
            TripRow(trip: trip)
        }
    }
}
```

---

## Sectioned Queries Pattern

On iOS 27.0+, SwiftData provides `sectionBy:` `@Query` macros and `SectionedResults<Element, String>` (plus `_items.sections` on `[Element]` queries). Both `KeyPath<Element, String>` and `KeyPath<Element, String?>` section keys produce `String` section titles (`nil` maps to `""`).

```swift
@available(iOS 27.0, *)
struct SectionedTripsView: View {
    @Query(sort: \Trip.name, sectionBy: \Trip.destination)
    private var tripSections: SectionedResults<Trip, String>

    var body: some View {
        List {
            ForEach(tripSections) { section in
                Section(section.title) {
                    ForEach(section) { trip in
                        TripRow(trip: trip)
                    }
                }
            }
        }
    }
}
```

For dynamic sectioned queries in `init`, configure `_trips = Query(filter: filter, sort: [sortDescriptor], sectionBy: sectionBy)` and read `_trips.sections`.

Build sectioned views manually for iOS 26 targets, custom grouping, or section keys derived from formatters/business logic.

### Using Dictionary Grouping

```swift
struct SectionedTripListView: View {
    @Query(sort: \Trip.startDate) private var trips: [Trip]
    @Environment(\.calendar) private var calendar

    private var sections: [(month: Date, trips: [Trip])] {
        let grouped = Dictionary(grouping: trips) { trip in
            calendar.dateInterval(of: .month, for: trip.startDate)?.start ?? trip.startDate
        }
        return grouped.sorted { $0.key < $1.key }.map { ($0.key, $0.value) }
    }

    var body: some View {
        List {
            ForEach(sections, id: \.month) { group in
                Section {
                    ForEach(group.trips) { trip in
                        TripRow(trip: trip)
                    }
                } header: {
                    Text(group.month, format: .dateTime.month(.wide).year())
                }
            }
        }
    }
}
```

Use month boundaries as keys so localized titles can change without reordering
the list alphabetically. For large result sets, measure the grouping work
and avoid recomputing it on unrelated view updates.

### Using Enum-Based Sections

```swift
enum TripStatus: String, CaseIterable {
    case upcoming = "Upcoming"
    case current = "Current"
    case past = "Past"
}

struct StatusSectionedView: View {
    @Query(sort: \Trip.startDate) private var trips: [Trip]
    let referenceDate: Date

    private func trips(for status: TripStatus) -> [Trip] {
        trips.filter { trip in
            switch status {
            case .upcoming: trip.startDate > referenceDate
            case .current: trip.startDate <= referenceDate && trip.endDate >= referenceDate
            case .past: trip.endDate < referenceDate
            }
        }
    }

    var body: some View {
        List {
            ForEach(TripStatus.allCases, id: \.self) { status in
                let sectionTrips = trips(for: status)
                if !sectionTrips.isEmpty {
                    Section(status.rawValue) {
                        ForEach(sectionTrips) { trip in
                            TripRow(trip: trip)
                        }
                    }
                }
            }
        }
    }
}
```

---

## Dynamic Query Switching

### Filter + Sort Controlled by Parent

```swift
struct TripBrowserView: View {
    @State private var searchText = ""
    @State private var showFavoritesOnly = false

    var body: some View {
        NavigationStack {
            FilteredTripList(
                searchText: searchText,
                favoritesOnly: showFavoritesOnly
            )
            .searchable(text: $searchText)
            .toolbar {
                Toggle("Favorites", isOn: $showFavoritesOnly)
            }
        }
    }
}

struct FilteredTripList: View {
    @Query private var trips: [Trip]

    init(searchText: String, favoritesOnly: Bool) {
        let predicate = #Predicate<Trip> { trip in
            (searchText.isEmpty || trip.name.localizedStandardContains(searchText))
            && (!favoritesOnly || trip.isFavorite == true)
        }
        _trips = Query(
            filter: predicate,
            sort: [SortDescriptor(\.startDate, order: .reverse)]
        )
    }

    var body: some View {
        List(trips) { trip in
            NavigationLink(trip.name) {
                TripDetailView(trip: trip)
            }
        }
    }
}
```

### Full Dynamic Descriptor

```swift
struct AdvancedTripList: View {
    @Query private var trips: [Trip]

    init<Value: Comparable>(
        destination: String?,
        minDate: Date?,
        sortKey: KeyPath<Trip, Value> & Sendable,
        ascending: Bool,
        limit: Int?
    ) {
        var descriptor = FetchDescriptor<Trip>(
            sortBy: [SortDescriptor(sortKey, order: ascending ? .forward : .reverse)]
        )

        switch (destination, minDate) {
        case let (destination?, minDate?):
            descriptor.predicate = #Predicate<Trip> { trip in
                trip.destination == destination && trip.startDate >= minDate
            }
        case let (destination?, nil):
            descriptor.predicate = #Predicate<Trip> { trip in
                trip.destination == destination
            }
        case let (nil, minDate?):
            descriptor.predicate = #Predicate<Trip> { trip in
                trip.startDate >= minDate
            }
        case (nil, nil):
            break
        }

        if let limit {
            descriptor.fetchLimit = limit
        }

        _trips = Query(descriptor)
    }

    var body: some View {
        List(trips) { trip in
            TripRow(trip: trip)
        }
    }
}
```

---

## Background Fetch Patterns with `@ModelActor`

### Basic Background Fetch

```swift
@ModelActor
actor TripDataHandler {
    func fetchUpcomingTrips(after referenceDate: Date) throws -> [PersistentIdentifier] {
        var descriptor = FetchDescriptor<Trip>(
            predicate: #Predicate<Trip> { $0.startDate > referenceDate },
            sortBy: [SortDescriptor(\Trip.startDate)]
        )
        descriptor.includePendingChanges = false
        return try modelContext.fetchIdentifiers(descriptor)
    }

    func fetchTripCount(destination: String) throws -> Int {
        let descriptor = FetchDescriptor<Trip>(
            predicate: #Predicate<Trip> { trip in
                trip.destination == destination
            }
        )
        return try modelContext.fetchCount(descriptor)
    }
}

// Usage from SwiftUI view
struct TripDashboardView: View {
    @Environment(\.modelContext) private var modelContext
    @State private var upcomingCount = 0

    var body: some View {
        Text("Upcoming: \(upcomingCount)")
            .task {
                let handler = TripDataHandler(
                    modelContainer: modelContext.container
                )
                upcomingCount = (try? await handler.fetchTripCount(
                    destination: "Paris"
                )) ?? 0
            }
    }
}
```

### Background Import with Progress

Use the `Sendable` `TripRecord` defined in the concurrency example. Each save
commits one batch, so report progress only after the save succeeds.

```swift
@ModelActor
actor ImportHandler {
    func importTrips(
        _ records: [TripRecord],
        progress: @Sendable (Int) -> Void
    ) throws -> Int {
        var imported = 0
        for record in records {
            let trip = Trip(
                name: record.name,
                destination: record.destination,
                startDate: record.startDate,
                endDate: record.endDate
            )
            modelContext.insert(trip)
            imported += 1

            if imported.isMultiple(of: 500) || imported == records.count {
                try modelContext.save()
                progress(imported)
            }
        }
        return imported
    }
}
```

### Resolving Identifiers on MainActor

`modelContext.model(for:)` is non-throwing and returns `any PersistentModel`.
When an identifier is absent from the context, `model(for:)` returns a
placeholder model carrying that identifier, so refetch with a predicate when
concurrent deletions can race with resolution.

```swift
@ModelActor
actor DuplicateFinder {
    func findDuplicateIDs() throws -> [PersistentIdentifier] {
        let all = try modelContext.fetch(FetchDescriptor<Trip>())
        var seen = Set<String>()
        var duplicateIDs: [PersistentIdentifier] = []
        for trip in all {
            if seen.contains(trip.name) {
                duplicateIDs.append(trip.persistentModelID)
            }
            seen.insert(trip.name)
        }
        return duplicateIDs
    }
}

struct DuplicateReviewView: View {
    @Environment(\.modelContext) private var modelContext
    @State private var duplicates: [Trip] = []

    var body: some View {
        List(duplicates) { trip in
            Text(trip.name)
        }
        .task {
            let handler = DuplicateFinder(modelContainer: modelContext.container)
            let ids = (try? await handler.findDuplicateIDs()) ?? []
            duplicates = ids.compactMap { id in
                modelContext.registeredModel(for: id)
                    ?? (modelContext.model(for: id) as? Trip)
            }
        }
    }
}
```

---

## Aggregate Queries

SwiftData does not provide built-in aggregate functions (SUM, AVG, etc.).
Compute aggregates using fetch + Swift computation.

### Count

```swift
let count = try modelContext.fetchCount(
    FetchDescriptor<Trip>(predicate: #Predicate { $0.isFavorite == true })
)
```

### Sum, Average, Min, Max

```swift
let trips = try modelContext.fetch(FetchDescriptor<Trip>())

let totalBudget = trips.reduce(0.0) { $0 + $1.budget }
let averageBudget = trips.isEmpty ? 0 : totalBudget / Double(trips.count)
let maxBudget = trips.map(\.budget).max() ?? 0
let minBudget = trips.map(\.budget).min() ?? 0
```

### Efficient Aggregates with Partial Fetch

Request just the budget, then sum the returned models in memory. Measure the fetch cost on the target store.

```swift
var descriptor = FetchDescriptor<Trip>()
descriptor.propertiesToFetch = [\.budget]
let trips = try modelContext.fetch(descriptor)
let total = trips.reduce(0.0) { $0 + $1.budget }
```

### Background Aggregate Computation

```swift
@ModelActor
actor StatsHandler {
    struct TripStats: Sendable {
        let totalCount: Int
        let favoriteCount: Int
        let averageDuration: TimeInterval
    }

    func computeStats() throws -> TripStats {
        let allTrips = try modelContext.fetch(FetchDescriptor<Trip>())
        let favoriteCount = try modelContext.fetchCount(
            FetchDescriptor<Trip>(predicate: #Predicate { $0.isFavorite == true })
        )

        let totalDuration = allTrips.reduce(0.0) { sum, trip in
            sum + trip.endDate.timeIntervalSince(trip.startDate)
        }
        let avgDuration = allTrips.isEmpty ? 0 : totalDuration / Double(allTrips.count)

        return TripStats(
            totalCount: allTrips.count,
            favoriteCount: favoriteCount,
            averageDuration: avgDuration
        )
    }
}
```

---

## Enumerate for Large Datasets

Use `enumerate` to walk results in batches. Keep the default
`allowEscapingMutations: false` for a read-only pass on a clean context.
Pass `true` when the closure leaves unsaved changes in the context.

```swift
try modelContext.enumerate(
    FetchDescriptor<Trip>(sortBy: [SortDescriptor(\Trip.startDate)]),
    batchSize: 1000,
    allowEscapingMutations: true
) { trip in
    trip.isProcessed = true
}
try modelContext.save()
```

`batchSize` controls how many models SwiftData fetches at a time. A context
can retain edited models across batches. Measure peak memory and split large
updates into separate saves when the operation allows partial progress.

---

## Real-Time and Remote Observation (iOS 27+)

Retain observers alongside the context or container they monitor. Recreate
them when that owner changes. Avoid constructing one on every `body` evaluation.

### `ResultsObserver<Element, SectionTitle>`

`ResultsObserver` tracks local edits in the same `ModelContext`, saves from other contexts in the container, and remote/CloudKit or cross-process changes matching a `FetchDescriptor` or filter/sort criteria. Use `Never` as `SectionTitle` for unsectioned results, or `String` with `sectionBy:` for sectioned results (`sections`, `element(at:)`, `indexPath(for:)`).

```swift
@available(iOS 27.0, *)
@MainActor
@Observable
final class TripFeedStore {
    let observer: ResultsObserver<Trip, Never>

    init(modelContext: ModelContext) throws {
        self.observer = try ResultsObserver<Trip, Never>(
            filterBy: #Predicate { $0.isFavorite },
            sortBy: [SortDescriptor(\.startDate)],
            modelContext: modelContext
        )
    }

    var trips: FetchResultsCollection<Trip> {
        observer.results
    }
}

@available(iOS 27.0, *)
func makeSectionedObserver(context: ModelContext) throws -> ResultsObserver<Trip, String> {
    try ResultsObserver<Trip, String>(
        sectionBy: \.destination,
        modelContext: context
    )
}
```

### `HistoryObserver`

`HistoryObserver` (`@Observable`, `Sendable`) listens for `ModelContainer` remote store changes incrementally via `historyTokens`, filtered by `observedModels` and `authors`, and increments `eventCounter` when relevant transactions arrive. Pair it with `fetchIdentifiers(_:)` or targeted fetches when widgets, app extensions, or background actors update the store.

```swift
@available(iOS 27, *)
func makeHistoryObserver(in container: ModelContainer) throws -> HistoryObserver {
    try HistoryObserver(observedModels: [Trip.self], modelContainer: container)
}

@available(iOS 27.0, *)
struct SyncBannerView: View {
    let historyObserver: HistoryObserver
    let refreshAction: () async -> Void

    var body: some View {
        Color.clear
            .task(id: historyObserver.eventCounter) {
                await refreshAction()
            }
    }
}
```

`.task(id:)` runs once on appearance, then restarts as the counter changes. Make refreshes idempotent and handle cancellation. The counter indicates that changes exist. Use history tokens for incremental processing.

[ResultsObserver](https://sosumi.ai/documentation/swiftdata/resultsobserver) · [HistoryObserver](https://sosumi.ai/documentation/swiftdata/historyobserver)
