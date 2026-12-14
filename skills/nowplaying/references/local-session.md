# Publish local playback

In the iOS 27 app, inject the player’s command handler and a `Sendable` catalog `Track`. Update elapsed time and its timestamp together after playback changes.

```swift
import AVFAudio
import Foundation
import NowPlaying
import Observation

@Observable
@MainActor
final class AudioPlayer: MediaSessionRepresentable {
    enum Command {
        case play, pause, next, previous, seek(TimeInterval)
    }

    nonisolated let id: String
    private let perform: @MainActor (Command) async throws -> Void

    init(id: String, timestamp: Date, perform: @escaping @MainActor (Command) async throws -> Void) {
        self.id = id
        self.snapshotTimestamp = timestamp
        self.perform = perform
    }

    var currentTrack: Track?
    var isPlaying = false
    var elapsedTime: TimeInterval = 0
    var snapshotTimestamp: Date
    var hasNextTrack = false
    var hasPreviousTrack = false

    private var session: MediaSession<AudioPlayer>?

    var content: (any MediaContentRepresentable)? {
        guard let track = currentTrack else { return nil }
        var item = MusicContent(
            id: track.id,
            songTitle: track.title,
            artistName: track.artist,
            albumName: track.album,
            type: .audio,
            duration: .finite(track.duration),
            artwork: Artwork(id: track.artworkID) { _ in
                let (data, _) = try await URLSession.shared.data(from: track.artworkURL)
                return try ArtworkRepresentation(data: data)
            }
        )
        item.isExplicit = track.isExplicit
        item.genre = track.genre
        return item
    }

    var playbackSnapshot: MediaPlaybackSnapshot? {
        MediaPlaybackSnapshot(
            state: isPlaying ? .playing(rate: 1.0) : .paused,
            elapsedTime: elapsedTime,
            timestamp: snapshotTimestamp
        )
    }

    var commands: [MediaCommand] {
        [
            .play { try await self.perform(.play) },
            .pause { try await self.perform(.pause) },
            .next { try await self.perform(.next) }.enabled(hasNextTrack),
            .previous { try await self.perform(.previous) }.enabled(hasPreviousTrack),
            .seekToPosition { time in
                try await self.perform(.seek(time))
            }
        ]
    }

    func activate() async throws {
        let audioSession = AVAudioSession.sharedInstance()
        try audioSession.setCategory(.playback, mode: .default)
        try audioSession.setActive(true)

        let mediaSession = MediaSession(self)
        do {
            try await mediaSession.requestToBecomeApplicationPrimary()
            session = mediaSession
        } catch {
            try? audioSession.setActive(false, options: .notifyOthersOnDeactivation)
            throw error
        }
    }

    func promoteToSystemPrimary() async throws {
        try await session?.requestToBecomeSystemPrimary()
    }

    func deactivate() throws {
        session = nil
        try AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
    }
}
```
