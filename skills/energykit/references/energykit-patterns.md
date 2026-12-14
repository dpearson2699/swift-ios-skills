# EnergyKit Extended Patterns

Use these examples for venue selection, live guidance, EV charging history,
HVAC transitions and retry handling.

## Contents

- [Full App Architecture](#full-app-architecture)
- [EV Charging Session Manager](#ev-charging-session-manager)
- [EV Charging Status](#ev-charging-status)
- [HVAC Control Manager](#hvac-control-manager)
- [SwiftUI Energy Dashboard](#swiftui-energy-dashboard)
- [Insight Data Visualization](#insight-data-visualization)
- [Error Handling Strategies](#error-handling-strategies)
- [Venue Discovery Flow](#venue-discovery-flow)

## Full App Architecture

Let SwiftUI own the lifetime of discovery and the selected venue's guidance
stream. Keep the venue choice across refreshes if the site still exists.
Clear the previous forecast immediately when selection changes. The
dashboard uses `.shift` for an EV. Choose `.reduce` for HVAC setback.

```swift
import EnergyKit
import Foundation
import Observation

enum VenueLoadState {
    case loading
    case loaded([EnergyVenue])
    case empty
    case unavailable(String)
    case failed(String)
}

@Observable
@MainActor
final class EnergyManager {
    private(set) var venueState: VenueLoadState = .loading
    private(set) var currentGuidance: ElectricityGuidance?
    private(set) var guidanceError: String?
    var selectedVenueID: UUID? {
        didSet {
            if oldValue != selectedVenueID { clearGuidance() }
        }
    }

    func loadVenues() async {
        guard #available(iOS 26.1, *) else {
            venueState = .unavailable("Venue discovery requires iOS 26.1 or later.")
            return
        }
        venueState = .loading
        clearGuidance()
        do {
            let venues = try await EnergyVenue.venues()
            try Task.checkCancellation()
            if !venues.contains(where: { $0.id == selectedVenueID }) {
                selectedVenueID = venues.first?.id
            }
            venueState = venues.isEmpty ? .empty : .loaded(venues)
        } catch {
            guard !Task.isCancelled else { return }
            switch error {
            case EnergyKitError.unsupportedRegion, EnergyKitError.locationServicesDenied,
                 EnergyKitError.venueUnavailable:
                venueState = .unavailable(error.localizedDescription)
            default:
                venueState = .failed(error.localizedDescription)
            }
        }
    }

    func observeGuidance(for venueID: UUID) async {
        guard !Task.isCancelled, selectedVenueID == venueID else { return }
        clearGuidance()
        let query = ElectricityGuidance.Query(suggestedAction: .shift)
        let service = ElectricityGuidance.sharedService
        do {
            for try await guidance in service.guidance(using: query, at: venueID) {
                guard !Task.isCancelled, selectedVenueID == venueID else { return }
                guard guidance.energyVenueID == venueID else { continue }
                currentGuidance = guidance
            }
            guard !Task.isCancelled, selectedVenueID == venueID else { return }
            if currentGuidance == nil { guidanceError = "No forecast available." }
        } catch {
            guard !Task.isCancelled, selectedVenueID == venueID else { return }
            currentGuidance = nil
            guidanceError = error.localizedDescription
        }
    }

    private func clearGuidance() {
        currentGuidance = nil
        guidanceError = nil
    }
}
```

## EV Charging Session Manager

Bind each queue to the venue and device that requested guidance. Keep it
alive when the UI changes venue. Create one session per charging cycle and
a separate one for discharging. Pass the forecast used for the reading and
whether the device followed it, including overrides.

[`submitEvents(_:)`](https://sosumi.ai/documentation/energykit/energyvenue/submitevents(_:))
takes a single concrete element type. A queue can *store* heterogeneous
events. To submit them, open the first value as a generic `Event` and
batch only consecutive values of that type. A load, a status and a load
therefore produce three calls in order. Each successful call removes
only its own prefix, including when new readings arrive during submission.

```swift
import EnergyKit
import Foundation

enum LoadSessionError: Error {
    case invalidTransition
    case invalidMeasurement
    case wrongSource
    case outOfOrder
}

enum LoadSessionPhase {
    case notStarted, active, ended
}

@MainActor
final class LoadEventQueue {
    let venue: EnergyVenue
    private var pending: [any ElectricalLoadEventProtocol] = []
    private var lastTimestamp: Date?
    private var activeFlush: Task<Void, any Error>?

    init(venue: EnergyVenue) {
        self.venue = venue
    }

    var hasPendingEvents: Bool { !pending.isEmpty }

    func enqueue(_ event: any ElectricalLoadEventProtocol, at timestamp: Date) throws {
        if let lastTimestamp, timestamp < lastTimestamp {
            throw LoadSessionError.outOfOrder
        }
        pending.append(event)
        lastTimestamp = timestamp
    }

    func flush() async throws {
        try Task.checkCancellation()
        if let activeFlush { return try await activeFlush.value }
        guard !pending.isEmpty else { return }

        let task = Task {
            defer { activeFlush = nil }
            while let first = pending.first {
                let count = try await submitPrefix(startingWith: first)
                pending.removeFirst(count)
            }
        }
        activeFlush = task
        try await task.value
    }

    private func submitPrefix<Event: ElectricalLoadEventProtocol>(
        startingWith first: Event
    ) async throws -> Int {
        var batch = [first]
        for next in pending.dropFirst() {
            guard let event = next as? Event else { break }
            batch.append(event)
        }

        var retries = 0
        while true {
            do {
                try await venue.submitEvents(batch)
                return batch.count
            } catch {
                guard #available(iOS 26.1, *),
                      error as? EnergyKitError == .rateLimitExceeded,
                      retries < 2 else { throw error }
                try await Task.sleep(for: .seconds(1 << retries))
                retries += 1
            }
        }
    }
}
```

The following `record` method validates and queues a reading synchronously.
Call `try await session.flushPendingEvents()` promptly after recording.
If a flush fails, the reading is already queued. Never record it a second
time. A failed final submission leaves the session closed to new load
readings. Keep it until `hasPendingEvents` becomes `false`.

```swift
struct EVReading {
    let timestamp: Date
    let stateOfCharge: Int
    let power: Measurement<UnitPower>
    let energy: Measurement<UnitEnergy>
    let estimatedRange: Measurement<UnitLength>?
    let batteryTemperature: Measurement<UnitTemperature>?
}

@MainActor
final class EVChargingSession {
    let sessionID: UUID
    let deviceID: String
    let deviceName: String
    let direction: ElectricityFlowDirection
    private var phase: LoadSessionPhase = .notStarted
    private var previousEnergy = Measurement(value: 0, unit: UnitEnergy.EnergyKit.milliwattHours)
    private let queue: LoadEventQueue

    init(
        venue: EnergyVenue,
        deviceID: String,
        deviceName: String,
        direction: ElectricityFlowDirection = .imported,
        sessionID: UUID = UUID()
    ) {
        self.sessionID = sessionID
        self.deviceID = deviceID
        self.deviceName = deviceName
        self.direction = direction
        self.queue = LoadEventQueue(venue: venue)
    }

    var hasPendingEvents: Bool { queue.hasPendingEvents }

    func flushPendingEvents() async throws { try await queue.flush() }

    func record(
        _ state: ElectricVehicleLoadEvent.Session.State,
        reading: EVReading,
        guidance: ElectricityGuidance,
        wasFollowingGuidance: Bool
    ) throws {
        guard guidance.energyVenueID == queue.venue.id else { throw LoadSessionError.wrongSource }
        let convertedPower = reading.power.converted(to: .milliwatts)
        let convertedEnergy = reading.energy.converted(to: .EnergyKit.milliwattHours)
        guard (0...100).contains(reading.stateOfCharge),
              convertedPower.value.isFinite, convertedPower.value >= 0,
              convertedEnergy.value.isFinite, convertedEnergy.value >= 0 else {
            throw LoadSessionError.invalidMeasurement
        }
        switch (phase, state) {
        case (.notStarted, .begin), (.active, .active), (.active, .end): break
        default: throw LoadSessionError.invalidTransition
        }
        let cumulative = state == .begin
            ? Measurement(value: 0, unit: UnitEnergy.EnergyKit.milliwattHours)
            : convertedEnergy
        guard cumulative >= previousEnergy else { throw LoadSessionError.invalidMeasurement }

        let session = ElectricVehicleLoadEvent.Session(
            id: sessionID,
            state: state,
            guidanceState: .init(
                wasFollowingGuidance: wasFollowingGuidance,
                guidanceToken: guidance.guidanceToken
            )
        )
        let power = state == .active ? convertedPower : Measurement(value: 0, unit: .milliwatts)
        let energy = Measurement(value: cumulative.value.rounded(), unit: UnitEnergy.EnergyKit.milliwattHours)
        let event: ElectricVehicleLoadEvent
        if #available(iOS 27.0, *) {
            let metrics: ElectricVehicleLoadEvent.ElectricalMeasurement.PerformanceMetrics? =
                if reading.estimatedRange != nil || reading.batteryTemperature != nil {
                    .init(estimatedRange: reading.estimatedRange, batteryTemperature: reading.batteryTemperature)
                } else {
                    nil
                }
            event = ElectricVehicleLoadEvent(
                timestamp: reading.timestamp,
                measurement: .init(
                    stateOfCharge: reading.stateOfCharge, direction: direction,
                    power: power, energy: energy, performanceMetrics: metrics
                ),
                session: session,
                device: .init(id: deviceID, name: deviceName, type: .electricVehicle)
            )
        } else {
            event = ElectricVehicleLoadEvent(
                timestamp: reading.timestamp,
                measurement: .init(
                    stateOfCharge: reading.stateOfCharge, direction: direction,
                    power: power, energy: energy
                ),
                session: session,
                deviceID: deviceID
            )
        }
        try queue.enqueue(event, at: reading.timestamp)
        previousEnergy = cumulative
        phase = state == .end ? .ended : .active
    }
}
```

Send `.active` readings about every 15 minutes during steady charging and on
significant changes. Energy accumulates from `.begin` through the final
reading. Supply the final state of charge and total energy at `.end`.

- **Rate limits** get two retries after one and two seconds in this example.
  Other failures propagate. Stop automatic delivery on `.invalidLoadEvent`
  and inspect the source, measurements and state sequence before resuming.
  A bad event blocks later events in its queue.
- **Cancellation** before flushing leaves the batch queued. The shared
  task finishes independently of any one caller cancelling its wait.
- **Persistence** requires saving the `Codable` events, their concrete types,
  venue, ordering and session state before submission. This example keeps
  them in memory. Delete durable entries only after success. Apple provides
  no documented deduplication guarantee after an ambiguous failure.

## EV Charging Status

Use status snapshots on iOS 27+ to explain why charging is idle or active.
For a car waiting for cleaner energy, use its actual target and schedule.
Before a load session begins, leave `sessionIdentifier` unset. Supply the
matching ID when associating a snapshot with a session. Convert current
battery energy to `.EnergyKit.milliwattHours` before constructing
`ElectricVehicleStatusEvent`, and keep state and target charge within
`0...100`.

```swift
@available(iOS 27.0, *)
func makeEVIdleStatus(
    venueID: UUID,
    device: ElectricalLoadDevice,
    observedAt: Date,
    stateOfCharge: Int,
    batteryEnergy: Measurement<UnitEnergy>,
    targetStateOfCharge: Int,
    scheduledStartTime: Date,
    estimatedCompletionTime: Date,
    estimatedRange: Measurement<UnitLength>? = nil,
    estimatedRangeAtTarget: Measurement<UnitLength>? = nil,
    sessionIdentifier: UUID? = nil
) throws -> ElectricVehicleStatusEvent {
    let energy = batteryEnergy.converted(to: .EnergyKit.milliwattHours)
    guard (0...100).contains(stateOfCharge),
          (0...100).contains(targetStateOfCharge),
          energy.value.isFinite, energy.value >= 0 else {
        throw LoadSessionError.invalidMeasurement
    }
    let target = ElectricVehicleStatusEvent.ChargingTarget(
        stateOfCharge: targetStateOfCharge,
        estimatedCompletionTime: estimatedCompletionTime,
        scheduledStartTime: scheduledStartTime,
        estimatedRangeAtTarget: estimatedRangeAtTarget
    )
    return ElectricVehicleStatusEvent(
        timestamp: observedAt,
        device: device,
        venueID: venueID,
        status: .chargingIdle(.waitingForCleanerEnergy),
        stateOfCharge: stateOfCharge,
        energy: energy,
        estimatedRange: estimatedRange,
        chargingTarget: target,
        sessionIdentifier: sessionIdentifier
    )
}

@available(iOS 27.0, *)
extension EVChargingSession {
    func recordStatus(_ status: ElectricVehicleStatusEvent) throws {
        guard status.venueID == queue.venue.id, status.deviceID == deviceID,
              status.sessionIdentifier == nil || status.sessionIdentifier == sessionID else {
            throw LoadSessionError.wrongSource
        }
        try queue.enqueue(status, at: status.timestamp)
    }
}
```

The charging-history article shows a mixed `[any ElectricalLoadEventProtocol]`
argument. That call fails to compile against the iOS 27.2 SDK. This queue
submits `[ElectricVehicleLoadEvent]` and `[ElectricVehicleStatusEvent]`
separately. A failed status batch leaves earlier acknowledged loads removed.

## HVAC Control Manager

Use the same queue for one active heating or cooling cycle. Map each stage
to relative power, with 100 for maximum consumption or an active single-stage
unit. Record the first positive stage as `.begin` and each subsequent stage
change as `.active`. Returning to zero ends the cycle. Skip idle samples
and start a new session for the next cycle.

```swift
@MainActor
final class HVACSession {
    let sessionID: UUID
    let deviceID: String
    let deviceName: String
    private var phase: LoadSessionPhase = .notStarted
    private let queue: LoadEventQueue

    init(venue: EnergyVenue, deviceID: String, deviceName: String, sessionID: UUID = UUID()) {
        self.sessionID = sessionID
        self.deviceID = deviceID
        self.deviceName = deviceName
        self.queue = LoadEventQueue(venue: venue)
    }

    var hasPendingEvents: Bool { queue.hasPendingEvents }

    func flushPendingEvents() async throws { try await queue.flush() }

    func recordStageChange(
        stage: Int,
        timestamp: Date,
        guidance: ElectricityGuidance,
        wasFollowingGuidance: Bool
    ) throws {
        guard guidance.energyVenueID == queue.venue.id else { throw LoadSessionError.wrongSource }
        guard (0...100).contains(stage) else { throw LoadSessionError.invalidMeasurement }
        guard phase != .ended, phase == .active || stage > 0 else {
            throw LoadSessionError.invalidTransition
        }
        let state: ElectricHVACLoadEvent.Session.State =
            if stage == 0 { .end } else if phase == .notStarted { .begin } else { .active }
        let session = ElectricHVACLoadEvent.Session(
            id: sessionID,
            state: state,
            guidanceState: .init(
                wasFollowingGuidance: wasFollowingGuidance,
                guidanceToken: guidance.guidanceToken
            )
        )
        let measurement = ElectricHVACLoadEvent.ElectricalMeasurement(stage: stage)
        let event: ElectricHVACLoadEvent
        if #available(iOS 27.0, *) {
            event = ElectricHVACLoadEvent(
                timestamp: timestamp,
                measurement: measurement,
                session: session,
                device: .init(id: deviceID, name: deviceName, type: .hvac)
            )
        } else {
            event = ElectricHVACLoadEvent(
                timestamp: timestamp, measurement: measurement, session: session, deviceID: deviceID
            )
        }
        try queue.enqueue(event, at: timestamp)
        phase = state == .end ? .ended : .active
    }
}
```

Call `try await session.flushPendingEvents()` after recording a transition. Retain a closed
session with pending events until its final batch succeeds.

## SwiftUI Energy Dashboard

The selected venue and retry count identify the stream. Leaving the
loaded view cancels observation. The lowest rating identifies a useful
interval. Check the duration needed before promising a complete charge.

```swift
import EnergyKit
import SwiftUI

struct EnergyDashboardView: View {
    @State private var manager = EnergyManager()
    @State private var reload = 0
    @State private var retry = 0

    private struct StreamID: Equatable {
        let venueID: UUID
        let attempt: Int
    }

    var body: some View {
        List {
            switch manager.venueState {
            case .loading:
                ProgressView("Loading venues")
            case .empty:
                Text("Set up a home in the Home app, then check again.")
                Button("Check again") { reload += 1 }
            case .unavailable(let message):
                Text(message)
                if #available(iOS 26.1, *) {
                    Button("Check again") { reload += 1 }
                }
            case .failed(let message):
                Text("Could not load venues. \(message)")
                Button("Retry") { reload += 1 }
            case .loaded(let venues):
                VenuePickerSection(venues: venues, selection: $manager.selectedVenueID)
                if let id = manager.selectedVenueID {
                    forecast
                        .task(id: StreamID(venueID: id, attempt: retry)) {
                            await manager.observeGuidance(for: id)
                        }
                }
                Button("Refresh venues") { reload += 1 }
            }
        }
        .task(id: reload) { await manager.loadVenues() }
    }

    private var forecast: some View {
        Section("Guidance") {
            if let message = manager.guidanceError {
                Text(message)
                Button("Retry guidance") { retry += 1 }
            } else if let guidance = manager.currentGuidance {
                if let best = guidance.values.min(by: { $0.rating < $1.rating }) {
                    Text(best.interval.start..<best.interval.end, format: .interval.hour().minute())
                    LabeledContent("Rating", value: best.rating, format: .number.precision(.fractionLength(2)))
                } else {
                    Text("No suggested intervals.")
                }
                if guidance.options.contains(.guidanceIncorporatesRatePlan) {
                    Text("Includes the electricity rate plan.")
                } else if guidance.options.contains(.locationHasRatePlan) {
                    Text("Rate plan available for this venue.")
                }
            } else {
                ProgressView("Waiting for guidance")
            }
        }
    }
}
```

## Insight Data Visualization

Prepare insight records for chart display.
`dataByGridCleanliness` is iOS/iPadOS 26.1+, so keep the chart model optional
and guard access when supporting 26.0.

```swift
struct InsightDataPoint: Identifiable {
    let id = UUID()
    let date: Date
    let energy: Double  // kWh
    let cleanerEnergy: Double?
    let lessCleanEnergy: Double?
}

func processInsightRecords(
    _ records: [ElectricityInsightRecord<Measurement<UnitEnergy>>]
) -> [InsightDataPoint] {
    records.compactMap { record in
        guard let total = record.totalEnergy else { return nil }

        let cleanliness: (cleaner: Double?, lessClean: Double?)
        if #available(iOS 26.1, *) {
            cleanliness = (
                record.dataByGridCleanliness?.cleaner?
                    .converted(to: .kilowattHours).value,
                record.dataByGridCleanliness?.lessClean?
                    .converted(to: .kilowattHours).value
            )
        } else {
            cleanliness = (nil, nil)
        }

        return InsightDataPoint(
            date: record.range.start,
            energy: total.converted(to: .kilowattHours).value,
            cleanerEnergy: cleanliness.cleaner,
            lessCleanEnergy: cleanliness.lessClean
        )
    }
}
```

## Error Handling Strategies

For a one-time forecast, retry transient errors with a bounded delay.
Propagate the final error. An empty stream returns `nil` immediately.

```swift
import EnergyKit
import Foundation

func fetchGuidanceWithRetry(
    venueID: UUID,
    action: ElectricityGuidance.SuggestedAction = .shift
) async throws -> ElectricityGuidance? {
    let query = ElectricityGuidance.Query(suggestedAction: action)
    let service = ElectricityGuidance.sharedService
    var retries = 0
    while true {
        try Task.checkCancellation()
        do {
            for try await guidance in service.guidance(using: query, at: venueID) {
                try Task.checkCancellation()
                if guidance.energyVenueID == venueID { return guidance }
            }
            try Task.checkCancellation()
            return nil
        } catch let error as EnergyKitError {
            guard retries < 2 else { throw error }
            switch error {
            case .serviceUnavailable, .rateLimitExceeded:
                retries += 1
                try await Task.sleep(for: .seconds(1 << retries))
            default:
                throw error
            }
        }
    }
}
```

## Venue Discovery Flow

The dashboard uses the selected ID as the picker tag. Keep the site name
visible when there is only one option. On a failed lookup show the error
and preserve the last selection for the next successful refresh.

```swift
import EnergyKit
import SwiftUI

struct VenuePickerSection: View {
    let venues: [EnergyVenue]
    @Binding var selection: UUID?

    var body: some View {
        Section("Venue") {
            if venues.count > 1 {
                Picker("Home", selection: $selection) {
                    ForEach(venues) { venue in
                        Text(venue.name).tag(Optional(venue.id))
                    }
                }
            } else if let venue = venues.first {
                LabeledContent("Home", value: venue.name)
            }
        }
    }
}
```
