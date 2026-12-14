# PermissionKit Extended Patterns

Use these examples to coordinate pending requests and delayed iMessage decisions on iOS 26.2+. Keep one response observer per topic for the signed-in account.

## Contents

- [Full UIKit Integration](#full-uikit-integration)
- [Response Observer Manager](#response-observer-manager)
- [Multi-Contact Permission Flow](#multi-contact-permission-flow)
- [Communication Limits Checking Pattern](#communication-limits-checking-pattern)
- [SwiftUI Full-Screen Permission Flow](#swiftui-full-screen-permission-flow)
- [macOS Integration](#macos-integration)
- [Error Recovery Patterns](#error-recovery-patterns)

## Full UIKit Integration

Start the observer below from the app’s long-lived task before asking. Inject that same manager into the controller. Keep requests tied to their question IDs. For a contact with a known display name or avatar, include those values in `PersonInformation`.

```swift
import UIKit
import PermissionKit

@available(iOS 26.2, *)
final class ContactViewController: UIViewController {
    func requestPermissionToMessage(
        _ handle: CommunicationHandle,
        manager: PermissionManager
    ) async throws -> UUID? {
        let topic = CommunicationTopic(
            personInformation: [.init(handle: handle)],
            actions: [.message]
        )
        let question = PermissionQuestion(communicationTopic: topic)
        let id = question.id
        manager.begin(id)
        do {
            try await AskCenter.shared.ask(question, in: self)
            return id
        } catch AskError.communicationLimitsNotEnabled {
            manager.discard(id)
            return nil
        } catch {
            manager.discard(id)
            throw error
        }
    }
}
```

Here `nil` means the app should use its ordinary messaging rules. An ID allows the UI to track the request even when no response arrives.

## Response Observer Manager

Use one instance per account. Restore any outstanding IDs and their recipients and actions before observation starts. The state below is a UI projection for the current session. Authorize only the scope of the matching request. Discard a pending ID when it expires or the person starts a replacement request.

```swift
import Observation
import PermissionKit

@available(iOS 26.2, *)
@Observable
@MainActor
final class PermissionManager {
    enum State {
        case pending, approved, denied
    }

    private(set) var requests: [UUID: State] = [:]

    func begin(_ id: UUID) {
        requests[id] = .pending
    }

    func discard(_ id: UUID) {
        requests.removeValue(forKey: id)
    }

    func observe() async {
        let responses = AskCenter.shared.responses(for: CommunicationTopic.self)
        for await response in responses {
            guard !Task.isCancelled else { return }
            let id = response.question.id
            guard requests[id] == .pending else { continue }
            switch response.choice.answer {
            case .approval:
                requests[id] = .approved
            case .denial:
                requests[id] = .denied
            @unknown default:
                discard(id)
            }
        }
    }
}
```

Start `await manager.observe()` in a task scoped to the active account. Cancel it at sign-out and discard that account’s in-memory state. For questions with multiple approval durations, also honor `response.choice.id` and the associated expiration policy.

## Multi-Contact Permission Flow

Validate a nonempty list of distinct handles. Derive the allowed contacts and actions from the related question, and handle ask errors as in the UIKit example.

```swift
@available(iOS 26.2, *)
@MainActor
func requestGroupPermission(
    handles: Set<CommunicationHandle>,
    manager: PermissionManager,
    in viewController: UIViewController
) async throws -> UUID {
    guard !handles.isEmpty else { throw AskError.invalidQuestion }
    var people: [CommunicationTopic.PersonInformation] = []
    for handle in handles {
        people.append(.init(handle: handle))
    }
    let topic = CommunicationTopic(
        personInformation: people,
        actions: [.message, .audioCall, .videoCall]
    )
    let question = PermissionQuestion(communicationTopic: topic)
    let id = question.id
    manager.begin(id)
    do {
        try await AskCenter.shared.ask(question, in: viewController)
        return id
    } catch {
        manager.discard(id)
        throw error
    }
}
```

## Communication Limits Checking Pattern

Check which handles are already known to the system before building the
permission UI. This does not prove communication limits are enabled; still
handle `AskError.communicationLimitsNotEnabled` when asking. `knownHandles(in:)`
requires a non-nil, nonempty app bundle identifier.

```swift
@Observable
@MainActor
final class ContactListViewModel {
    var contacts: [ContactItem] = []

    struct ContactItem: Identifiable {
        let id: String
        let name: String
        let handle: CommunicationHandle
        var isKnownBySystem: Bool = false
        var needsPermissionPrompt: Bool = false
    }

    func refreshContactStatus() async {
        guard Bundle.main.bundleIdentifier?.isEmpty == false else { return }

        let limits = CommunicationLimits.current
        let allHandles = Set(contacts.map(\.handle))
        let knownHandles = await limits.knownHandles(in: allHandles)

        for i in contacts.indices {
            contacts[i].isKnownBySystem = knownHandles.contains(
                contacts[i].handle
            )
            contacts[i].needsPermissionPrompt = !contacts[i].isKnownBySystem
        }
    }
}
```

## SwiftUI Full-Screen Permission Flow

Use the same `PermissionManager` to show progress after a UIKit request. A communication `PermissionButton` can present the system flow directly. Keep its question stable, register the matching ID for observation, and avoid treating a tap as proof of delivery. Retry with a new ID if the child cancels.

```swift
import SwiftUI
import PermissionKit

@available(iOS 26.2, *)
struct PermissionStatusView: View {
    let questionID: UUID
    let retry: () -> Void
    @Environment(PermissionManager.self) private var manager

    var body: some View {
        switch manager.requests[questionID] {
        case .approved:
            Label("Request approved", systemImage: "checkmark.circle")
        case .denied:
            Label("Request declined", systemImage: "xmark.circle")
        case .pending:
            Text("No response yet")
            Button("Ask Again") {
                manager.discard(questionID)
                retry()
            }
        case nil:
            Button("Ask for Permission", action: retry)
        }
    }
}
```

## macOS Integration

On macOS 26.2+, pass an `NSWindow` instead of `UIViewController`.

```swift
#if os(macOS)
import AppKit
import PermissionKit

@available(macOS 26.2, *)
@MainActor
func requestPermission(
    for handle: CommunicationHandle,
    in window: NSWindow
) async throws -> UUID {
    let question = PermissionQuestion<CommunicationTopic>(handle: handle)
    let id = question.id
    try await AskCenter.shared.ask(question, in: window)
    return id
}
#endif
```

## Error Recovery Patterns

| Result | Response |
| --- | --- |
| `AskError.communicationLimitsNotEnabled` | Clear pending UI and apply the app’s ordinary communication rules. |
| `AskError.contactSyncNotSetup` | Explain that contact sync is required and allow retry after setup. |
| `AskError.invalidQuestion` | Check the handles, topic and requested actions before retrying. |
| `AskError.notAvailable` | Keep the action restricted and explain that permission requests are unavailable. |
| `AskError.unknown` or an unrecognized case | Clear the pending state and offer recovery without granting permission. |
| Other thrown error | Handle the underlying error directly. The `systemError` wrapper is deprecated. |
