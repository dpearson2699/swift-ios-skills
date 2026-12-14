# Background Transfers and WebSocket

Patterns for background URLSession downloads/uploads and
URLSessionWebSocketTask with structured concurrency.

---

## Contents

- [Background URLSession Configuration](#background-urlsession-configuration)
- [Background Download Tasks](#background-download-tasks)
- [Handling Background Session Events](#handling-background-session-events)
- [Background Upload Tasks](#background-upload-tasks)
- [URLSessionWebSocketTask](#urlsessionwebsockettask)
- [WebSocket Reconnection Strategy](#websocket-reconnection-strategy)
- [WebSocket with Codable Messages](#websocket-with-codable-messages)
- [Background Session Gotchas](#background-session-gotchas)
- [Combining Background Downloads with SwiftUI Progress](#combining-background-downloads-with-swiftui-progress)
- [WebSocket Authentication](#websocket-authentication)
- [WebSocket Subprotocol Negotiation](#websocket-subprotocol-negotiation)

## Background URLSession Configuration

Background sessions allow HTTP/HTTPS upload and download transfers to continue
when the app is suspended or terminated by the system. The system manages the
transfer in a separate process and wakes the app on completion.

### Why Background Sessions

- Use them for long-running file transfers that should continue when the
  user leaves the app.
- Persist task metadata. Handle network errors, duplicate destinations
  and unavailable storage when the system delivers results.

If the user force-quits the app from the multitasking screen, iOS cancels the
background transfers and does not relaunch the app until the user opens it
again.

### Configuration

Isolate the manager to `@MainActor` so its lazy `URLSession` and stored system completion handler stay concurrency-safe while `nonisolated` delegate callbacks handle transfers and hand updates back to the main actor. Use a unique session identifier scoped to your bundle ID so the system reconnects pending background events after relaunch.

```swift
@MainActor
final class BackgroundDownloadManager: NSObject {
    static let shared = BackgroundDownloadManager()

    nonisolated let sessionID = "com.example.app.background-downloads"
    let downloadTracker = DownloadTracker()

    lazy var session: URLSession = {
        let config = URLSessionConfiguration.background(
            withIdentifier: sessionID
        )
        config.isDiscretionary = false
        config.sessionSendsLaunchEvents = true
        config.allowsExpensiveNetworkAccess = true
        config.allowsConstrainedNetworkAccess = false
        config.timeoutIntervalForResource = 24 * 60 * 60

        return URLSession(
            configuration: config,
            delegate: self,
            delegateQueue: nil
        )
    }()

    private var backgroundCompletionHandlers: [() -> Void] = []

    private override init() {
        super.init()
    }

    func handleBackgroundSessionEvents(
        identifier: String,
        completionHandler: @escaping () -> Void
    ) -> Bool {
        guard identifier == sessionID else {
            return false
        }
        backgroundCompletionHandlers.append(completionHandler)
        _ = session
        return true
    }

    func finishBackgroundEvents() {
        let handlers = backgroundCompletionHandlers
        backgroundCompletionHandlers.removeAll()
        for handler in handlers { handler() }
    }
}
```

### Key Configuration Options

| Property | Effect |
|---|---|
| `isDiscretionary` | Allow the system to defer nonurgent transfers for better power and network conditions. A start time is never guaranteed. |
| `sessionSendsLaunchEvents` | Relaunches the app when transfers complete. Required for completion handling. |
| `allowsConstrainedNetworkAccess` | `false` = honor Low Data Mode. Good for optional downloads. |
| `allowsExpensiveNetworkAccess` | Set to `false` to avoid expensive networks, including cellular and some personal hotspots. |
| `timeoutIntervalForResource` | Maximum time for the entire transfer. Default is 7 days. |

---

## Background Download Tasks

Background downloads must use `downloadTask(with:)`, not `data(for:)`.
The async/await overloads are not supported for background sessions --
you must use the delegate pattern.

```swift
extension BackgroundDownloadManager {
    func startDownload(
        from url: URL,
        earliestBeginDate: Date? = nil,
        expectedBytes: Int64 = 50 * 1024 * 1024
    ) -> URLSessionDownloadTask {
        downloadTracker.downloads[url] = .init()
        let task = session.downloadTask(with: url)
        task.earliestBeginDate = earliestBeginDate
        task.countOfBytesClientExpectsToSend = 0
        task.countOfBytesClientExpectsToReceive = expectedBytes
        task.resume()
        return task
    }

    func resumeDownload(with resumeData: Data) -> URLSessionDownloadTask {
        let task = session.downloadTask(withResumeData: resumeData)
        if let url = task.originalRequest?.url { downloadTracker.downloads[url] = .init() }
        task.resume()
        return task
    }
}
```

### Download Delegate

Check the HTTP response and move the temporary file before the delegate returns. Stage the replacement on the destination volume to protect an existing file. This example assumes one active transfer per URL and unique trusted filenames. For other sources, persist an app-selected destination per task.

```swift
extension BackgroundDownloadManager: URLSessionDownloadDelegate {
    nonisolated func urlSession(
        _ session: URLSession,
        downloadTask: URLSessionDownloadTask,
        didFinishDownloadingTo location: URL
    ) {
        let sourceURL = downloadTask.originalRequest?.url
        let fileManager = FileManager.default
        do {
            let destinationDir = try fileManager.url(
                for: .documentDirectory,
                in: .userDomainMask,
                appropriateFor: nil,
                create: true
            )
            guard let response = downloadTask.response as? HTTPURLResponse,
                  (200..<300).contains(response.statusCode) else {
                throw URLError(.badServerResponse)
            }
            let rawName = sourceURL?.lastPathComponent
            let filename = if let rawName, !rawName.isEmpty, !rawName.contains("/"), rawName != ".", rawName != ".." {
                rawName
            } else {
                UUID().uuidString
            }
            let destination = destinationDir.appendingPathComponent(filename)
            let stagingDir = try fileManager.url(
                for: .itemReplacementDirectory,
                in: .userDomainMask,
                appropriateFor: destinationDir,
                create: true
            )
            defer { try? fileManager.removeItem(at: stagingDir) }

            let stagedURL = stagingDir.appendingPathComponent(filename)
            try fileManager.moveItem(at: location, to: stagedURL)
            _ = try fileManager.replaceItemAt(destination, withItemAt: stagedURL)

            if let sourceURL {
                DispatchQueue.main.async { [self] in
                    downloadTracker.markCompleted(for: sourceURL)
                }
            }
        } catch {
            if let sourceURL {
                DispatchQueue.main.async { [self] in
                    downloadTracker.markFailed(for: sourceURL)
                }
            }
        }
    }

    nonisolated func urlSession(
        _ session: URLSession,
        downloadTask: URLSessionDownloadTask,
        didWriteData bytesWritten: Int64,
        totalBytesWritten: Int64,
        totalBytesExpectedToWrite: Int64
    ) {
        guard
            totalBytesExpectedToWrite > 0,
            let sourceURL = downloadTask.originalRequest?.url
        else {
            return
        }
        let progress = Double(totalBytesWritten) / Double(totalBytesExpectedToWrite)
        reportProgress(for: sourceURL, fraction: progress)
    }

    nonisolated func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        didCompleteWithError error: (any Error)?
    ) {
        guard let error else { return }

        let nsError = error as NSError
        if let resumeData = nsError.userInfo[NSURLSessionDownloadTaskResumeData] as? Data {
            saveResumeData(resumeData, for: task)
        }
        if let sourceURL = task.originalRequest?.url {
            DispatchQueue.main.async { [self] in
                downloadTracker.markFailed(for: sourceURL)
            }
        }
    }

    nonisolated private func saveResumeData(_ data: Data, for task: URLSessionTask) {
        let path = FileManager.default.temporaryDirectory
            .appendingPathComponent("resume-\(task.taskIdentifier).data")
        try? data.write(to: path, options: .atomic)
    }
}
```

---

## Handling Background Session Events

When the system completes a background transfer and the app is not
running, it relaunches the app and calls the `AppDelegate` method. If you use
the completion-handler overload, call the system's completion handler after
processing all events.

### UIKit App Delegate

Store the system completion handler before accessing `session` for the matching identifier so reconnected delegate callbacks find it ready, then call and clear it on the main actor after `URLSession` finishes delivering background events.

```swift
final class AppDelegate: UIResponder, UIApplicationDelegate {
    func application(
        _ application: UIApplication,
        handleEventsForBackgroundURLSession identifier: String,
        completionHandler: @escaping () -> Void
    ) {
        let handled = BackgroundDownloadManager.shared.handleBackgroundSessionEvents(
            identifier: identifier,
            completionHandler: completionHandler
        )
        if !handled {
            completionHandler()
        }
    }
}
```

### Session-Level Delegate

```swift
extension BackgroundDownloadManager: URLSessionDelegate {
    nonisolated func urlSessionDidFinishEvents(
        forBackgroundURLSession session: URLSession
    ) {
        guard session.configuration.identifier == sessionID else { return }
        DispatchQueue.main.async { [self] in
            finishBackgroundEvents()
        }
    }
}
```

### SwiftUI App with AppDelegate Adapter

```swift
@main
struct MyApp: App {
    @UIApplicationDelegateAdaptor(AppDelegate.self) var appDelegate

    var body: some Scene {
        WindowGroup {
            ContentView()
        }
    }
}
```

**Important:** For the handler-based `UIApplicationDelegate` overload, the
completion handler must be called exactly once and on the main thread. Failing
to call it causes the system to take a snapshot of the app in the wrong state
and may waste background runtime.

---

## Background Upload Tasks

Background uploads require data from a file, not from memory.

```swift
extension BackgroundDownloadManager {
    func startUpload(
        to url: URL,
        fileURL: URL,
        method: String = "POST",
        headers: [String: String] = [:]
    ) -> URLSessionUploadTask {
        var request = URLRequest(url: url)
        request.httpMethod = method
        for (key, value) in headers {
            request.setValue(value, forHTTPHeaderField: key)
        }

        let task = session.uploadTask(with: request, fromFile: fileURL)
        task.resume()
        return task
    }
}
```

### Upload Delegate Methods

```swift
extension BackgroundDownloadManager {
    nonisolated func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        didSendBodyData bytesSent: Int64,
        totalBytesSent: Int64,
        totalBytesExpectedToSend: Int64
    ) {
        guard
            totalBytesExpectedToSend > 0,
            let targetURL = task.originalRequest?.url
        else {
            return
        }
        let progress = Double(totalBytesSent) / Double(totalBytesExpectedToSend)
        reportProgress(for: targetURL, fraction: progress)
    }
}
```

**Constraints of background uploads:**
- Data must come from a file (`uploadTask(with:fromFile:)`).
- `uploadTask(with:from: Data)` is not supported in background sessions.
- Write multipart form data to a temporary file first, then upload.

---

## URLSessionWebSocketTask

`URLSessionWebSocketTask` provides native WebSocket support without
third-party libraries. Available since iOS 13. WebSockets use `ws:` or `wss:`
URLs and are foreground/default-session realtime networking; background
URLSession configuration does not make a WebSocket connection durable after
suspension.

### Basic Connection

```swift
@available(iOS 15.0, *)
final class WebSocketConnection: Sendable {
    private let task: URLSessionWebSocketTask

    init(url: URL, session: URLSession = .shared) {
        self.task = session.webSocketTask(with: url)
    }

    func connect() {
        task.resume()
    }

    func disconnect(reason: String? = nil) {
        task.cancel(with: .normalClosure, reason: reason?.data(using: .utf8))
    }

    func send(_ message: URLSessionWebSocketTask.Message) async throws {
        try await task.send(message)
    }

    func send(text: String) async throws {
        try await task.send(.string(text))
    }

    func send(data: Data) async throws {
        try await task.send(.data(data))
    }

    func receive() async throws -> URLSessionWebSocketTask.Message {
        try await task.receive()
    }
}
```

### WebSocket with Structured Concurrency

Use a dedicated foreground session for one consumer. A call to `resume()`
starts the task. Only [the handshake callback](https://sosumi.ai/documentation/foundation/urlsessionwebsocketdelegate/urlsession(_:websockettask:didopenwithprotocol:))
confirms the connection. Foundation can queue reads and writes before
that point. Drive any keepalive from a caller-owned task and disconnect
on timeout.

The stream owns the receive loop. Finishing or canceling it invalidates
only that session. The connection ID protects a replacement from late
teardown. This chat example assumes a low message rate and an active
reader. For sustained traffic, bound buffering and define an explicit
overflow or resynchronization policy.

```swift
import Foundation

actor WebSocketManager {
    enum ConnectionError: Error, Sendable {
        case notConnected
    }

    enum Event: Sendable {
        case connected
        case text(String)
        case data(Data)
        case disconnected(URLSessionWebSocketTask.CloseCode, Data?)
        case error(any Error)
    }

    private struct ActiveConnection {
        let id: UInt64
        let task: URLSessionWebSocketTask
        let continuation: AsyncStream<Event>.Continuation
    }

    private nonisolated final class HandshakeDelegate: NSObject, URLSessionWebSocketDelegate, Sendable {
        private let onOpen: @Sendable () -> Void

        init(onOpen: @escaping @Sendable () -> Void) {
            self.onOpen = onOpen
        }

        func urlSession(
            _ session: URLSession,
            webSocketTask: URLSessionWebSocketTask,
            didOpenWithProtocol protocol: String?
        ) {
            onOpen()
        }
    }

    private let url: URL
    private let makeConfiguration: @Sendable () -> URLSessionConfiguration
    private var nextConnectionID: UInt64 = 0
    private var activeConnection: ActiveConnection?

    init(
        url: URL,
        makeConfiguration: @escaping @Sendable () -> URLSessionConfiguration = { .default }
    ) {
        self.url = url
        self.makeConfiguration = makeConfiguration
    }

    func events() -> AsyncStream<Event> {
        disconnect()

        nextConnectionID &+= 1
        let connectionID = nextConnectionID
        let (stream, continuation) = AsyncStream.makeStream(of: Event.self)
        let delegate = HandshakeDelegate {
            continuation.yield(.connected)
        }
        let session = URLSession(
            configuration: makeConfiguration(),
            delegate: delegate,
            delegateQueue: nil
        )
        let wsTask = session.webSocketTask(with: url)
        let receiveTask = Task {
            await Self.receiveLoop(task: wsTask, continuation: continuation)
        }

        activeConnection = ActiveConnection(
            id: connectionID,
            task: wsTask,
            continuation: continuation
        )

        continuation.onTermination = { @Sendable [weak self] _ in
            receiveTask.cancel()
            wsTask.cancel(with: .normalClosure, reason: nil)
            session.invalidateAndCancel()
            guard let manager = self else { return }
            Task {
                await manager.clearConnection(id: connectionID)
            }
        }

        wsTask.resume()
        return stream
    }

    func send(text: String) async throws {
        guard let task = activeConnection?.task else {
            throw ConnectionError.notConnected
        }
        try await task.send(.string(text))
    }

    func send(data: Data) async throws {
        guard let task = activeConnection?.task else {
            throw ConnectionError.notConnected
        }
        try await task.send(.data(data))
    }

    func ping() async throws {
        guard let task = activeConnection?.task else {
            throw ConnectionError.notConnected
        }
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, any Error>) in
            task.sendPing { error in
                if let error {
                    continuation.resume(throwing: error)
                } else {
                    continuation.resume()
                }
            }
        }
    }

    func disconnect() {
        guard let connection = activeConnection else { return }
        activeConnection = nil
        connection.continuation.finish()
    }

    private func clearConnection(id: UInt64) {
        guard activeConnection?.id == id else { return }
        activeConnection = nil
    }

    private static func receiveLoop(
        task: URLSessionWebSocketTask,
        continuation: AsyncStream<Event>.Continuation
    ) async {
        while !Task.isCancelled {
            do {
                let message = try await task.receive()
                switch message {
                case .string(let text):
                    continuation.yield(.text(text))
                case .data(let data):
                    continuation.yield(.data(data))
                @unknown default:
                    break
                }
            } catch {
                guard !Task.isCancelled else { break }
                let closeCode = task.closeCode
                let closeReason = task.closeReason
                if closeCode == .invalid {
                    continuation.yield(.error(error))
                } else {
                    continuation.yield(.disconnected(closeCode, closeReason))
                }
                break
            }
        }
        continuation.finish()
    }
}
```

### Usage in SwiftUI

Iterate `wsManager.events()` directly inside SwiftUI `.task` so view disappearance cancels the stream and tears down the socket automatically. Surface send, transport, and UTF-8 decode failures on observable state.

```swift
import Observation
import SwiftUI

nonisolated struct ChatMessage: Identifiable, Sendable {
    let id = UUID()
    let text: String
    let isOutgoing: Bool
}

@MainActor
@Observable final class ChatStore {
    enum ConnectionState: Sendable {
        case disconnected
        case connecting
        case connected
    }

    var messages: [ChatMessage] = []
    var connectionState: ConnectionState = .disconnected
    var lastError: String?

    private let wsManager: WebSocketManager
    private var runID = 0

    init(wsManager: WebSocketManager) {
        self.wsManager = wsManager
    }

    func run() async {
        guard !Task.isCancelled else { return }
        runID += 1
        let id = runID
        connectionState = .connecting
        lastError = nil
        let stream = await wsManager.events()
        for await event in stream {
            guard id == runID, !Task.isCancelled else { break }
            handleEvent(event)
        }
        if id == runID { connectionState = .disconnected }
    }

    func sendMessage(_ text: String) async {
        do {
            try await wsManager.send(text: text)
            lastError = nil
            messages.append(ChatMessage(text: text, isOutgoing: true))
        } catch {
            lastError = error.localizedDescription
        }
    }

    func disconnect() async {
        runID += 1
        connectionState = .disconnected
        await wsManager.disconnect()
    }

    private func handleEvent(_ event: WebSocketManager.Event) {
        switch event {
        case .connected:
            connectionState = .connected
            lastError = nil
        case .text(let text):
            messages.append(ChatMessage(text: text, isOutgoing: false))
        case .data(let data):
            if let text = String(data: data, encoding: .utf8) {
                messages.append(ChatMessage(text: text, isOutgoing: false))
            } else {
                lastError = "Received non-UTF-8 binary payload."
            }
        case .disconnected:
            connectionState = .disconnected
        case .error(let error):
            connectionState = .disconnected
            lastError = error.localizedDescription
        }
    }
}

struct ChatView: View {
    let store: ChatStore

    var body: some View {
        List(store.messages) { message in
            Text(message.text)
        }
        .task {
            await store.run()
        }
    }
}
```

---

## WebSocket Reconnection Strategy

Retry only selected transient transport errors and close codes. Stop on
normal closure, policy rejection or cancellation. Limit consecutive
retries, checking the cap before sleeping. Only a successful handshake
resets the delay and failure count. Supply a monotonic clock. In a fleet,
add jitter and a limit on rapid open-close cycles.

```swift
import Foundation

actor ReconnectingWebSocket {
    private struct ActiveRun {
        let id: UInt64
        let task: Task<Void, Never>
        let continuation: AsyncStream<WebSocketManager.Event>.Continuation
        var currentManager: WebSocketManager?
    }

    private let url: URL
    private let clock: any Clock<Duration>
    private let makeConfiguration: @Sendable () -> URLSessionConfiguration
    private let maxReconnectAttempts: Int
    private let initialDelay: Duration
    private let maxDelay: Duration

    private var nextRunID: UInt64 = 0
    private var activeRun: ActiveRun?

    init(
        url: URL,
        clock: any Clock<Duration>,
        makeConfiguration: @escaping @Sendable () -> URLSessionConfiguration = { .default },
        maxReconnectAttempts: Int = 5,
        initialDelay: Duration = .seconds(1),
        maxDelay: Duration = .seconds(60)
    ) {
        self.url = url
        self.clock = clock
        self.makeConfiguration = makeConfiguration
        self.maxReconnectAttempts = max(0, maxReconnectAttempts)
        self.initialDelay = max(.zero, initialDelay)
        self.maxDelay = max(self.initialDelay, maxDelay)
    }

    func events() -> AsyncStream<WebSocketManager.Event> {
        cancelActiveRun()

        nextRunID &+= 1
        let runID = nextRunID
        let (stream, continuation) = AsyncStream.makeStream(of: WebSocketManager.Event.self)
        let url = self.url
        let clock = self.clock
        let makeConfiguration = self.makeConfiguration
        let maxReconnectAttempts = self.maxReconnectAttempts
        let initialDelay = self.initialDelay
        let maxDelay = self.maxDelay

        let loopTask = Task { [weak self] in
            var failedAttempts = 0
            var nextDelay = initialDelay

            while !Task.isCancelled {
                let manager = WebSocketManager(
                    url: url,
                    makeConfiguration: makeConfiguration
                )
                let registered = await self?.register(manager: manager, for: runID) ?? false
                guard registered else {
                    await manager.disconnect()
                    break
                }

                let innerStream = await manager.events()
                var retry = false
                for await event in innerStream {
                    guard !Task.isCancelled else { break }
                    retry = Self.isTransient(event)
                    if case .connected = event {
                        failedAttempts = 0
                        nextDelay = initialDelay
                    }
                    continuation.yield(event)
                }

                await manager.disconnect()
                await self?.clearManager(manager, for: runID)

                guard retry, !Task.isCancelled else { break }
                let stillActive = await self?.isRunActive(runID) ?? false
                guard stillActive, failedAttempts < maxReconnectAttempts else { break }

                failedAttempts += 1
                let delay = nextDelay
                nextDelay = nextDelay < maxDelay / 2 ? nextDelay * 2 : maxDelay

                do {
                    try await clock.sleep(for: delay)
                } catch {
                    break
                }
            }

            continuation.finish()
            await self?.finishRun(id: runID)
        }

        activeRun = ActiveRun(
            id: runID,
            task: loopTask,
            continuation: continuation,
            currentManager: nil
        )

        continuation.onTermination = { @Sendable [weak self] _ in
            loopTask.cancel()
            guard let socket = self else { return }
            Task {
                await socket.stop(runID: runID)
            }
        }

        return stream
    }

    func send(text: String) async throws {
        guard let manager = activeRun?.currentManager else {
            throw WebSocketManager.ConnectionError.notConnected
        }
        try await manager.send(text: text)
    }

    func send(data: Data) async throws {
        guard let manager = activeRun?.currentManager else {
            throw WebSocketManager.ConnectionError.notConnected
        }
        try await manager.send(data: data)
    }

    func disconnect() async {
        guard let run = activeRun else { return }
        activeRun = nil
        run.task.cancel()
        run.continuation.finish()
        if let manager = run.currentManager {
            await manager.disconnect()
        }
        await run.task.value
    }

    private static func isTransient(_ event: WebSocketManager.Event) -> Bool {
        switch event {
        case .disconnected(let code, _):
            return [.goingAway, .abnormalClosure, .internalServerError].contains(code)
        case .error(let error as URLError):
            return [.timedOut, .networkConnectionLost, .notConnectedToInternet,
                    .cannotConnectToHost, .dnsLookupFailed].contains(error.code)
        default:
            return false
        }
    }

    private func cancelActiveRun() {
        guard let run = activeRun else { return }
        activeRun = nil
        run.task.cancel()
        run.continuation.finish()
    }

    private func stop(runID: UInt64) {
        guard activeRun?.id == runID else { return }
        cancelActiveRun()
    }

    private func finishRun(id: UInt64) {
        guard activeRun?.id == id else { return }
        activeRun = nil
    }

    private func register(manager: WebSocketManager, for runID: UInt64) -> Bool {
        guard var run = activeRun, run.id == runID else { return false }
        run.currentManager = manager
        activeRun = run
        return true
    }

    private func clearManager(_ manager: WebSocketManager, for runID: UInt64) {
        guard var run = activeRun, run.id == runID, run.currentManager === manager else { return }
        run.currentManager = nil
        activeRun = run
    }

    private func isRunActive(_ runID: UInt64) -> Bool {
        activeRun?.id == runID
    }
}
```

---

## WebSocket with Codable Messages

Map the raw sequence directly so the consumer controls cancellation.
Create a codec per operation and report invalid envelopes separately
from transport failures. Decode `payload` according to its message type.

```swift
import Foundation

protocol WebSocketMessage: Codable, Sendable {
    nonisolated static var messageType: String { get }
}

nonisolated struct TypedWebSocketTransport: Sendable {
    enum DecodedEvent: Sendable {
        case connected
        case message(type: String, payload: Data)
        case disconnected(URLSessionWebSocketTask.CloseCode)
        case decodeError(any Error)
        case error(any Error)
    }

    private struct MessageEnvelope: Codable, Sendable {
        let type: String
        let payload: Data
    }

    private let manager: WebSocketManager

    init(manager: WebSocketManager) {
        self.manager = manager
    }

    func send<T: WebSocketMessage>(_ message: T) async throws {
        let encoder = JSONEncoder()
        let envelope = MessageEnvelope(
            type: T.messageType,
            payload: try encoder.encode(message)
        )
        let data = try encoder.encode(envelope)
        try await manager.send(data: data)
    }

    func typedEvents() async -> AsyncMapSequence<AsyncStream<WebSocketManager.Event>, DecodedEvent> {
        let events = await manager.events()
        return events.map { Self.decodeEvent($0, decoder: JSONDecoder()) }
    }

    private static func decodeEvent(
        _ event: WebSocketManager.Event,
        decoder: JSONDecoder
    ) -> DecodedEvent {
        switch event {
        case .connected:
            return .connected
        case .data(let data):
            return decodeEnvelope(from: data, decoder: decoder)
        case .text(let text):
            return decodeEnvelope(from: Data(text.utf8), decoder: decoder)
        case .disconnected(let code, _):
            return .disconnected(code)
        case .error(let error):
            return .error(error)
        }
    }

    private static func decodeEnvelope(
        from data: Data,
        decoder: JSONDecoder
    ) -> DecodedEvent {
        do {
            let envelope = try decoder.decode(MessageEnvelope.self, from: data)
            return .message(type: envelope.type, payload: envelope.payload)
        } catch {
            return .decodeError(error)
        }
    }
}
```
---

## Background Session Gotchas

### The session identifier must be unique per app
If two sessions share the same identifier, events may be delivered to
the wrong delegate. Use your bundle identifier as a prefix.

### Background sessions do not support async/await overloads
The `data(for:)` and `download(for:)` async methods are not available
on background sessions. Use `downloadTask(with:)` and the delegate.

### Only download and upload tasks are supported
Data tasks (`dataTask`) are not supported in background sessions. Convert
data requests to download tasks if needed for background execution.
WebSocket tasks are not background transfer tasks; reconnect them when the app
is active again.

### The app may be terminated and relaunched
Store any state you need (task identifiers, file destinations) to disk.
Do not rely on in-memory state surviving a background relaunch.
User force-quit is different from system termination: iOS cancels outstanding
background transfers and will not relaunch the app automatically.

### File must be moved or opened in didFinishDownloadingTo
The temporary file at `location` is available until the delegate method
returns. Move it to preserve it, or open it for reading before returning.

### Call the system completion handler exactly once
Store the completion handler from
`application(_:handleEventsForBackgroundURLSession:completionHandler:)`
and invoke it in `urlSessionDidFinishEvents(forBackgroundURLSession:)`
on the main thread.

### Test on a real device
Background session behavior differs significantly between the Simulator
and real devices. Always test background transfers on hardware.

---

## Combining Background Downloads with SwiftUI Progress

Bridge the delegate-based background download to an `@Observable` model
for live UI updates.

```swift
@MainActor
@Observable final class DownloadTracker {
    var downloads: [URL: DownloadProgress] = [:]

    struct DownloadProgress: Sendable {
        var fractionCompleted: Double = 0
        var state: State = .downloading

        enum State: Sendable { case downloading, completed, failed }
    }

    func updateProgress(for url: URL, fraction: Double) {
        var item = downloads[url, default: DownloadProgress()]
        guard item.state == .downloading else { return }
        item.fractionCompleted = fraction
        downloads[url] = item
    }

    func markCompleted(for url: URL) {
        downloads[url] = DownloadProgress(fractionCompleted: 1, state: .completed)
    }

    func markFailed(for url: URL) {
        downloads[url, default: DownloadProgress()].state = .failed
    }
}
```

Forward progress, completion and failure callbacks from the serial delegate queue to the main queue in delivery order. Use that same queue for the system completion handler.

```swift
extension BackgroundDownloadManager {
    nonisolated func reportProgress(for url: URL, fraction: Double) {
        DispatchQueue.main.async { [self] in
            downloadTracker.updateProgress(for: url, fraction: fraction)
        }
    }
}
```

---

## WebSocket Authentication

WebSocket connections often require authentication via a token in the
initial handshake (either as a query parameter or a custom header).

```swift
func authenticatedWebSocket(
    baseURL: URL,
    token: String
) -> URLSessionWebSocketTask {
    // Option 1: Token as query parameter
    guard var components = URLComponents(url: baseURL, resolvingAgainstBaseURL: true) else {
        preconditionFailure("Invalid URL components for: \(baseURL)")
    }
    components.queryItems = [URLQueryItem(name: "token", value: token)]
    guard let authenticatedURL = components.url else {
        preconditionFailure("Failed to construct URL from components")
    }
    let task = URLSession.shared.webSocketTask(with: authenticatedURL)

    // Option 2: Token as custom header (use URLRequest)
    var request = URLRequest(url: baseURL)
    request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    let taskWithHeader = URLSession.shared.webSocketTask(with: request)

    return taskWithHeader
}
```

**Prefer the header approach** when the server supports it. Query
parameters may appear in server access logs, which is a security
concern for tokens.

---

## WebSocket Subprotocol Negotiation

```swift
// Request a specific subprotocol (e.g., graphql-ws)
let task = URLSession.shared.webSocketTask(
    with: url,
    protocols: ["graphql-transport-ws"]
)
task.resume()

// After connection, verify the negotiated protocol
// via the URLSessionWebSocketDelegate
```

```swift
extension WebSocketConnection: URLSessionWebSocketDelegate {
    nonisolated func urlSession(
        _ session: URLSession,
        webSocketTask: URLSessionWebSocketTask,
        didOpenWithProtocol protocol: String?
    ) {
        print("Connected with protocol: \(`protocol` ?? "none")")
    }

    nonisolated func urlSession(
        _ session: URLSession,
        webSocketTask: URLSessionWebSocketTask,
        didCloseWith closeCode: URLSessionWebSocketTask.CloseCode,
        reason: Data?
    ) {
        let reasonString = reason.flatMap { String(data: $0, encoding: .utf8) }
        print("Closed: \(closeCode) - \(reasonString ?? "no reason")")
    }
}
```
