# MusicKit + MediaPlayer Extended Patterns

Overflow reference for the `musickit` skill. Contains advanced patterns that exceed the main skill file's scope.

## Contents

- [MusicKit SwiftUI Integration](#musickit-swiftui-integration)
- [Genre and Chart Browsing](#genre-and-chart-browsing)
- [Library Management](#library-management)
- [Playlist Access](#playlist-access)
- [Now Playing Session](#now-playing-session)
- [Background Audio Configuration](#background-audio-configuration)

## MusicKit SwiftUI Integration

### Music Player Manager with `@Observable`

Request Music authorization from a user action. Inject one manager into the authorized screen. Run `await manager.observeSubscription()` in the screen’s `.task` so SwiftUI cancels the subscription loop when the screen disappears. Use `ApplicationMusicPlayer.shared` at each async call site.

```swift
import MusicKit
import Observation

@Observable
@MainActor
final class MusicPlayerManager {
    private(set) var hasSubscription = false
    private(set) var errorMessage: String?

    func observeSubscription() async {
        guard MusicAuthorization.currentStatus == .authorized else {
            hasSubscription = false
            return
        }

        do {
            let current = try await MusicSubscription.current
            try Task.checkCancellation()
            hasSubscription = current.canPlayCatalogContent
            for await subscription in MusicSubscription.subscriptionUpdates {
                guard !Task.isCancelled else { return }
                hasSubscription = subscription.canPlayCatalogContent
            }
        } catch {
            guard !Task.isCancelled else { return }
            hasSubscription = false
            errorMessage = error.localizedDescription
        }
    }

    func play(_ song: Song) async {
        guard hasSubscription else { return }
        ApplicationMusicPlayer.shared.queue = [song]
        await resume()
    }

    func togglePlayPause() async {
        if ApplicationMusicPlayer.shared.state.playbackStatus == .playing {
            ApplicationMusicPlayer.shared.pause()
        } else {
            await resume()
        }
    }

    func skip() async {
        do {
            try await ApplicationMusicPlayer.shared.skipToNextEntry()
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
    }

    private func resume() async {
        do {
            try await ApplicationMusicPlayer.shared.play()
            errorMessage = nil
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
```

### SwiftUI Player View

Observe MusicKit’s playback state directly. Supply the current queue from the parent and refresh the supplied reference when replacing the queue.

```swift
import SwiftUI
import MusicKit

struct MiniPlayerView: View {
    @Environment(MusicPlayerManager.self) private var manager
    @ObservedObject var queue: MusicPlayer.Queue
    @ObservedObject private var playback = ApplicationMusicPlayer.shared.state

    var body: some View {
        VStack {
            if let entry = queue.currentEntry {
                HStack {
                    if let artwork = entry.artwork {
                        ArtworkImage(artwork, width: 44, height: 44)
                    }
                    Text(entry.title)
                    Spacer()
                    Button(playback.playbackStatus == .playing ? "Pause" : "Play") {
                        Task { await manager.togglePlayPause() }
                    }
                    Button("Next") {
                        Task { await manager.skip() }
                    }
                }
            }
            if let message = manager.errorMessage { Text(message) }
        }
    }
}
```

### Search View

```swift
struct MusicSearchView: View {
    @State private var searchText = ""
    @State private var results: MusicItemCollection<Song> = []
    @Environment(MusicPlayerManager.self) private var manager

    var body: some View {
        NavigationStack {
            List(results) { song in
                Button {
                    Task { await manager.play(song) }
                } label: {
                    HStack {
                        if let artwork = song.artwork {
                            ArtworkImage(artwork, width: 50, height: 50)
                                .clipShape(.rect(cornerRadius: 4))
                        }
                        VStack(alignment: .leading) {
                            Text(song.title)
                            Text(song.artistName)
                                .font(.caption)
                                .foregroundStyle(.secondary)
                        }
                    }
                }
            }
            .searchable(text: $searchText, prompt: "Search Apple Music")
            .task(id: searchText) { await search() }
            .navigationTitle("Search")
        }
    }

    private func search() async {
        guard !searchText.isEmpty else {
            results = []
            return
        }
        var request = MusicCatalogSearchRequest(term: searchText, types: [Song.self])
        request.limit = 25
        do {
            let response = try await request.response()
            try Task.checkCancellation()
            results = response.songs
        } catch {
            if !Task.isCancelled { results = [] }
        }
    }
}
```

## Genre and Chart Browsing

### Fetching Top Charts

```swift
func fetchTopSongs() async throws -> MusicItemCollection<Song> {
    var request = MusicCatalogChartsRequest(
        genre: nil,
        kinds: [.mostPlayed],
        types: [Song.self]
    )
    request.limit = 50
    let response = try await request.response()
    return response.songCharts.first?.items ?? []
}
```

### Fetching by Genre

```swift
func fetchSongsByGenre(_ genre: Genre) async throws -> MusicItemCollection<Song> {
    var request = MusicCatalogSearchRequest(term: genre.name, types: [Song.self])
    request.limit = 25
    let response = try await request.response()
    return response.songs
}
```

## Library Management

Library writes require MusicKit authorization and an enabled iCloud Music Library.
Check `MusicSubscription.current.hasCloudLibraryEnabled` before adding items or
modifying playlists, and throw an explicit error when either precondition fails.

### Adding to Library

```swift
enum MusicLibraryWriteError: Error {
    case notAuthorized(MusicAuthorization.Status)
    case cloudLibraryDisabled
    case playlistWriteFailed(playlist: Playlist, addedCount: Int, underlyingError: any Error)
}

func requireCloudLibraryWriteAccess() async throws {
    let status = MusicAuthorization.currentStatus
    guard status == .authorized else {
        throw MusicLibraryWriteError.notAuthorized(status)
    }
    let subscription = try await MusicSubscription.current
    guard subscription.hasCloudLibraryEnabled else {
        throw MusicLibraryWriteError.cloudLibraryDisabled
    }
}

func addToLibrary(_ song: Song) async throws {
    try await requireCloudLibraryWriteAccess()
    try await MusicLibrary.shared.add(song)
}

func addAlbumToLibrary(_ album: Album) async throws {
    try await requireCloudLibraryWriteAccess()
    try await MusicLibrary.shared.add(album)
}
```

### Fetching Library Content

```swift
func fetchLibrarySongs() async throws -> MusicItemCollection<Song> {
    var request = MusicLibraryRequest<Song>()
    request.sort(by: \.lastPlayedDate, ascending: false)
    request.limit = 50
    let response = try await request.response()
    return response.items
}
```

## Playlist Access

### Fetching User Playlists

```swift
func fetchPlaylists() async throws -> MusicItemCollection<Playlist> {
    var request = MusicLibraryRequest<Playlist>()
    request.sort(by: \.lastPlayedDate, ascending: false)
    let response = try await request.response()
    return response.items
}
```

### Adding Tracks to a Playlist

Append one song at a time with [`add(_:to:)`](https://sosumi.ai/documentation/musickit/musiclibrary/add(_:to:)). Each call returns the updated playlist. If a later call fails or the task is cancelled, reconcile the confirmed additions before retrying. The error includes the count, the last returned playlist and the underlying cause.

```swift
@discardableResult
func addToPlaylist(_ playlist: Playlist, songs: [Song]) async throws -> Playlist {
    try await requireCloudLibraryWriteAccess()

    var updated = playlist
    for (addedCount, song) in songs.enumerated() {
        do {
            try Task.checkCancellation()
            updated = try await MusicLibrary.shared.add(song, to: updated)
        } catch {
            throw MusicLibraryWriteError.playlistWriteFailed(
                playlist: updated,
                addedCount: addedCount,
                underlyingError: error
            )
        }
    }
    return updated
}
```

## Now Playing Session

For multiple custom players on iOS 27+, retain a `MediaSession` per player and
call `requestToBecomeApplicationPrimary()` on the selected one (see `nowplaying`).
Use this `MPNowPlayingSession` example on the iOS 26 path only.

```swift
import MediaPlayer
import AVFoundation

func createNowPlayingSession(for player: AVPlayer) -> MPNowPlayingSession {
    let session = MPNowPlayingSession(players: [player])

    // Session-scoped remote command center
    session.remoteCommandCenter.playCommand.addTarget { _ in
        player.play()
        return .success
    }

    session.remoteCommandCenter.pauseCommand.addTarget { _ in
        player.pause()
        return .success
    }

    // Session-scoped now playing info
    session.nowPlayingInfoCenter.nowPlayingInfo = [
        MPMediaItemPropertyTitle: "Track Title",
        MPMediaItemPropertyArtist: "Artist Name"
    ]

    // Activate this session to become the "now playing" app
    session.becomeActiveIfPossible { success in
        print("Now playing session active: \(success)")
    }

    return session
}
```

## Background Audio Configuration

### Audio Session Setup

Configure the audio session before starting playback to enable background audio.

```swift
import AVFoundation

func configureAudioSession() throws {
    let session = AVAudioSession.sharedInstance()
    try session.setCategory(.playback, mode: .default)
    try session.setActive(true)
}
```

### Info.plist Background Mode

Add `audio` to `UIBackgroundModes` in Info.plist:

```xml
<key>UIBackgroundModes</key>
<array>
    <string>audio</string>
</array>
```

### Handling Interruptions

For a custom audio session on iOS 27+, observe [deactivation](https://sosumi.ai/documentation/avfaudio/avaudiosession/didbecomeinactivenotification).
Read `AVAudioSession.DeactivationContext` from `deactivationContextKey`.
Pause on a system deactivation and retain the user’s playback intent separately.
On a [resumption recommendation](https://sosumi.ai/documentation/avfaudio/avaudiosession/resumptionrecommendationnotification),
read `AVAudioSession.ResumptionContext` from `resumptionContextKey`. Resume
only for `.shouldResume` if the user still wants the same item playing.

On iOS 26, use `AVAudioSession.interruptionNotification`. Pause on `.began`
and apply the same intent check on `.ended` with `.shouldResume`. Remove the
observers when the player stops owning the session.

### Route Change Handling

Pause playback when headphones are unplugged to avoid unexpected speaker output.

```swift
func observeRouteChanges() {
    NotificationCenter.default.addObserver(
        forName: AVAudioSession.routeChangeNotification,
        object: AVAudioSession.sharedInstance(),
        queue: .main
    ) { notification in
        guard let reasonValue = notification.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt,
              let reason = AVAudioSession.RouteChangeReason(rawValue: reasonValue) else {
            return
        }

        if reason == .oldDeviceUnavailable {
            // Headphones were unplugged -- pause playback
            pausePlayback()
        }
    }
}
```
