# Model a music catalog for Siri

Use these types with the audio search and playback examples on iOS 27.
Supply the app's `CatalogStore` to resolve IDs and return only playable
items. Keep just the entity types your app supports.

```swift
import AppIntents
import MediaIntents

@AppEntity(schema: .audio.artist)
struct ArtistEntity {
    static let defaultQuery = ArtistEntityQuery()
    let id: String
    var name: String

    var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "\(name)")
    }

    struct ArtistEntityQuery: EntityQuery {
        func entities(for identifiers: [String]) async throws -> [ArtistEntity] {
            await CatalogStore.shared.artists(ids: identifiers)
        }
    }
}

@AppEntity(schema: .audio.album)
struct AlbumEntity {
    static let defaultQuery = AlbumEntityQuery()
    let id: String
    var title: String
    var artistName: String

    var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "\(title)", subtitle: "\(artistName)")
    }

    struct AlbumEntityQuery: EntityQuery {
        func entities(for identifiers: [String]) async throws -> [AlbumEntity] {
            await CatalogStore.shared.albums(ids: identifiers)
        }
    }
}

@AppEntity(schema: .audio.song)
struct SongEntity {
    static let defaultQuery = SongEntityQuery()
    let id: String
    var title: String
    var artistName: String
    var composerName: String?
    var albumTitle: String?
    var artists: [ArtistEntity]
    var album: AlbumEntity?
    var composers: [ArtistEntity]
    var internationalStandardRecordingCode: String?

    var displayRepresentation: DisplayRepresentation {
        DisplayRepresentation(title: "\(title)", subtitle: "\(artistName)")
    }

    struct SongEntityQuery: EntityQuery {
        func entities(for identifiers: [String]) async throws -> [SongEntity] {
            await CatalogStore.shared.songs(ids: identifiers)
        }
    }
}

@UnionValue
enum AudioItem {
    case song(SongEntity)
    case album(AlbumEntity)
    case artist(ArtistEntity)
}

@AppEnum(schema: .audio.playbackAttributes)
enum PlaybackAttributes: String {
    case shuffle
    case `repeat`

    static let caseDisplayRepresentations: [Self: DisplayRepresentation] = [
        .shuffle: "Shuffle",
        .`repeat`: "Repeat"
    ]
}

@AppEnum(schema: .audio.queueInsertionLocation)
enum QueueInsertionLocation: String {
    case next
    case tail

    static let caseDisplayRepresentations: [Self: DisplayRepresentation] = [
        .next: "Play Next",
        .tail: "Play Last"
    ]
}
```
