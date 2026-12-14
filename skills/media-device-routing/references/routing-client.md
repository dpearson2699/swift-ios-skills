# Control playback in a companion app

Use this iOS 27 client for `.application` mode. Retain the coordinator
while observing routes and call `stopObserving()` when the player closes.
The app supplies its stream URL and validates messages from the receiver.

```swift
import AVKit
import AVSystemRouting
import CoreMedia
import Foundation

@MainActor
final class RemoteRouteCoordinator: AVSystemRouteControllerObserver, AVSystemRouteDataDelegate {
    private var activeRoute: AVSystemRoute?
    private var routeSession: AVSystemRouteSession?
    private var mediaSession: AVSystemRouteMediaSession?
    private let streamURL: URL

    private let handleMessage: @Sendable (Data) async throws -> Void

    init(streamURL: URL, handleMessage: @escaping @Sendable (Data) async throws -> Void) {
        self.streamURL = streamURL
        self.handleMessage = handleMessage
    }

    func startObserving() -> Bool {
        guard AVSystemRouteController.supportedExtensionAvailable else { return false }
        return AVSystemRouteController.shared.addObserver(self)
    }

    func stopObserving() {
        teardownSession()
        AVSystemRouteController.shared.removeObserver(self)
    }

    func systemRouteController(
        _ controller: AVSystemRouteController,
        handle event: AVSystemRouteEvent
    ) async -> Bool {
        switch event.reason {
        case .activate:
            return await startSession(on: event.route)
        case .deactivate:
            if activeRoute === event.route { teardownSession() }
            return true
        @unknown default:
            return false
        }
    }

    private func startSession(on route: AVSystemRoute) async -> Bool {
        guard routeSession == nil else { return false }
        let session = AVSystemRouteSession(url: streamURL, mode: .application)
        guard route.addSession(session) else { return false }

        activeRoute = route
        routeSession = session
        do {
            let started = try await session.start()
            guard routeSession === session else { return false }
            mediaSession = started
            started.dataChannel?.dataDelegate = self
            return true
        } catch {
            if routeSession === session { teardownSession() }
            return false
        }
    }

    func seekAndResume(seconds: Double) {
        guard let control = mediaSession?.playbackControl else { return }
        control.seek(to: CMTime(seconds: seconds, preferredTimescale: 600), tolerance: .zero)
        control.isPlaying = true
    }

    func sendControlMessage(_ payload: Data) async throws {
        guard let channel = mediaSession?.dataChannel else { return }
        try await channel.send(payload)
    }

    func receive(_ data: Data) async throws {
        try await handleMessage(data)
    }

    private func teardownSession() {
        if let routeSession {
            routeSession.stop()
            activeRoute?.removeSession(routeSession)
        }
        mediaSession = nil
        routeSession = nil
        activeRoute = nil
    }
}
```
