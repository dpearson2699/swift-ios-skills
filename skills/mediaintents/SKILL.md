---
name: mediaintents
description: "Connect music, podcast, audiobook, and radio apps to Siri and Apple Intelligence playback with MediaIntents and App Intents audio schemas on iOS 27+. Use when implementing AudioSearch in IntentValueQuery, audio entities, .audio.playAudio, queue warmup, or replacing INPlayMediaIntent."
---

# Media Intents

Connect an audio playback app's catalog and player to Siri and Apple Intelligence using `MediaIntents` (`AudioSearch`) and the App Intents `.audio` schema domain. Targets Swift 6.4 / iOS 27+.

On iOS 26, keep the existing SiriKit playback integration. Build the audio schemas in a target that supports them.

- `MediaIntents.AudioSearch` and `AudioSearch.Criteria` require iOS 27.0+, iPadOS 27.0+, Mac Catalyst 27.0+, macOS 27.0+, tvOS 27.0+, visionOS 27.0+, or watchOS 27.0+.
- App Intents `.audio` domain schemas (`@AppIntent(schema: .audio.*)`, `@AppEntity(schema: .audio.*)`, `@AppEnum(schema: .audio.*)`) require iOS 27.0+, iPadOS 27.0+, Mac Catalyst 27.0+, macOS 27.0+, or visionOS 27.0+ (unavailable on watchOS and tvOS).
- The iOS 27.3 preview adds `VideoSearch` and `.video.playContent`. Use an SDK that declares them and gate the new path at runtime. An availability check alone cannot compile these names in Xcode 27.2.

Use `mediaintents` for Siri media search and playback (`AudioSearch`, `IntentValueQuery`, and the `.audio` playback use-case group). Keep general `AppIntent`, `EntityQuery`, widgets, Control Center, and Spotlight in `app-intents`, Lock Screen playback controls in `nowplaying`, Apple Music catalog and subscriptions in `musickit`, and CarPlay UI in `carplay`.

## Contents

