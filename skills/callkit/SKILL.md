---
name: callkit
description: "Implement VoIP calling with CallKit and PushKit. Use when building incoming/outgoing call flows, registering for VoIP push notifications, configuring CXProvider and CXCallController, handling call actions, coordinating audio sessions, or creating Call Directory extensions for caller ID and call blocking."
---

# CallKit

Build VoIP calling features that integrate with the native iOS call UI using
CallKit and PushKit. Covers incoming/outgoing call flows, VoIP push
registration, audio session coordination, and call directory extensions.

## Contents

- [Setup](#setup)
- [Provider Configuration](#provider-configuration)
- [Incoming Call Flow](#incoming-call-flow)
- [Outgoing Call Flow](#outgoing-call-flow)
- [PushKit VoIP Registration](#pushkit-voip-registration)
- [Audio Session Coordination](#audio-session-coordination)
- [Call Directory Extension and Manager](#call-directory-extension-and-manager)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Setup

### Project Configuration

1. Enable the **Voice over IP** background mode in Signing & Capabilities
2. Add the **Push Notifications** capability
3. For call directory extensions, add a **Call Directory Extension** target

### Key Types

| Type | Role |
|---|---|
| `CXProvider` | Reports calls to the system, receives call actions |
| `CXCallController` | Requests call actions (start, end, hold, mute) |
| `CXCallUpdate` | Describes call metadata (caller name, video, handle) |
| `CXProviderDelegate` | Handles system call actions and audio session events |
| `PKPushRegistry` | Registers for and receives VoIP push notifications |
| `PKVoIPPushMetadata` | iOS 26.4+ metadata that says whether a VoIP push must be reported |

## Provider Configuration

Create a single `CXProvider` at app launch and keep it alive for the app
lifetime. Configure it with `CXProviderConfiguration()` to describe your
calling capabilities. The system reads the provider display name from your app
bundle because `localizedName` and `init(localizedName:)` are deprecated and
unsupported.

For a working provider and delegate, load the [full call manager](references/callkit-patterns.md#full-call-manager) and its [action handlers](references/callkit-patterns.md#hold-and-mute-actions). Use the same `VoIPCallManager` for incoming pushes, outgoing requests and audio callbacks. Keep it on the main actor and pass `nil` to `setDelegate(_:queue:)` for main-queue delegate delivery.

## Incoming Call Flow

1. For a required VoIP push, report the call immediately with `CXProvider.reportNewIncomingCall(with:update:)`. Use a stable call UUID and the best available handle. Update caller details later if necessary. Finish the PushKit callback after the report completes, including an error result.
2. If the system rejects the call, remove its local state and stop signaling. The user may have blocked the caller or enabled Do Not Disturb.
3. In `provider(_:perform:)` for `CXAnswerCallAction`, configure the audio session and wait for server readiness. Call `fulfill()` only on success. On failure, fail the pending action and report `.failed`.
4. On end, timeout or provider reset, cancel pending connections and release local resources. Ignore a late result and disconnect a late connection. Never fulfill or fail an action that timed out.

## Outgoing Call Flow

Request `CXStartCallAction` through `CXCallController`. Track the UUID before submitting the transaction so the delegate can find it. Remove the pending entry if the controller rejects the request.

Fulfill the start action once session setup succeeds. Report `startedConnectingAt` when signaling starts and `connectedAt` only when the call connects. If signaling fails after fulfillment, report `.failed` without completing the action again. For these reports, `nil` tells CallKit to record the current time. Pass a recorded date for an earlier event.

## PushKit VoIP Registration

Register for VoIP pushes at every app launch and send token changes to your
server. For iOS 13 SDK+ apps, every report-required VoIP call push must be
reported before PushKit completion using CallKit, or LiveCommunicationKit for
apps built on that framework. On iOS 26.4+, `PKVoIPPushMetadata.mustReport` is
the gate. Report before completion when `true`. When `false`, no CallKit or
LiveCommunicationKit report is required. Missing a required report before
completion can terminate the app, and repeated failures may stop VoIP delivery.

Both delegate conformances assume main-queue delivery. Use `.main` for the
[push registry](https://sosumi.ai/documentation/pushkit/pkpushregistry/init(queue:)).
Passing `nil` to [the provider](https://sosumi.ai/documentation/callkit/cxprovider/setdelegate(_:queue:))
also selects the main queue. Revisit isolation if either queue changes.

| Path | Report decision | Completion timing |
|---|---|---|
| iOS 26.4+ `mustReport == true` | Report with CallKit or LiveCommunicationKit | After report callback |
| iOS 26.4+ `mustReport == false` | No CallKit/LiveCommunicationKit report required | After local handling |
| Older delegate | iOS 13 SDK+ treats VoIP call pushes as report-required | After report callback |

```swift
import PushKit

@MainActor
final class PushManager: NSObject, @MainActor PKPushRegistryDelegate {
    private let calls: VoIPCallManager
    private let registry: PKPushRegistry
    private let sendTokenToServer: (String) -> Void
    private let reportFailure: (any Error) -> Void

    init(
        calls: VoIPCallManager,
        sendTokenToServer: @escaping (String) -> Void,
        reportFailure: @escaping (any Error) -> Void
    ) {
        self.calls = calls
        self.sendTokenToServer = sendTokenToServer
        self.reportFailure = reportFailure
        registry = PKPushRegistry(queue: .main)
        super.init()
        registry.delegate = self
        registry.desiredPushTypes = [.voIP]
    }

    func pushRegistry(
        _ registry: PKPushRegistry,
        didUpdate pushCredentials: PKPushCredentials,
        for type: PKPushType
    ) {
        let token = pushCredentials.token
            .map { String(format: "%02x", $0) }
            .joined()
        sendTokenToServer(token)
    }

    @available(iOS 26.4, *)
    func pushRegistry(
        _ registry: PKPushRegistry,
        didReceiveIncomingVoIPPushWith payload: PKPushPayload,
        metadata: PKVoIPPushMetadata,
        withCompletionHandler completion: @escaping @Sendable () -> Void
    ) {
        guard metadata.mustReport else {
            completion()
            return
        }
        handleIncomingVoIPPush(payload, completion: completion)
    }

    // Keep the older callback for iOS 26.0-26.3 and older deployment targets.
    func pushRegistry(
        _ registry: PKPushRegistry,
        didReceiveIncomingPushWith payload: PKPushPayload,
        for type: PKPushType,
        completion: @escaping () -> Void
    ) {
        guard type == .voIP else {
            completion()
            return
        }

        handleIncomingVoIPPush(payload, completion: completion)
    }

    private func handleIncomingVoIPPush(
        _ payload: PKPushPayload,
        completion: @escaping () -> Void
    ) {
        let fields = payload.dictionaryPayload
        let callUUID = (fields["callUUID"] as? String).flatMap(UUID.init(uuidString:)) ?? UUID()
        let handle = fields["handle"] as? String ?? "Unknown"
        let callerName = fields["callerName"] as? String ?? handle

        Task.immediate {
            defer { completion() }
            do {
                try await calls.reportIncoming(
                    uuid: callUUID,
                    handle: handle,
                    callerName: callerName,
                    hasVideo: false
                )
            } catch {
                reportFailure(error)
            }
        }
    }
}
```

Retain the registry and manager. Have the server send a unique `callUUID` for each call. Send refreshed tokens to the server without blocking the main actor. When a required report lacks a usable UUID, report promptly and reconcile the generated ID with the server.

Set `apns-expiration` to `0` or a few seconds. Use the app-server connection for hangups and call-detail changes after the initial push. If the server cannot determine whether encrypted metadata represents a call, load [Encrypted VoIP Push Filtering](references/callkit-patterns.md#encrypted-voip-push-filtering). That notification service extension path requires `com.apple.developer.usernotifications.filtering`.

## Audio Session Coordination

Configure audio during setup. Start the engine in `provider(_:didActivate:)` and stop it on deactivation or reset. For iOS 26 call translation, handle `CXSetTranslatingCallAction` when advertising `supportsAudioTranslation`. Muting local microphone input must leave the upstream path available for translated audio.

```swift
extension VoIPCallManager {
    func configureAudioSession() throws {
        try AVAudioSession.sharedInstance().setCategory(
            .playAndRecord,
            mode: .voiceChat,
            options: [.allowBluetoothHFP, .allowBluetoothA2DP]
        )
    }
}
```

## Call Directory Extension and Manager

Use Call Directory for preloaded caller ID/blocking, not per-call API lookup.
The extension loads sorted bulk data in `beginRequest(with:)`; the main app uses
`CXCallDirectoryManager` to check enabled status, open Call Blocking &
Identification settings when disabled, and reload after data changes. Store
`CXCallDirectoryPhoneNumber` as country code plus digits in ascending order
(for example `18005551234`), not a formatted string.

```swift
import CallKit

final class CallDirectoryHandler: CXCallDirectoryProvider {
    override func beginRequest(
        with context: CXCallDirectoryExtensionContext
    ) {
        if context.isIncremental {
            addOrRemoveIncrementalEntries(to: context)
        } else {
            addAllEntries(to: context)
        }
        context.completeRequest()
    }

    private func addAllEntries(
        to context: CXCallDirectoryExtensionContext
    ) {
        // Country code + digits, sorted in ascending order
        let blockedNumbers: [CXCallDirectoryPhoneNumber] = [
            18005551234, 18005555678
        ]
        for number in blockedNumbers {
            context.addBlockingEntry(
                withNextSequentialPhoneNumber: number
            )
        }

        let identifiedNumbers: [(CXCallDirectoryPhoneNumber, String)] = [
            (18005551111, "Local Pizza"),
            (18005552222, "Dentist Office")
        ]
        for (number, label) in identifiedNumbers {
            context.addIdentificationEntry(
                withNextSequentialPhoneNumber: number,
                label: label
            )
        }
    }
}
```

### Main-App Manager: Status, Settings, Reload

```swift
let manager = CXCallDirectoryManager.sharedInstance
manager.getEnabledStatusForExtension(withIdentifier: extensionID) { status, _ in
    guard status == .enabled else {
        manager.openSettings { _ in } // Call Blocking & Identification
        return
    }
    manager.reloadExtension(withIdentifier: extensionID) { _ in }
}
```

Check `getEnabledStatusForExtension(...)` before assuming the extension is
active, use `openSettings(...)` for Call Blocking & Identification when
disabled, and call `reloadExtension(...)` after data changes. Route APNs
auth-key rotation and normal remote-notification setup to push-notifications.

## Common Mistakes

| Mistake | Fix |
|---|---|
| Required VoIP push is treated as data-only | Apply the version-specific report rule, report before completion, then invoke the PushKit completion handler. |
| Answer action is fulfilled before media/server readiness | Wait for readiness before fulfillment. On failure, fail the action and report `.failed`. |
| Media starts before `provider(_:didActivate:)` | Prepare earlier if needed, but start only after activation and stop on deactivation/reset. |
| An action path never calls `fulfill()` or `fail()` | Give success, cancellation, and network-error paths one terminal call, and leave timed-out actions untouched. |
| Outgoing call reports `connectedAt` before confirmation | Fulfill `CXStartCallAction` and report `startedConnectingAt` with `nil` on session setup, then report `connectedAt` with `nil` only after server confirmation succeeds. |
| Token refresh is ignored | Send every `didUpdate pushCredentials` token to the server. |
| Call Directory performs per-call networking | Preload sorted entries and reload the extension. |

## Review Checklist

- [ ] VoIP background mode enabled in capabilities
- [ ] Single `CXProvider` instance created at app launch and retained
- [ ] `CXProviderDelegate` set before reporting any calls
- [ ] iOS 26.4+ PushKit path reports when `mustReport` is true and may skip when false
- [ ] iOS 13 SDK+ PushKit VoIP call pushes report to CallKit before completion
- [ ] VoIP APNs requests use `apns-expiration` of `0` or only a few seconds
- [ ] Hangups and detail updates use the app-server connection after the initial push
- [ ] Each pending action is fulfilled or failed once. Timed-out actions receive neither call.
- [ ] `CXAnswerCallAction` fulfilled only after the call server/media connection is ready
- [ ] Audio engine started only after `provider(_:didActivate:)` callback
- [ ] Audio engine stopped in `provider(_:didDeactivate:)` callback
- [ ] Audio session category set to `.playAndRecord` with `.voiceChat` mode
- [ ] VoIP push token sent to server on every `didUpdate pushCredentials` callback
- [ ] `PKPushRegistry` created at every app launch (not lazily)
- [ ] Call Directory data is preloaded, not fetched per incoming call
- [ ] `CXCallDirectoryPhoneNumber` documented as country calling code + digits
- [ ] `CXCallDirectoryManager` names status check, reload, and settings-opening APIs
- [ ] `CXCallUpdate` populated with `localizedCallerName` and `remoteHandle`
- [ ] Outgoing calls pass `nil` for immediate `startedConnectingAt`, `connectedAt`, and `endedAt` dates and report `connectedAt` only after confirmation
- [ ] iOS 26 call translation keeps upstream audio active during mute
- [ ] Encrypted metadata filtering mentions the notification service extension entitlement

## References

- Load [CallKit patterns](references/callkit-patterns.md) for signaling, concurrent calls, encrypted pushes and Call Directory updates.
- [CallKit framework](https://sosumi.ai/documentation/callkit)
- [CXProvider](https://sosumi.ai/documentation/callkit/cxprovider)
- [CXCallController](https://sosumi.ai/documentation/callkit/cxcallcontroller)
- [CXCallAction](https://sosumi.ai/documentation/callkit/cxcallaction)
- [CXCallUpdate](https://sosumi.ai/documentation/callkit/cxcallupdate)
- [CXProviderConfiguration](https://sosumi.ai/documentation/callkit/cxproviderconfiguration)
- [CXProviderDelegate](https://sosumi.ai/documentation/callkit/cxproviderdelegate)
- [PKPushRegistry](https://sosumi.ai/documentation/pushkit/pkpushregistry)
- [PKPushRegistryDelegate](https://sosumi.ai/documentation/pushkit/pkpushregistrydelegate)
- [PKVoIPPushMetadata](https://sosumi.ai/documentation/pushkit/pkvoippushmetadata)
- [CXCallDirectoryProvider](https://sosumi.ai/documentation/callkit/cxcalldirectoryprovider)
- [CXCallDirectoryPhoneNumber](https://sosumi.ai/documentation/callkit/cxcalldirectoryphonenumber)
- [CXCallDirectoryManager](https://sosumi.ai/documentation/callkit/cxcalldirectorymanager)
- [CXSetTranslatingCallAction](https://sosumi.ai/documentation/callkit/cxsettranslatingcallaction)
- [reportNewIncomingVoIPPushPayload(_:completion:)](https://sosumi.ai/documentation/callkit/cxprovider/reportnewincomingvoippushpayload(_:completion:))
- [Making and receiving VoIP calls](https://sosumi.ai/documentation/callkit/making-and-receiving-voip-calls)
- [Responding to VoIP Notifications from PushKit](https://sosumi.ai/documentation/pushkit/responding-to-voip-notifications-from-pushkit)
