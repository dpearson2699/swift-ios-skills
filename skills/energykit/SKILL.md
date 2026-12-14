---
name: energykit
description: "Query grid electricity forecasts and submit load events using EnergyKit to help users optimize home electricity usage. Use when building smart home apps, EV charger controls, HVAC scheduling, or energy management dashboards that guide users to use power during cleaner or cheaper grid periods."
---

# EnergyKit

Use grid cleanliness and cost guidance to shift or reduce managed-device load.
For managed-device insights, submit the device's real load events promptly.

## Contents

- [Setup](#setup)
- [Core Concepts](#core-concepts)
- [Querying Electricity Guidance](#querying-electricity-guidance)
- [Working with Guidance Values](#working-with-guidance-values)
- [Energy Venues](#energy-venues)
- [Submitting Load Events](#submitting-load-events)
- [Electricity Insights](#electricity-insights)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Setup

### Entitlements and Version Split

| Runtime | Load-event device API | Capabilities |
|---|---|---|
| iOS/iPadOS 26.x | `deviceID:` compatibility initializer | EnergyKit |
| iOS/iPadOS 27+ | `ElectricalLoadDevice`, `PerformanceMetrics` and `ElectricVehicleStatusEvent` | EnergyKit (plus EnergyKit LoadEvents for Home app integration) |

All EnergyKit use requires `com.apple.developer.energykit`; enable the EnergyKit
capability on the app target. On iOS/iPadOS 27+, add the EnergyKit LoadEvents
capability (`com.apple.developer.energykit.loadevents-experience`) only when the
app needs device names, energy context, activity logs, historical charts, or
trend notifications in the Home app. That Home experience requires both
capabilities. Missing permission can surface as `EnergyKitError.permissionDenied`.

### Import

```swift
import EnergyKit
```

Guidance, load submission and base insight queries start on iOS and iPadOS
26.0. Venue discovery, grid cleanliness breakdowns and the errors
`.unsupportedRegion`, `.locationServicesDenied` and `.rateLimitExceeded`
start in 26.1. Apple currently documents electricity guidance for the
contiguous United States. Keep manual controls available elsewhere.

## Core Concepts

EnergyKit provides two main capabilities:

1. **Electricity Guidance** -- time-weighted forecasts telling apps when
   electricity is cleaner and, when rate data is available, less expensive
2. **Load Events** -- telemetry from managed devices (EV chargers, HVAC)
   submitted by the same device/app that requested guidance so EnergyKit can
   generate insights

### Key Types

| Type | Role |
|---|---|
| `ElectricityGuidance` | Forecast data with weighted time intervals |
| `ElectricityGuidance.Service` | Interface for obtaining guidance data |
| `ElectricityGuidance.Query` | Query specifying shift or reduce action |
| `ElectricityGuidance.Value` | A time interval with a rating (0.0-1.0) |
| `EnergyVenue` | A physical location (home) registered for energy management |
| `ElectricVehicleLoadEvent` | Load event for EV charger telemetry |
| `ElectricHVACLoadEvent` | Load event for HVAC system telemetry |
| `ElectricalLoadDevice` | Stable device ID, display name and type for load and status events on iOS 27+ |
| `ElectricVehicleStatusEvent` | A point-in-time charger or vehicle state with an optional charging target (iOS 27+) |
| `ElectricVehicleLoadEvent.ElectricalMeasurement.PerformanceMetrics` | Optional estimated range and battery temperature (iOS 27+) |
| `ElectricityInsightService` | Service for querying energy/runtime insights |
| `ElectricityInsightRecord` | Historical energy or runtime data, optionally broken down by tariff or 26.1+ grid cleanliness |
| `ElectricityInsightQuery` | Query for historical insight data |

### Suggested Actions

| Action | Use Case |
|---|---|
| `.shift` | Devices that can move consumption to a different time (EV charging) |
| `.reduce` | Devices that can lower consumption without stopping (HVAC setback) |

## Querying Electricity Guidance

Consume the stream on the requesting device. Keep the forecast and token
together for attribution. Avoid logging tokens or household identifiers.

```swift
import EnergyKit
import Foundation

func observeGuidance(
    venueID: UUID,
    apply: (ElectricityGuidance) -> Void
) async throws {
    let query = ElectricityGuidance.Query(suggestedAction: .shift)
    let service = ElectricityGuidance.sharedService
    for try await guidance in service.guidance(using: query, at: venueID) {
        try Task.checkCancellation()
        if guidance.energyVenueID == venueID { apply(guidance) }
    }
}
```

## Working with Guidance Values

Each `ElectricityGuidance.Value` has an interval and a rating from 0 to 1.
Lower ratings identify preferable times. Fit the required charge duration
inside the person's available window before scheduling. Any cutoff used to
label a time as good is an app decision.

```swift
// Find the best time to charge
func bestChargingWindow(
    in values: [ElectricityGuidance.Value]
) -> ElectricityGuidance.Value? {
    values.min(by: { $0.rating < $1.rating })
}

func goodWindows(
    in values: [ElectricityGuidance.Value],
    threshold: Double = 0.3
) -> [ElectricityGuidance.Value] {
    values.filter { $0.rating <= threshold }
}
```

### Displaying Guidance in SwiftUI

```swift
import SwiftUI
import EnergyKit

struct GuidanceTimelineView: View {
    let values: [ElectricityGuidance.Value]

    var body: some View {
        List(values, id: \.interval.start) { value in
            HStack {
                VStack(alignment: .leading) {
                    Text(value.interval.start, style: .time)
                    Text(value.interval.end, style: .time)
                        .foregroundStyle(.secondary)
                }
                Spacer()
                RatingIndicator(rating: value.rating)
            }
        }
    }
}

struct RatingIndicator: View {
    let rating: Double

    var color: Color {
        if rating <= 0.3 { return .green }
        if rating <= 0.6 { return .yellow }
        return .red
    }

    var label: String {
        if rating <= 0.3 { return "Good" }
        if rating <= 0.6 { return "Fair" }
        return "Avoid"
    }

    var body: some View {
        Text(label)
            .padding(.horizontal)
            .padding(.vertical)
            .background(color.opacity(0.2))
            .foregroundStyle(color)
            .clipShape(Capsule())
    }
}
```

## Energy Venues

Discover sites with [`EnergyVenue.venues()`](https://sosumi.ai/documentation/energykit/energyvenue/venues())
on iOS and iPadOS 26.1+. A lookup by venue or Home ID can throw
`EnergyKitError.venueUnavailable`. On 26.0 without a known venue, skip
grid scheduling and leave manual controls available. Only a successful
empty list means discovery found no sites.

```swift
import EnergyKit
import Foundation

@available(iOS 26.1, *)
func listVenues() async throws -> [EnergyVenue] {
    try await EnergyVenue.venues()
}

@available(iOS 26.1, *)
func fetchVenue(id: UUID) async throws -> EnergyVenue {
    try await EnergyVenue.venue(for: id)
}

@available(iOS 26.1, *)
func fetchVenue(matchingHomeID homeID: UUID) async throws -> EnergyVenue {
    try await EnergyVenue.venue(matchingHomeUniqueIdentifier: homeID)
}
```

### Venue Properties

An existing `EnergyVenue` exposes `id` and `name` from 26.0. Use the ID for
guidance and the name for display. Keep the original venue with pending
events even after the person switches sites.

## Submitting Load Events

Use the guidance returned for the selected venue. The same app and device
that requested it must submit the events. Keep the real `guidanceToken`
even if the user overrides the schedule. Set
[`wasFollowingGuidance`](https://sosumi.ai/documentation/energykit/electricvehicleloadevent/session-swift.struct/guidancestate-swift.struct/wasfollowingguidance)
to reflect what the device did at the time of the reading. If no token
exists, fetch guidance before creating load events.

### EV Charger Load Events

Assign one session ID per cycle. Charging (`.imported`) and discharging
(`.exported`) need separate sessions even when they overlap.

Convert [power](https://sosumi.ai/documentation/energykit/electricvehicleloadevent/electricalmeasurement/power)
to `.milliwatts` and [energy](https://sosumi.ai/documentation/energykit/electricvehicleloadevent/electricalmeasurement/energy)
to `.EnergyKit.milliwattHours` before constructing events on either OS path.
Passing kW or kWh can trap during initialization, even for zero. A `catch`
around submission cannot recover. For example, 7 kW becomes 7,000,000 mW,
and 3.5 kWh becomes 3,500,000 mWh.

Validate finite, nonnegative measurements and charge percentages in `0...100`.
Round cumulative load energy to the nearest mWh. It starts at zero and
cannot decrease during the session. On iOS 27+, [status energy](https://sosumi.ai/documentation/energykit/electricvehiclestatusevent/energy)
reports the battery's stored energy at that instant.

```swift
import EnergyKit
import Foundation

enum EVEventError: Error {
    case invalidStateOfCharge
}

@available(iOS 27.0, *)
func makeEVBeginEvent(
    sessionID: UUID,
    device: ElectricalLoadDevice,
    guidance: ElectricityGuidance,
    wasFollowingGuidance: Bool,
    stateOfCharge: Int,
    timestamp: Date
) throws -> ElectricVehicleLoadEvent {
    guard (0...100).contains(stateOfCharge) else {
        throw EVEventError.invalidStateOfCharge
    }
    let session = ElectricVehicleLoadEvent.Session(
        id: sessionID,
        state: .begin,
        guidanceState: .init(
            wasFollowingGuidance: wasFollowingGuidance,
            guidanceToken: guidance.guidanceToken
        )
    )
    let measurement = ElectricVehicleLoadEvent.ElectricalMeasurement(
        stateOfCharge: stateOfCharge,
        direction: .imported,
        power: .init(value: 0, unit: .milliwatts),
        energy: .init(value: 0, unit: .EnergyKit.milliwattHours),
        performanceMetrics: nil
    )
    return ElectricVehicleLoadEvent(
        timestamp: timestamp, measurement: measurement, session: session, device: device
    )
}
```

For range and battery temperature telemetry, the `deviceID:` compatibility
branch on iOS 26.x and queued submission, use the
[EV session manager](references/energykit-patterns.md#ev-charging-session-manager).

### HVAC Load Events

Use one session per heating or cooling cycle. Map each
[stage](https://sosumi.ai/documentation/energykit/electrichvacloadevent/electricalmeasurement/stage)
to relative power on a 0–100 scale. A single-stage unit can report 100
while active. End the cycle at idle and skip idle samples between cycles.
See the [HVAC session manager](references/energykit-patterns.md#hvac-control-manager).

### Session States

| State | EV | HVAC |
|---|---|---|
| `.begin` | Zero power and energy, measured state of charge | First active stage |
| `.active` | Cumulative energy about every 15 minutes plus changes such as pauses, user actions or power shifts | Each heating or cooling stage change |
| `.end` | Zero power, final state of charge and cumulative energy | Stage 0 on return to idle |

Submit promptly. Retain the original events, timestamps, IDs and venue
until each batch succeeds. On iOS 26.1+, retry `.rateLimitExceeded` with
bounded exponential backoff. Investigate `.invalidLoadEvent` before proceeding.

### EV Charging Status Events (iOS 27+)

Use `.chargerPluggedIn`, `.chargingIdle(reason)`, `.chargingActive(reason)`
and `.chargerUnplugged` to explain transitions. A car waiting for cleaner
energy can report its actual schedule and target before power flows.
These snapshots complement the load history. Submit load and status values
in separate concrete arrays in time order. See the
[charging status example](references/energykit-patterns.md#ev-charging-status).

## Electricity Insights

Query historical energy and runtime data from the managed device’s submitted EnergyKit load events. MetricKit reports app metrics. An empty `ElectricityInsightQuery.Options` returns totals only. Request `.cleanliness` or `.tariff` when the UI needs that breakdown.

Pass a calendar week for this hourly query. Keep the stream on `ElectricityInsightService` with an `isolated` parameter because the SDK’s records are non-`Sendable`. Extract the values needed by the UI before leaving the actor.

```swift
nonisolated struct HourlyEnergy: Sendable {
    let interval: DateInterval
    let total: Measurement<UnitEnergy>?
    let cleaner: Measurement<UnitEnergy>?
}

func queryEnergyInsights(
    deviceID: String,
    venueID: UUID,
    range: DateInterval,
    service: isolated ElectricityInsightService = .shared
) async throws -> [HourlyEnergy] {
    let query = ElectricityInsightQuery(
        options: [.cleanliness],
        range: range,
        granularity: .hourly,
        flowDirection: .imported
    )
    let stream = try await service.energyInsights(
        forDeviceID: deviceID, using: query, atVenue: venueID
    )

    var hours: [HourlyEnergy] = []
    for await record in stream {
        try Task.checkCancellation()
        let cleaner: Measurement<UnitEnergy>?
        if #available(iOS 26.1, *) {
            cleaner = record.dataByGridCleanliness?.cleaner
        } else {
            cleaner = nil
        }
        hours.append(HourlyEnergy(interval: record.range, total: record.totalEnergy, cleaner: cleaner))
    }
    try Task.checkCancellation()
    return hours
}
```

Use `runtimeInsights(forDeviceID:using:atVenue:)` for runtime data. The minimum range is a calendar week for hourly results, a calendar month for daily results, six months for weekly results and a calendar year for monthly or yearly results. See [insight visualization](references/energykit-patterns.md#insight-data-visualization) for display units and missing values.

## Common Mistakes

| Mistake | Fix |
|---|---|
| Querying before capability setup | Verify the EnergyKit entitlement and handle `.permissionDenied`. |
| Assuming every region has guidance | Apple currently documents guidance only in the contiguous US; handle unsupported-region and unavailable venue/guidance states. |
| Fabricating or discarding the guidance token | Persist the real token on the requesting device and submit that token with its load events. |
| Rebuilding a failed batch | Retain each event with its original measurement time, ID, session and venue until acknowledged. |
| Passing `.kilowatts` or `.kilowattHours` to EV events | Convert power to `.milliwatts` and energy to `.EnergyKit.milliwattHours` before constructing load or status events, round cumulative load mWh, and validate charge percentages in `0...100`. |
| Using `deviceID:` as the current default | Use iOS/iPadOS 27+ `ElectricalLoadDevice` and `device:`; keep `deviceID:` only for the 26.x runtime branch. |
| Using a hardcoded venue ID | Discover venues on 26.1+ and let the person choose the intended site. |

## Review Checklist

- [ ] Base EnergyKit capability is present; iOS/iPadOS 27+ Home integration also has EnergyKit LoadEvents
- [ ] Region, permission, venue discovery, unavailable guidance, and service errors are handled
- [ ] Real guidance tokens stay with the requesting device/app and its submitted load events
- [ ] iOS/iPadOS 27+ uses `ElectricalLoadDevice`/`device:`; `deviceID:` is isolated to 26.x compatibility
- [ ] `.begin → .active → .end` uses one session ID and the correct cadence. Typed batches preserve order and identity across failures and cap rate-limit retries.
- [ ] EV power uses mW and energy uses mWh. Check cumulative session readings, battery snapshots and target percentages independently.
- [ ] Ratings/actions are interpreted correctly; insight options, availability, granularity, and minimum ranges match the UI
- [ ] MetricKit telemetry is not substituted for EnergyKit load events or insights

## References

- Extended workflows for app architecture, EV/HVAC session cadence, dashboard
  presentation, insights, errors, and venue discovery:
  [references/energykit-patterns.md](references/energykit-patterns.md)
- [EnergyKit framework](https://sosumi.ai/documentation/energykit)
- [ElectricityGuidance](https://sosumi.ai/documentation/energykit/electricityguidance)
- [ElectricityGuidance.Service](https://sosumi.ai/documentation/energykit/electricityguidance/service)
- [ElectricityGuidance.Query](https://sosumi.ai/documentation/energykit/electricityguidance/query)
- [ElectricityGuidance.Value](https://sosumi.ai/documentation/energykit/electricityguidance/value)
- [EnergyVenue](https://sosumi.ai/documentation/energykit/energyvenue)
- [ElectricalLoadDevice](https://sosumi.ai/documentation/energykit/electricalloaddevice)
- [ElectricVehicleLoadEvent](https://sosumi.ai/documentation/energykit/electricvehicleloadevent)
- [EV charging history](https://sosumi.ai/documentation/energykit/providing-informative-charging-history-for-electric-vehicles) and [ElectricVehicleStatusEvent](https://sosumi.ai/documentation/energykit/electricvehiclestatusevent)
- [ElectricHVACLoadEvent](https://sosumi.ai/documentation/energykit/electrichvacloadevent)
- [ElectricityInsightService](https://sosumi.ai/documentation/energykit/electricityinsightservice)
- [ElectricityInsightRecord](https://sosumi.ai/documentation/energykit/electricityinsightrecord)
- [ElectricityInsightQuery](https://sosumi.ai/documentation/energykit/electricityinsightquery)
- [EnergyKitError](https://sosumi.ai/documentation/energykit/energykiterror)
- [EnergyKit entitlement](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.energykit)
- [EnergyKit LoadEvents entitlement](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.energykit.loadevents-experience)
- [Optimizing home electricity usage](https://sosumi.ai/documentation/energykit/optimizing-home-electricity-usage)
