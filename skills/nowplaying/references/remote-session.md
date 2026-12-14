# Handle remote playback in an extension

Share `RemotePlaybackAttributes` with the iOS 27 app. Keep the `@main`
entry point in the extension. Supply an authenticated `RemoteAPI` client
for playback and volume changes on the receiver.

```swift
import ExtensionFoundation
import Foundation
import NowPlaying
import Observation

nonisolated struct RemotePlaybackAttributes: RemoteMediaSessionAttributes, Sendable {
    var id: String
    var isPlaying: Bool
    var elapsedTime: TimeInterval
    var timestamp: Date
    var title: String
    var artist: String
    var album: String
    var duration: TimeInterval
    var speakerID: String
    var speakerName: String
    var volume: Float
}

@main
struct RemotePlaybackExtension: nonisolated RemoteMediaSessionExtension {
    var configuration: RemoteMediaSessionExtensionConfiguration<Self> {
        RemoteMediaSessionExtensionConfiguration(extension: self)
    }

    func session(_ attributes: RemotePlaybackAttributes) async throws -> RemoteSpeakerSession {
        RemoteSpeakerSession(attributes: attributes)
    }
}

@Observable
@MainActor
final class RemoteSpeakerSession: RemoteMediaSessionRepresentable {
    nonisolated let id: String
    var attributes: RemotePlaybackAttributes

    init(attributes: RemotePlaybackAttributes) {
        self.id = attributes.id
        self.attributes = attributes
    }

    func update(_ attributes: RemotePlaybackAttributes) {
        self.attributes = attributes
    }

    var content: (any MediaContentRepresentable)? {
        MusicContent(
            id: attributes.id,
            songTitle: attributes.title,
            artistName: attributes.artist,
            albumName: attributes.album,
            type: .audio,
            duration: .finite(attributes.duration),
            artwork: nil
        )
    }

    var playbackSnapshot: MediaPlaybackSnapshot? {
        MediaPlaybackSnapshot(
            state: attributes.isPlaying ? .playing() : .paused,
            elapsedTime: attributes.elapsedTime,
            timestamp: attributes.timestamp
        )
    }

    var commands: [MediaCommand] {
        [
            .play { try await RemoteAPI.shared.play(sessionID: self.id) },
            .pause { try await RemoteAPI.shared.pause(sessionID: self.id) }
        ]
    }

    var devices: [NowPlaying.MediaDevice] {
        [
            NowPlaying.MediaDevice(
                id: attributes.speakerID,
                name: attributes.speakerName,
                type: .speaker,
                capabilities: [
                    .absoluteVolume(attributes.volume) { newLevel in
                        try await RemoteAPI.shared.setVolume(newLevel, deviceID: self.attributes.speakerID)
                    }
                ]
            )
        ]
    }
}
```
