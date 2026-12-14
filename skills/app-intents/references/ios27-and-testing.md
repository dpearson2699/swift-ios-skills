# App Intents iOS 27 Updates, Testing, and Boundaries

Load this reference when migrating iOS 27 app schemas, checking exact iOS 26.4 /
27.0 / 27.2 vs iOS 27.3+ preview availability, writing `AppIntentsTesting`
suites, or integrating `MediaIntents` vs `SuggestedActions`.

## Contents

- [iOS 27 Schema Changes and Deprecations](#ios-27-schema-changes-and-deprecations)
- [Shipping SDK Availability vs iOS 27.3+ Preview APIs](#shipping-sdk-availability-vs-ios-273-preview-apis)
- [Shipping iOS 27 Runtime and Entity Patterns](#shipping-ios-27-runtime-and-entity-patterns)
- [Testing with AppIntentsTesting (UI Test Target)](#testing-with-appintentstesting-ui-test-target)
- [Media Intents vs Suggested Actions](#media-intents-vs-suggested-actions)
- [References](#references)

## iOS 27 Schema Changes and Deprecations

These changes are verified against the shipping iOS 27.2 SDK and iOS 27 release notes.

| Previous schema / behavior | iOS 27 change |
|---|---|
| `.photos.openAsset` | Deprecated in iOS 27.0. Migrate to `.system.open`. |
| `.photos.search`, `.system.search`, `.books.search`, `.browser.search`, `.journaling.search` | Deprecated in iOS 27.0. Migrate to `.system.searchInApp`. |
| `.books.playAudiobook` | Deprecated in iOS 27.0. Migrate to `.audio.playAudio`. |
| `calendar.deleteEvents` | Renamed to `calendar.deleteEvent`. |
| `@AppEntity(schema: .photos.asset)` | Adds required schema properties in iOS 27. Adopt them behind an availability check when building with the 27 SDK. |
| `.notes.createNote`, `.notes.updateNote` | Accept `AttributedString` for the `name` parameter. |
| `AppEntity` payload size | Enforces a 10 MB cumulative size limit across an entity and all child properties or values. Exceeding it can crash the app. |
| `@UnionValue` numeric types | Define at most one numeric type per `@UnionValue`, because including two numeric types (such as `Int` and `Double`) currently duplicates the picker option. |

## Shipping SDK Availability vs iOS 27.3+ Preview APIs

Separate APIs present in the shipping iOS 27.2 SDK from APIs introduced in
iOS 27.3+ and Xcode 27.3+ (including the Siri AI Developer Preview).

| Tier | APIs | Notes |
|---|---|---|
| iOS 26.0+ | `SnippetIntent`, `IntentValueQuery`, `IntentModes` (`supportedModes`, `systemContext.currentMode`), `UndoableIntent` | Shipping. |
| iOS 26.4+ | `CancellableIntent` (`withIntentCancellationHandler`, `IntentCancellationReason`), `IntentValueRepresentation` (`importing:`-only overload in iOS 27.2+) | Shipping in 27.2 SDK. |
| iOS 27.0+ | `LongRunningIntent` (`performBackgroundTask`), `IntentExecutionTargets` (`allowedExecutionTargets`), `EntityCollection`, `SyncableEntity` / `SyncableEntityIdentifier`, `OwnershipProvidingEntity` / `EntityOwnership`, `IndexedEntityQuery`, `AppUnionValue` / `AppUnionValueCasesProviding`, `RelevantEntities`, `RunSystemShortcutIntent`, `AppIntentsTesting`, `MediaIntents.AudioSearch` | Shipping in 27.2 SDK. |
| iOS 27.3+ (not in 27.2 SDK) | `SnippetRepresentableEntity` & `CardSnippet`, `.video` app schema domain (`playContent`, `playTrailer`, `addToWatchList`, `removeFromWatchList`), `MediaIntents.VideoSearch` | Requires Xcode 27.3+ / iOS 27.3+. Prepare data synchronously because `CardSnippet` builds a static pre-rendered SwiftUI archive. |
| iOS 27.3+ Siri AI Developer Preview (not in 27.2 SDK) | `ToolIntent` / `@AppIntent(.tool)` / `@AppIntent(.tool, schema:)`, `GenerableEntity` / `@AppEntity(.generable)`, entity/property `IntentAuthenticationPolicy` & `IntentVisibility`, App Skills, `SiriEvaluations` | Active only in development-signed builds and TestFlight internal builds on 27.3+. Ignored in TestFlight external and App Store builds even though Xcode 27.3 omits Beta labels. |

- Apply `@AppIntent(.tool, schema:)` only to Shortcuts-only schemas (such as
  `.books.openBook`). Adding `.tool` to a schema Siri already supports (such as
  `.messages.sendMessage`) causes a build error.
- Conform `GenerableEntity` types to `TransientAppEntity` and restrict stored
  properties to plain value types (`Int`, `String`, `Date`, etc.), `AppEnum`,
  nested `GenerableEntity`, or arrays of those types, since non-generable
  properties fail to compile.

## Shipping iOS 27 Runtime and Entity Patterns

Use `allowedExecutionTargets` to control where intents run. For a large
selection, pass `EntityCollection.identifiers` to a bulk operation.
Resolve entities only when you need their properties. Supply accurate
`EntityOwnership` for shared items and check current write access when
executing the operation. For work that outlives the usual intent window,
use `LongRunningIntent.performBackgroundTask` and report progress.

This in-memory example runs in the main app. For an extension, replace the
actor’s dictionary with shared durable storage and allow `.appIntentsExtension`
only when both processes can reach it. A static actor is local to one process.

```swift
import AppIntents

@available(iOS 27.0, *)
struct AlarmRecord: Sendable {
    let id: String
    let label: String
    let isShared: Bool
    var isEnabled: Bool
}

@available(iOS 27.0, *)
actor AlarmStore {
    static let shared = AlarmStore()

    private var records: [String: AlarmRecord] = [
        "weekday": AlarmRecord(id: "weekday", label: "Weekday Wake-Up", isShared: false, isEnabled: true),
        "family": AlarmRecord(id: "family", label: "School Run", isShared: true, isEnabled: true)
    ]

    func entities(for identifiers: [String]) -> [AlarmEntity] {
        identifiers.compactMap { records[$0].map(AlarmEntity.init(record:)) }
    }

    func activeAlarms() -> [AlarmEntity] {
        records.values
            .filter(\.isEnabled)
            .sorted { $0.label < $1.label }
            .map(AlarmEntity.init(record:))
    }

    func disable(identifiers: [String]) -> Int {
        var disabledCount = 0
        for id in identifiers where records[id]?.isEnabled == true {
            records[id]?.isEnabled = false
            disabledCount += 1
        }
        return disabledCount
    }
}

@available(iOS 27.0, *)
struct AlarmEntity: AppEntity, OwnershipProvidingEntity {
    static let defaultQuery = AlarmQuery()
    static let typeDisplayRepresentation: TypeDisplayRepresentation = "Alarm"

    let id: String
    let label: String
    let isShared: Bool

    nonisolated init(record: AlarmRecord) {
        self.id = record.id
        self.label = record.label
        self.isShared = record.isShared
    }

    var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "\(label)")
    }

    var ownership: EntityOwnership {
        isShared ? [.shared] : []
    }
}

@available(iOS 27.0, *)
struct AlarmQuery: EntityQuery {
    func entities(for identifiers: [String]) async throws -> [AlarmEntity] {
        await AlarmStore.shared.entities(for: identifiers)
    }

    func suggestedEntities() async throws -> [AlarmEntity] {
        await AlarmStore.shared.activeAlarms()
    }
}

@available(iOS 27.0, *)
struct DisableAlarmsIntent: AppIntent {
    static let title: LocalizedStringResource = "Disable Alarms"
    static var allowedExecutionTargets: IntentExecutionTargets { [.main] }

    @Parameter(title: "Alarms")
    var alarms: EntityCollection<AlarmEntity>

    func perform() async throws -> some IntentResult & ReturnsValue<Int> & ProvidesDialog {
        let disabledCount = await AlarmStore.shared.disable(identifiers: alarms.identifiers)
        return .result(
            value: disabledCount,
            dialog: "Alarms disabled: \(disabledCount)"
        )
    }
}
```

## Testing with AppIntentsTesting (UI Test Target)

`AppIntentsTesting` (iOS 27.0+) tests your intents, entities, Spotlight
indexing, `Transferable` round-trips, and onscreen view annotations
out-of-process through the real App Intents runtime.

- Put `AppIntentsTesting` in a **UI Testing target** (`XCUIApplication`) signed by the same team as the app. A unit test target cannot drive this flow.
- Look up registered definitions by string through
  `IntentDefinitions(bundleIdentifier:)`, reading `.intents["..."]` (using the
  plural `definitions.intents` property), `.entities["..."]`, `.enums["..."]`,
  `.transientEntities["..."]`, and `.valueQueries["..."]`.
- Create deterministic fixtures by adding `#if DEBUG` setup and teardown
  intents with `static let isDiscoverable = false`, so tests reset state
  without fragile UI navigation while release builds exclude them.

```swift
import AppIntentsTesting
import UniformTypeIdentifiers
import XCTest

@available(iOS 27.0, *)
nonisolated final class CalendarAppIntentsUITests: XCTestCase {
    @MainActor
    func testCreateAndVerifyEntityFlow() async throws {
        continueAfterFailure = false
        let app = XCUIApplication()
        app.launch()
        let definitions = IntentDefinitions(bundleIdentifier: "com.example.calendar")
        try await definitions.intents["ResetDatabaseIntent"].makeIntent().run()

        let calendarDef = definitions.entities["CalendarEntity"]
        let calendars = try await calendarDef.entities(matching: "Work")
        let workCalendar = try XCTUnwrap(calendars.first)

        let priority = definitions.enums["EventPriority"].makeCase("high")
        let createResult = try await definitions.intents["CreateEvent"]
            .makeIntent(title: "Sprint Planning", calendar: workCalendar, priority: priority)
            .run()

        let createdEvent: AnyAppEntity = try createResult.value
        let exported = try await createdEvent.exported(as: .json)
        let reimported = try await definitions.entities["EventEntity"].resolved(from: exported)
        let title: String = try reimported.title
        XCTAssertEqual(title, "Sprint Planning")

        let spotlightHits = try await definitions.entities["EventEntity"].spotlightQuery("Sprint Planning")
        XCTAssertFalse(spotlightHits.isEmpty)

        let annotations = try await definitions.entities["EventEntity"].viewAnnotations()
        XCTAssertFalse(annotations.isEmpty, "Expected an annotated event in the visible calendar")
    }
}
```

## Media Intents vs Suggested Actions

- For a spoken playback request, use `mediaintents`. Pair `AudioSearch`
  with an `IntentValueQuery` and the `.audio` entity and playback schemas.
  For `.unspecified`, return playable recommendations or recent items. Avoid
  the deprecated `AudioSearch(criteria:spotlightSearchResults:)` initializer.
  Xcode diagnoses an incomplete playback group. `VideoSearch` and `.video`
  require the 27.3 SDK and a matching runtime.
- For a quick action beside a message, use `suggestedactions`. The in-app
  `SuggestedActionsView` needs `com.apple.developer.suggested-actions`.
  Use `.messages` schemas to expose message operations to Siri and Shortcuts.

## References

- [App Intents updates](https://sosumi.ai/documentation/updates/appintents)
- [App schema domains](https://sosumi.ai/documentation/appintents/app-schema-domains)
- [Apple Intelligence and Siri AI](https://sosumi.ai/documentation/appintents/apple-intelligence-and-siri-ai)
- [Siri AI Developer Preview](https://sosumi.ai/documentation/appintents/siri-ai-developer-preview)
- [Testing your App Intents code](https://sosumi.ai/documentation/appintentstesting/testing-your-app-intents-code)
- [App Intents Testing](https://sosumi.ai/documentation/appintentstesting)
- [Media Intents](https://sosumi.ai/documentation/mediaintents)
- [Responding to media search and playback requests](https://sosumi.ai/documentation/mediaintents/responding-to-media-search-and-playback-requests)
- [LongRunningIntent](https://sosumi.ai/documentation/appintents/longrunningintent)
- [CancellableIntent](https://sosumi.ai/documentation/appintents/cancellableintent)
- [IntentExecutionTargets](https://sosumi.ai/documentation/appintents/intentexecutiontargets)
- [EntityCollection](https://sosumi.ai/documentation/appintents/entitycollection)
- [OwnershipProvidingEntity](https://sosumi.ai/documentation/appintents/ownershipprovidingentity)
- [iOS & iPadOS 27 release notes](https://sosumi.ai/documentation/ios-ipados-release-notes/ios-ipados-27-release-notes)
