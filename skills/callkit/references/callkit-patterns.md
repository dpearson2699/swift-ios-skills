# CallKit + PushKit Extended Patterns

Use one retained manager for call state, signaling requests and provider actions. The app supplies the signaling and audio operations.

## Contents

- [Full Call Manager](#full-call-manager)
- [Hold and Mute Actions](#hold-and-mute-actions)
- [Multiple Concurrent Calls](#multiple-concurrent-calls)
- [Call State Tracking](#call-state-tracking)
- [Encrypted VoIP Push Filtering](#encrypted-voip-push-filtering)
- [Call Directory Incremental Updates](#call-directory-incremental-updates)
- [Testing VoIP Locally](#testing-voip-locally)

## Full Call Manager

```swift
import CallKit
import AVFoundation
import Observation

@Observable
@MainActor
final class VoIPCallManager: NSObject {
    let provider: CXProvider
    let callController = CXCallController()

    private(set) var activeCalls: [UUID: CallInfo] = [:]
    @ObservationIgnored private var connectTasks: [UUID: Task<Void, Never>] = [:]
    @ObservationIgnored private var timedOutActions: Set<UUID> = []
    @ObservationIgnored private var resetGeneration = 0

    struct CallInfo {
        let uuid: UUID
        let handle: String
        let isOutgoing: Bool
        var isOnHold: Bool = false
        var isMuted: Bool = false
        var isConnected: Bool = false
    }

    override init() {
        let config = CXProviderConfiguration()
        config.supportsVideo = true
        config.maximumCallGroups = 2
        config.maximumCallsPerCallGroup = 1
        config.supportedHandleTypes = [.phoneNumber]
        config.includesCallsInRecents = true

        provider = CXProvider(configuration: config)
        super.init()
        provider.setDelegate(self, queue: nil)
    }

    // MARK: - Incoming

    func reportIncoming(
        uuid: UUID,
        handle: String,
        callerName: String,
        hasVideo: Bool
    ) async throws {
        let update = CXCallUpdate()
        update.remoteHandle = CXHandle(type: .phoneNumber, value: handle)
        update.localizedCallerName = callerName
        update.hasVideo = hasVideo
        update.supportsHolding = true
        update.supportsDTMF = true
        update.supportsGrouping = false
        update.supportsUngrouping = false

        activeCalls[uuid] = CallInfo(
            uuid: uuid, handle: handle, isOutgoing: false
        )
        do {
            try await provider.reportNewIncomingCall(with: uuid, update: update)
        } catch {
            activeCalls.removeValue(forKey: uuid)
            throw error
        }
    }

    // MARK: - Outgoing

    @discardableResult
    func startCall(handle: String, hasVideo: Bool) async throws -> UUID {
        let uuid = UUID()
        let cxHandle = CXHandle(type: .phoneNumber, value: handle)
        let action = CXStartCallAction(call: uuid, handle: cxHandle)
        action.isVideo = hasVideo

        activeCalls[uuid] = CallInfo(
            uuid: uuid, handle: handle, isOutgoing: true
        )
        do {
            try await callController.request(CXTransaction(action: action))
        } catch {
            activeCalls.removeValue(forKey: uuid)
            throw error
        }
        return uuid
    }

    // MARK: - Actions

    func endCall(uuid: UUID) async throws {
        let action = CXEndCallAction(call: uuid)
        try await callController.request(CXTransaction(action: action))
    }

    func setHeld(uuid: UUID, onHold: Bool) async throws {
        let action = CXSetHeldCallAction(call: uuid, onHold: onHold)
        try await callController.request(CXTransaction(action: action))
    }

    func setMuted(uuid: UUID, muted: Bool) async throws {
        let action = CXSetMutedCallAction(call: uuid, muted: muted)
        try await callController.request(CXTransaction(action: action))
    }
}
```

## Hold and Mute Actions

Use `configureAudioSession()` from the main guide. Supply `connectToServer(callUUID:) async -> Bool`, `disconnectCall(_:)`, `pauseAudio(for:)`, `resumeAudio(for:)`, `setMicrophoneMuted(_:)`, `startAudioEngine()`, and `stopAudioEngine()` on `VoIPCallManager`. Pass `nil` for immediate `startedConnectingAt`, `connectedAt`, and `endedAt` dates so `CXProvider` records the current time, and report `connectedAt` only after `connectToServer` confirms the call. During iOS 26 call translation, mute app microphone input while keeping upstream audio active for translated audio.

```swift
extension VoIPCallManager: @MainActor CXProviderDelegate {
    private func endLocalCall(_ callUUID: UUID) {
        connectTasks.removeValue(forKey: callUUID)?.cancel()
        disconnectCall(callUUID)
        activeCalls.removeValue(forKey: callUUID)
    }

    private func failCall(_ callUUID: UUID, action: CXCallAction? = nil) {
        endLocalCall(callUUID)
        if let action, !action.isComplete { action.fail() }
        provider.reportCall(with: callUUID, endedAt: nil, reason: .failed)
    }

    func providerDidReset(_ provider: CXProvider) {
        resetGeneration += 1
        connectTasks.values.forEach { $0.cancel() }
        connectTasks.removeAll()
        timedOutActions.removeAll()
        activeCalls.keys.forEach { disconnectCall($0) }
        activeCalls.removeAll()
        stopAudioEngine()
    }

    func provider(
        _ provider: CXProvider,
        timedOutPerforming action: CXAction
    ) {
        guard let callAction = action as? CXCallAction,
              action is CXAnswerCallAction || action is CXStartCallAction else {
            return
        }
        if action is CXAnswerCallAction, connectTasks[callAction.callUUID] != nil {
            timedOutActions.insert(action.uuid)
        }
        endLocalCall(callAction.callUUID)
    }

    func provider(
        _ provider: CXProvider,
        perform action: CXSetHeldCallAction
    ) {
        guard !action.isComplete else { return }
        guard activeCalls[action.callUUID] != nil else {
            action.fail()
            return
        }
        activeCalls[action.callUUID]?.isOnHold = action.isOnHold
        if action.isOnHold {
            pauseAudio(for: action.callUUID)
        } else {
            resumeAudio(for: action.callUUID)
        }
        action.fulfill()
    }

    func provider(
        _ provider: CXProvider,
        perform action: CXSetMutedCallAction
    ) {
        guard !action.isComplete else { return }
        guard activeCalls[action.callUUID] != nil else {
            action.fail()
            return
        }
        activeCalls[action.callUUID]?.isMuted = action.isMuted
        setMicrophoneMuted(action.isMuted)
        action.fulfill()
    }

    func provider(
        _ provider: CXProvider,
        perform action: CXAnswerCallAction
    ) {
        guard !action.isComplete else { return }
        let callUUID = action.callUUID
        guard activeCalls[callUUID] != nil, connectTasks[callUUID] == nil else {
            action.fail()
            return
        }
        do {
            try configureAudioSession()
        } catch {
            failCall(callUUID, action: action)
            return
        }
        let generation = resetGeneration
        connectTasks[callUUID] = Task {
            let connected = await connectToServer(callUUID: callUUID)
            let timedOut = timedOutActions.remove(action.uuid) != nil || action.isComplete
            guard resetGeneration == generation else {
                if connected { disconnectCall(callUUID) }
                return
            }
            connectTasks.removeValue(forKey: callUUID)
            guard !timedOut, !Task.isCancelled, activeCalls[callUUID] != nil else {
                if connected { disconnectCall(callUUID) }
                activeCalls.removeValue(forKey: callUUID)
                if !timedOut { action.fail() }
                return
            }
            if connected {
                activeCalls[callUUID]?.isConnected = true
                action.fulfill()
            } else {
                failCall(callUUID, action: action)
            }
        }
    }

    func provider(
        _ provider: CXProvider,
        perform action: CXStartCallAction
    ) {
        guard !action.isComplete else { return }
        let callUUID = action.callUUID
        if activeCalls[callUUID] == nil {
            activeCalls[callUUID] = CallInfo(
                uuid: callUUID,
                handle: action.handle.value,
                isOutgoing: true
            )
        }
        do {
            try configureAudioSession()
        } catch {
            activeCalls.removeValue(forKey: callUUID)
            action.fail()
            return
        }
        action.fulfill()
        provider.reportOutgoingCall(with: callUUID, startedConnectingAt: nil)
        let generation = resetGeneration
        connectTasks[callUUID] = Task {
            let connected = await connectToServer(callUUID: callUUID)
            guard resetGeneration == generation else {
                if connected { disconnectCall(callUUID) }
                return
            }
            connectTasks.removeValue(forKey: callUUID)
            guard !Task.isCancelled, activeCalls[callUUID] != nil else {
                if connected { disconnectCall(callUUID) }
                return
            }
            if connected {
                activeCalls[callUUID]?.isConnected = true
                provider.reportOutgoingCall(with: callUUID, connectedAt: nil)
            } else {
                failCall(callUUID)
            }
        }
    }

    func provider(
        _ provider: CXProvider,
        perform action: CXEndCallAction
    ) {
        guard !action.isComplete else { return }
        endLocalCall(action.callUUID)
        action.fulfill()
    }

    func provider(
        _ provider: CXProvider,
        didActivate audioSession: AVAudioSession
    ) {
        startAudioEngine()
    }

    func provider(
        _ provider: CXProvider,
        didDeactivate audioSession: AVAudioSession
    ) {
        stopAudioEngine()
    }
}
```

## Multiple Concurrent Calls

Use the hold handler above when CallKit sends a `CXSetHeldCallAction`. Pause or resume only the media for `action.callUUID`. Keep other calls and their signaling alive.

Configure `maximumCallGroups` and `maximumCallsPerCallGroup` in
`CXProviderConfiguration` to control how many concurrent calls your app
supports.

## Call State Tracking

Use `CXCallObserver` to monitor call state changes from outside the provider
delegate:

```swift
import CallKit

final class CallStateObserver: NSObject, CXCallObserverDelegate {
    let observer = CXCallObserver()

    override init() {
        super.init()
        observer.setDelegate(self, queue: nil)
    }

    func callObserver(
        _ callObserver: CXCallObserver,
        callChanged call: CXCall
    ) {
        if call.hasEnded {
            print("Call \(call.uuid) ended")
        } else if call.hasConnected {
            print("Call \(call.uuid) connected")
        } else if call.isOutgoing {
            print("Outgoing call \(call.uuid) ringing")
        } else {
            print("Incoming call \(call.uuid) ringing")
        }
    }
}
```

## Encrypted VoIP Push Filtering

Use a notification service extension with
`CXProvider.reportNewIncomingVoIPPushPayload` only when server-side metadata
encryption means the server cannot determine whether the outgoing notification
is a VoIP call request or some other data. If the server knows the content is
a VoIP call, send a normal PushKit VoIP push instead.

```swift
import UserNotifications
import CallKit

final class NotificationService: UNNotificationServiceExtension {
    override func didReceive(
        _ request: UNNotificationRequest,
        withContentHandler contentHandler:
            @escaping (UNNotificationContent) -> Void
    ) {
        guard let encryptedPayload = request.content
            .userInfo["encrypted"] as? [AnyHashable: Any] else {
            contentHandler(request.content)
            return
        }

        let decryptedPayload = decryptPayload(encryptedPayload)

        CXProvider.reportNewIncomingVoIPPushPayload(
            decryptedPayload
        ) { error in
            if let error {
                // Show a missed-call notification instead
                let content = UNMutableNotificationContent()
                content.title = "Missed Call"
                content.body = decryptedPayload["callerName"] as? String ?? ""
                contentHandler(content)
            } else {
                // Call was reported; suppress the notification
                contentHandler(UNNotificationContent())
            }
        }
    }
}
```

This requires the `com.apple.developer.usernotifications.filtering` entitlement.

## Call Directory Incremental Updates

After the first full load, use incremental updates to add or remove entries
without reloading the entire dataset:

```swift
private func addOrRemoveIncrementalEntries(
    to context: CXCallDirectoryExtensionContext
) {
    let removedNumbers: [CXCallDirectoryPhoneNumber] = fetchRemovedNumbers()
    for number in removedNumbers {
        context.removeBlockingEntry(withPhoneNumber: number)
        context.removeIdentificationEntry(withPhoneNumber: number)
    }

    let newBlocked: [CXCallDirectoryPhoneNumber] = fetchNewBlockedNumbers()
    for number in newBlocked.sorted() {
        context.addBlockingEntry(withNextSequentialPhoneNumber: number)
    }

    let newIdentified: [(CXCallDirectoryPhoneNumber, String)] = fetchNewIdentified()
    for (number, label) in newIdentified.sorted(by: { $0.0 < $1.0 }) {
        context.addIdentificationEntry(
            withNextSequentialPhoneNumber: number,
            label: label
        )
    }
}
```

Call Directory data is bulk data. The system calls `beginRequest(with:)` when
loading the extension, not for each individual incoming call, so keep web
lookups and dataset sync in the containing app before reloading the extension.

## Testing VoIP Locally

### Simulating VoIP Pushes

Use the Push Notifications Console or a command-line tool to send test pushes.
The payload must target the VoIP topic (`<bundle-id>.voip`):

```json
{
    "aps": {},
    "handle": "+15551234567",
    "callerName": "Test Caller",
    "hasVideo": false
}
```

### Testing Without a Server

For development, you can bypass PushKit and directly call the incoming call
reporting method:

```swift
#if DEBUG
@MainActor
func simulateIncomingCall(using calls: VoIPCallManager) async throws {
    try await calls.reportIncoming(
        uuid: UUID(),
        handle: "+15551234567",
        callerName: "Test Caller",
        hasVideo: false
    )
}
#endif
```

### Checking Extension Status

Verify that the Call Directory extension is enabled:

```swift
CXCallDirectoryManager.sharedInstance.getEnabledStatusForExtension(
    withIdentifier: "com.example.app.CallDirectory"
) { status, error in
    switch status {
    case .enabled:
        print("Extension is enabled")
    case .disabled:
        print("Extension is disabled -- prompt user to enable in Settings")
    case .unknown:
        print("Status unknown")
    @unknown default:
        break
    }
}
```