- [Workflow](#workflow)
- [Audio Schema Entities and Enums](#audio-schema-entities-and-enums)
- [IntentValueQuery with AudioSearch](#intentvaluequery-with-audiosearch)
- [Playing and Warming Up Audio](#playing-and-warming-up-audio)
- [Bridging Now Playing and Audio Context](#bridging-now-playing-and-audio-context)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Workflow

1. Pair an `IntentValueQuery` taking `AudioSearch` with an `@AppIntent(schema: .audio.playAudio)` intent. Xcode warns if either half is missing.
2. Define `@AppEntity(schema: .audio.*)` shadow models only for the audio types your app actually plays, plus a `@UnionValue` enum containing only those supported cases.
3. Implement `IntentValueQuery.values(for input: AudioSearch)` to handle every `AudioSearch.Criteria` case (`.searchQuery(String)`, `.unspecified`, and `.url([URL])`).
4. Implement `@AppIntent(schema: .audio.playAudio)` (and optionally `.audio.warmupAudioQueue` for pre-loading queues before playback) delegating to your shared audio player service.
5. Link currently playing items back to Siri via `MediaContentRepresentable.appEntityIdentifiers` (when using `NowPlaying`) and test specific, vague, and URL-based utterances.

## Audio Schema Entities and Enums

Use `@AppEntity(schema: .audio.*)` for the audio types your catalog supports.
- Model music items with `.audio.song`, `.audio.album`, `.audio.artist`, `.audio.playlist`, `.audio.songCollection`, and `.audio.classicalMusicRecording`.
- Model podcasts and spoken audio with `.audio.podcastShow`, `.audio.podcastEpisode`, `.audio.podcastCollection`, `.audio.audiobook`, and `.audio.ambientSound`.
- Model radio and news content with `.audio.liveRadioStation`, `.audio.algorithmicRadioStation`, `.audio.radioShow`, `.audio.radioShowEpisode`, `.audio.newsBrief`, and `.audio.newsProvider`.

The examples share types. `CatalogStore` is the app’s async catalog service. It resolves stable identifiers, validates incoming URLs and returns only items the user can play. `PlaybackCoordinator` prepares and starts playback in the app.

Load [catalog entities and playback enums](references/catalog-entities.md)
when implementing song, album, and artist queries, the `@UnionValue`
result, shuffle and repeat, or queue insertion.

Use Xcode's `audio_` code-completion templates (e.g., `audio_song`, `audio_playAudio`, `audio_audioItem`) to verify exact schema-required stored properties for additional `.audio.*` entities.

## IntentValueQuery with AudioSearch

Extend an entity query or define a dedicated `IntentValueQuery` that accepts `AudioSearch` and returns matching entities (or your `@UnionValue` `AudioItem` when searching across multiple audio types). Handle all three `AudioSearch.Criteria` cases.

```swift
import AppIntents
import MediaIntents

struct AudioCatalogSearchQuery: IntentValueQuery {
    func values(for input: AudioSearch) async throws -> [AudioItem] {
        try Task.checkCancellation()
        switch input.criteria {
        case .searchQuery(let query):
            return try await CatalogStore.shared.searchAudioItems(matching: query)
        case .unspecified:
            return try await CatalogStore.shared.recommendedAudioItems()
        case .url(let urls):
            return try await CatalogStore.shared.resolveAudioItems(for: urls)
        @unknown default:
            return []
        }
    }
}
```

- For `.searchQuery(let query)`, handle both exact metadata queries ("Play Song X by Artist Y") and broad natural-language or mood queries ("Play energetic music").
- For `.unspecified`, which Siri sends for vague utterances like "Play some music", return personalized recommendations, favorites, or recent items instead of an empty array.
- For `.url(let urls)`, resolve canonical media or Universal Links supplied by the system into entities from your catalog.
- Never call the deprecated `AudioSearch(criteria:spotlightSearchResults:)` initializer because `spotlightSearchResults` is unused (`[Never]`).

## Playing and Warming Up Audio

Implement `@AppIntent(schema: .audio.playAudio)` to execute playback for the resolved entity. Use `AudioPlaybackIntent` (not the deprecated `AudioStartingIntent` protocol) so the system runs playback in the background audio context without forcing the app to foreground unnecessarily.

```swift
import AppIntents

@AppEntity(schema: .audio.warmupAudioQueueResult)
struct WarmupQueueResultEntity {
    static let defaultQuery = WarmupQueueResultQuery()
    let id: String

    var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "Prepared Queue")
    }

    struct WarmupQueueResultQuery: EntityQuery {
        func entities(for identifiers: [String]) async throws -> [WarmupQueueResultEntity] {
            identifiers.map { WarmupQueueResultEntity(id: $0) }
        }
    }
}

@AppIntent(schema: .audio.warmupAudioQueue)
struct WarmupAudioQueueIntent {
    var audioEntity: AudioItem
    var playbackAttributes: Set<PlaybackAttributes>

    func perform() async throws -> some ReturnsValue<WarmupQueueResultEntity> {
        let token = try await PlaybackCoordinator.shared.prepareQueue(
            item: audioEntity,
            shuffle: playbackAttributes.contains(.shuffle),
            repeatEnabled: playbackAttributes.contains(.repeat)
        )
        return .result(value: WarmupQueueResultEntity(id: token))
    }
}

@AppIntent(schema: .audio.playAudio)
struct PlayAudioIntent: AudioPlaybackIntent {
    var audioEntity: AudioItem
    var playbackAttributes: Set<PlaybackAttributes>
    var warmupAudioQueueResult: WarmupQueueResultEntity?
    var queueLocation: QueueInsertionLocation?

    func perform() async throws -> some IntentResult {
        try await PlaybackCoordinator.shared.play(
            item: audioEntity,
            preparedQueueID: warmupAudioQueueResult?.id,
            shuffle: playbackAttributes.contains(.shuffle),
            repeatEnabled: playbackAttributes.contains(.repeat),
            insertion: queueLocation
        )
        return .result()
    }
}
```

When your app supports additional `.audio` intent schemas, adopt `.audio.addToLibrary`, `.audio.addToPlaylist`, `.audio.createStation`, `.audio.updateAudioAffinity`, and `.audio.recognizeAudio`. For audiobooks, use `.audio.playAudio` with `.audio.audiobook` because `.books.playAudiobook` is deprecated in iOS 27.

## Bridging Now Playing and Audio Context

- When publishing playback with the `NowPlaying` framework, set `content.appEntityIdentifiers = [EntityIdentifier(for: SongEntity.self, identifier: song.id)]` (with both `NowPlaying` and `AppIntents` imported) so Siri follow-ups ("Add this song to my library", "Create a station from this") resolve the currently playing entity.
- When donating relevant audio suggestions via `RelevantEntities`, use `AppEntityContext.audio(.nowPlaying)` or `.audio(.workout)` so the system surfaces suggestions in Now Playing controls or workouts.

## Common Mistakes

| Mistake | Fix |
|---|---|
| Implementing `.audio.playAudio` without an `IntentValueQuery` for `AudioSearch` (or vice versa) | Adopt both parts of the audio playback use-case group because Xcode warns if either half is missing. |
| Returning `[]` for `AudioSearch.Criteria.unspecified` | Return personalized recommendations, favorites, or recent playable items for vague Siri prompts like "Play some music". |
| Conforming `PlayAudioIntent` to deprecated `AudioStartingIntent` or using `.books.playAudiobook` | Use `AudioPlaybackIntent` and `@AppIntent(schema: .audio.playAudio)` (even for audiobooks). |
| Keeping all 17 cases in `@UnionValue enum AudioItem` when the app only plays podcasts | Trim `@UnionValue` to only the audio entity schemas your app actually supports and resolves. |
| Shipping `VideoSearch` on iOS 27.0–27.2 targets | Gate `VideoSearch` to iOS 27.3+ because only `AudioSearch` is available in iOS 27.0–27.2. |
| Ignoring `warmupAudioQueueResult` or `queueLocation` inside `playAudio` | Reuse the pre-warmed queue when `warmupAudioQueueResult` is non-nil and respect `.next` / `.tail` queue insertion when provided. |
| Using legacy SiriKit `INPlayMediaIntent` for new iOS 27 Apple Intelligence / Siri playback | Adopt `MediaIntents` + App Intents `.audio` schemas for iOS 27+ Siri integration (keep `INPlayMediaIntent` only if maintaining legacy pre-27 targets or CarPlay assistant-cell compatibility). |

## Review Checklist

- [ ] Both `IntentValueQuery` (`AudioSearch`) and `@AppIntent(schema: .audio.playAudio)` are implemented (complete use-case group)
- [ ] All audio entities use `@AppEntity(schema: .audio.*)` with valid `EntityQuery` identifier resolution
- [ ] `@UnionValue` includes only audio entity cases the app actually plays
- [ ] `IntentValueQuery.values(for:)` checks cancellation and handles `.searchQuery`, `.unspecified`, and `.url`
- [ ] `PlayAudioIntent` uses `AudioPlaybackIntent` (not deprecated `AudioStartingIntent`) and handles `playbackAttributes`, `warmupAudioQueueResult`, and `queueLocation`
- [ ] `AudioSearch(criteria:spotlightSearchResults:)` deprecated initializer is not used
- [ ] `.audio` schema types are gated off watchOS/tvOS, and `VideoSearch` is not referenced on iOS 27.2 or earlier
- [ ] Currently playing media exposes `appEntityIdentifiers` via `NowPlaying` when supporting follow-up Siri actions

## References

- [Media Intents framework](https://sosumi.ai/documentation/mediaintents)
- [Responding to media search and playback requests](https://sosumi.ai/documentation/mediaintents/responding-to-media-search-and-playback-requests)
- [AudioSearch](https://sosumi.ai/documentation/mediaintents/audiosearch)
- [AudioSearch.Criteria](https://sosumi.ai/documentation/mediaintents/audiosearch/criteria-swift.enum)
- [VideoSearch](https://sosumi.ai/documentation/mediaintents/videosearch)
- [App Intents Audio schema domain](https://sosumi.ai/documentation/appintents/app-schema-domain-audio)
- [playAudio schema](https://sosumi.ai/documentation/appintents/appschema/audiointent/playaudio)
- [warmupAudioQueue schema](https://sosumi.ai/documentation/appintents/appschema/audiointent/warmupaudioqueue)
