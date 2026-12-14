# StateReporting Integration with MetricKit

Load this reference when segmenting iOS/iPadOS 27 `MetricKit` reports by
developer-defined app states using the `StateReporting` framework. State
transitions also appear in the Instruments Points of Interest track during local
profiling.

## Contents

- [Typed Domain and Metadata Invariants](#typed-domain-and-metadata-invariants)
- [Defining Reporters and Reporting Transitions](#defining-reporters-and-reporting-transitions)
- [Subscriber Configuration and App Extensions](#subscriber-configuration-and-app-extensions)
- [Reading and Encoding State Entries](#reading-and-encoding-state-entries)
- [Common Pitfalls](#common-pitfalls)
- [References](#references)

## Typed Domain and Metadata Invariants

`StateReporting` organizes state into reverse-DNS domains (such as
`"com.example.app.checkout"`). Each domain holds at most one active state at a
time, while separate domains track orthogonal states simultaneously.

Define domain constants once as `StateReportingDomain` values (which conform to
`ExpressibleByStringLiteral` and `RawRepresentable` via `init(rawValue:)`).
Keep domain strings stable across app versions—renaming a domain starts a new,
uncorrelated data series.

Define typed metadata structs with `@ReportableMetadata`, which synthesizes
`ReportableMetadata` and `metadataDictionary: [String: ReportableMetadataValue]`.

- **Stable metadata** participates in state identity and MetricKit aggregation.
  Keep labels and stable metadata values low-cardinality and concise. Never
  embed dynamic counters, user IDs, or scores in labels or stable metadata.
- **Volatile metadata** annotates the active state for finer diagnostic context
  (visible in Instruments) without triggering a new transition or affecting
  MetricKit aggregation. MetricKit surfaces only `stableMetadata` on
  `MetricManager.ReportedState`.
- Use `@ReportableMetadataKey("shortKey")` to stabilize or shorten dictionary
  keys, and `@ReportableMetadataIgnored` to omit internal properties.

Enforce both runtime invariants below to avoid fatal errors.

1. Centralize each domain's `StateReporter` factory in one place so every call
   site uses identical generic metadata types. Calling
   `StateReporter.reporter(for:stableMetadata:volatileMetadata:)` for an
   already-registered domain with different metadata types crashes at runtime.
2. Pass `nil` to `reportTransition(to:)` to clear the active state, and keep
   state labels non-empty because passing `""` triggers a fatal error.

## Defining Reporters and Reporting Transitions

Store each `StateReporter` in a long-lived coordinator or service. Emit
transitions only at human-interaction timescales (navigation, mode switches,
experiment toggles), because calling `reportTransition` or
`reportVolatileMetadataUpdate` per frame or in tight loops triggers rate
limiting and drops state data.

```swift
import MetricKit
import StateReporting

@available(iOS 27.0, *)
extension StateReportingDomain {
    static let checkout: StateReportingDomain = "com.example.app.checkout"
}

@available(iOS 27.0, *)
@ReportableMetadata
struct CheckoutStableMetadata: Sendable {
    let flowVariant: String
    @ReportableMetadataKey("pm") let paymentMethodKind: String
    @ReportableMetadataIgnored let localRequestToken: String
}

@available(iOS 27.0, *)
@ReportableMetadata
struct CheckoutVolatileMetadata: Sendable {
    let itemCount: Int
}

@available(iOS 27.0, *)
final class CheckoutStateTracker: Sendable {
    private let reporter = StateReporter.reporter(
        for: StateReportingDomain.checkout.rawValue,
        stableMetadata: CheckoutStableMetadata.self,
        volatileMetadata: CheckoutVolatileMetadata.self
    )

    func enterPaymentSheet(variant: String, paymentMethod: String, items: Int) {
        reporter.reportTransition(
            to: "paymentSheet",
            stableMetadata: CheckoutStableMetadata(
                flowVariant: variant,
                paymentMethodKind: paymentMethod,
                localRequestToken: ""
            ),
            volatileMetadata: CheckoutVolatileMetadata(itemCount: items)
        )
    }

    func updateItemCount(_ items: Int) {
        reporter.reportVolatileMetadataUpdate(
            CheckoutVolatileMetadata(itemCount: items)
        )
    }

    func leaveCheckout() {
        reporter.reportTransition(to: nil)
    }
}
```

`reportTransition` records a new state only when the label or `stableMetadata`
changes. `reportVolatileMetadataUpdate` has no effect if no state is active.

## Subscriber Configuration and App Extensions

`MetricManager` aggregates `stateEntries` only for domains you register at initialization.

```swift
import MetricKit

@available(iOS 27.0, *)
let metricManager = MetricManager(
    enabledStateReportingDomains: [.checkout]
)
```

Keep one shared `MetricManager` instance per process registering all domains
the app needs. A `MetricManager()` created with no domains receives empty
`stateEntries` and empty `IntervalEntry.states`.

### App Extensions

App extensions can emit states with `StateReporter.reporter(for:...)` under two
platform rules.

1. The extension must instantiate its own
   `MetricManager(enabledStateReportingDomains:)` to register its domains in
   addition to emitting states and signposts.
2. Metric data is not collected for app extensions, so extension transitions do
   not appear in `MetricReport`. However, extension states appear in
   `DiagnosticReport.Environment.states`, and the system delivers those
   diagnostic reports exclusively to the **main app**.

## Reading and Encoding State Entries

Persist the full `MetricReport` durably first, then inspect state-scoped results
and state-limit saturation.

```swift
import Foundation
import MetricKit

@available(iOS 27.0, *)
func encodeByDomain(_ report: MetricReport) throws -> Data {
    let encoder = JSONEncoder()
    encoder.userInfo[MetricReport.encodingFormatKey] = MetricReport.EncodingFormat.byStateReportingDomain
    return try encoder.encode(report)
}

@available(iOS 27.0, *)
func summarizeStateMetrics(_ report: MetricReport) -> (exceededLimit: Bool, checkoutHangs: Int) {
    let exceeded = report.environment?.hasExceededStateLimit ?? false
    let checkoutEntries = report.stateEntries.byStateReportingDomain[.checkout] ?? []
    var hangBucketCount = 0

    for entry in checkoutEntries {
        for value in entry.values {
            if case .hangTime(let metric) = value {
                hangBucketCount += metric.histogram.buckets.reduce(0) { $0 + $1.count }
            }
        }
    }

    return (exceeded, hangBucketCount)
}
```

- When `report.environment?.hasExceededStateLimit == true`, the app emitted more
  unique `(label, stableMetadata)` states than the per-period limit, so excess
  metrics fold into `report.intervalEntries.fullDayEntry` instead of appearing
  in `report.stateEntries`.
- On `DiagnosticReport`, read `report.environment.states` to see which
  `MetricManager.ReportedState` values were active immediately before a crash,
  hang, or resource exception.

## Common Pitfalls

| Pitfall | Fix |
|---|---|
| Registering the same domain string with different `StableMetadata` or `VolatileMetadata` types | Centralize one `StateReporter.reporter(for:...)` definition per domain because mismatched types crash at runtime. |
| Calling `reportTransition(to: "")` to clear state | Pass `nil` because an empty string triggers a fatal error. |
| Embedding high-cardinality values (IDs, timestamps, scores) in labels or stable metadata | Use fixed low-cardinality labels/stable fields and place changing numeric context in `volatileMetadata`. |
| Reporting transitions per frame or in tight loops | Report at user-interaction timescales to stay within StateReporting rate limits. |
| Emitting states without registering domains on `MetricManager(enabledStateReportingDomains:)` | Register every domain on the app's `MetricManager` (and on an extension's own `MetricManager` for diagnostic state context). |
| Expecting volatile metadata in `MetricReport` | Inspect volatile metadata in Instruments Points of Interest because MetricKit exposes only `stableMetadata`. |

## References

- [StateReporting](https://sosumi.ai/documentation/statereporting)
- [Getting started with StateReporting](https://sosumi.ai/documentation/statereporting/getting-started-with-statereporting)
- [StateReporter](https://sosumi.ai/documentation/statereporting/statereporter)
- [ReportableMetadata](https://sosumi.ai/documentation/statereporting/reportablemetadata)
- [Track performance by app state using MetricKit](https://sosumi.ai/documentation/metrickit/track-performance-by-app-state-using-metrickit)
- [Monitoring app performance with MetricKit](https://sosumi.ai/documentation/metrickit/monitoring-app-performance-with-metrickit)
