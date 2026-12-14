---
name: permissionkit
description: "Request parental permission for child communication and significant app updates with PermissionKit. Use when checking CommunicationLimits, presenting AskCenter or PermissionButton, handling delayed Messages responses, or supporting iOS 27 in-person approval with PermissionFlow."
---

# PermissionKit

Use PermissionKit for exceptions to a child’s communication limits and for
parental consent to significant app updates. Communication requests use
iMessage. Significant updates can also use in-person approval on iOS 27.
Use Contacts APIs for address-book access.

## Contents

- [Availability and Setup](#availability-and-setup)
- [Core Concepts](#core-concepts)
- [Checking Communication Limits](#checking-communication-limits)
- [Creating Permission Questions](#creating-permission-questions)
- [Requesting Permission with AskCenter](#requesting-permission-with-askcenter)
- [SwiftUI Integration with PermissionButton](#swiftui-integration-with-permissionbutton)
- [Handling Responses](#handling-responses)
- [Significant App Update Topic](#significant-app-update-topic)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Availability and Setup

Import `PermissionKit`. Do not invent PermissionKit entitlement keys; verify
current Apple documentation and Xcode capabilities before adding signing
requirements.

```swift
import PermissionKit
```

Use this centralized version matrix and verify it against the current SDK:

| Tier | APIs | iOS/iPadOS/Mac Catalyst/macOS/visionOS |
|---|---|---|
| Core | Topics, handles, questions, responses, choices, `CommunicationLimits` | 26.0+ |
| Errors | `AskError` | 26.1+ |
| Presentation | `AskCenter`, ask/response sequences, `PermissionButton`, significant-update topics | 26.2+ |
| Significant change | `PermissionFlow`, `PermissionResult` and in-person approval | 27.0+ |

## Core Concepts

PermissionKit manages a flow where:

1. A child encounters a communication limit in your app
2. Your app creates a `PermissionQuestion` describing the request
3. The system presents the question to the child for them to send to their parent
4. The parent reviews and approves or denies the request
5. Your app receives a `PermissionResponse` with the parent's decision

### Key Types

| Type | Role |
|---|---|
| `AskCenter` | Singleton that manages permission requests and responses |
| `PermissionQuestion` | Describes the permission being requested |
| `PermissionResponse` | The parent's decision (approval or denial) |
| `PermissionChoice` | The specific answer (approve/decline) |
| `PermissionButton` | SwiftUI button that triggers the permission flow |
| `CommunicationTopic` | Topic for communication-related permission requests |
| `CommunicationHandle` | A phone number, email, or custom identifier |
| `CommunicationLimits` | Checks which communication handles are known to the system |
| `SignificantAppUpdateTopic` | Topic for significant app update permission requests |

## Checking Communication Limits

Use `CommunicationLimits.current` to check whether the system already knows a
communication handle for your app. This is not an "are communication limits
enabled?" probe. If limits are not enabled, `AskCenter.shared.ask(_:in:)`
throws `AskError.communicationLimitsNotEnabled`; handle that path when asking.

`knownHandles(in:)` also requires the calling app to have a non-nil, nonempty
bundle identifier. Corrected code should guard `Bundle.main.bundleIdentifier`
before calling it.

```swift
import PermissionKit

func needsPermissionPrompt(for handle: CommunicationHandle) async -> Bool {
    let limits = CommunicationLimits.current
    let isKnown = await limits.isKnownHandle(handle)
    return !isKnown
}

// Check multiple handles at once.
func filterKnownHandles(_ handles: Set<CommunicationHandle>) async -> Set<CommunicationHandle> {
    guard Bundle.main.bundleIdentifier?.isEmpty == false else { return [] }

    let limits = CommunicationLimits.current
    return await limits.knownHandles(in: handles)
}
```

### Creating Communication Handles

```swift
let phoneHandle = CommunicationHandle(
    value: "+1234567890",
    kind: .phoneNumber
)

let emailHandle = CommunicationHandle(
    value: "friend@example.com",
    kind: .emailAddress
)

let customHandle = CommunicationHandle(
    value: "user123",
    kind: .custom
)
```

## Creating Permission Questions

Build a `PermissionQuestion` with the contact information and communication
action type.

```swift
// Question for a single contact
let handle = CommunicationHandle(value: "+1234567890", kind: .phoneNumber)
let question = PermissionQuestion<CommunicationTopic>(handle: handle)

// Question for multiple contacts
let handles = [
    CommunicationHandle(value: "+1234567890", kind: .phoneNumber),
    CommunicationHandle(value: "friend@example.com", kind: .emailAddress)
]
let multiQuestion = PermissionQuestion<CommunicationTopic>(handles: handles)
```

### Using CommunicationTopic with Person Information

Provide display names and avatars for a richer permission prompt.

```swift
let personInfo = CommunicationTopic.PersonInformation(
    handle: CommunicationHandle(value: "+1234567890", kind: .phoneNumber),
    nameComponents: {
        var name = PersonNameComponents()
        name.givenName = "Alex"
        name.familyName = "Smith"
        return name
    }(),
    avatarImage: nil
)

let topic = CommunicationTopic(
    personInformation: [personInfo],
    actions: [.message, .audioCall]
)

let question = PermissionQuestion<CommunicationTopic>(communicationTopic: topic)
```

### Communication Actions

| Action | Description |
|---|---|
| `.message` | Text messaging |
| `.audioCall` | Voice call |
| `.videoCall` | Video call |
| `.call` | Generic call |
| `.chat` | Chat communication |
| `.follow` | Follow a user |
| `.beFollowed` | Allow being followed |
| `.friend` | Friend request |
| `.connect` | Connection request |
| `.communicate` | Generic communication |

## Requesting Permission with AskCenter

For a communication request on iOS 26.2+, start observing `responses(for:)` before presentation. Create the question in the requesting task and keep its ID. Returning from `ask(_:in:)` does not establish that the child sent the message. A cancelled send can produce no response.

```swift
import PermissionKit
import UIKit

@available(iOS 26.2, *)
@MainActor
func requestPermission(
    for handle: CommunicationHandle,
    in viewController: UIViewController
) async throws -> UUID? {
    let question = PermissionQuestion<CommunicationTopic>(handle: handle)
    let id = question.id
    do {
        try await AskCenter.shared.ask(question, in: viewController)
        return id
    } catch AskError.communicationLimitsNotEnabled {
        return nil
    }
}
```

Here `nil` means communication limits are off. Apply the app’s usual rules. An ID indicates an unresolved request. Distinguish contact sync, invalid questions and unavailable presentation in the caller. Catch other errors directly because `AskError.systemError` is deprecated.

## SwiftUI Integration with PermissionButton

Pass in a question created once for the current request. Recreating it in `body` can change the ID during an update.

```swift
import SwiftUI
import PermissionKit

@available(iOS 26.2, *)
struct ContactPermissionView: View {
    let question: PermissionQuestion<CommunicationTopic>

    var body: some View {
        PermissionButton(question: question) {
            Label("Ask to Message", systemImage: "message")
        }
    }
}
```

For richer SwiftUI flows, custom topics, and long-lived managers, read
[references/permissionkit-patterns.md](references/permissionkit-patterns.md).

## Handling Responses

Listen for permission responses asynchronously. Track pending questions by
`question.id`, and give the UI a retry or expiration path because a child can
cancel the iMessage send flow without producing a response.
When combining known-handle checks with response handling, carry forward the
bundle-identifier guard from `knownHandles(in:)`.

An app-level task should consume the sequence for the active account. Apply only responses for the matching question, recipient and requested actions. Keep unrecognized decisions restricted. The [response observer](references/permissionkit-patterns.md#response-observer-manager) shows how to prevent a late response from resolving a newer request.

### PermissionChoice Properties

```swift
let choice: PermissionChoice = response.choice
print("Answer: \(choice.answer)")  // .approval or .denial
print("Choice ID: \(choice.id)")
print("Title: \(choice.title)")

// Convenience statics
let approved = PermissionChoice.approve
let declined = PermissionChoice.decline
```

## Significant App Update Topic

Decide with counsel which changes require parental consent. Describe the
user-visible change, for example `SignificantAppUpdateTopic(description: "Players can now send messages to teammates.")`.
On iOS 26.2+, pass the description into the request. Construct the question locally, capture its ID before presentation and correlate later responses by ID.

On iOS 27, [`PermissionFlow`](https://sosumi.ai/documentation/permissionkit/permissionflow)
chooses the presentation. Use `.acknowledgmentAlert` to offer both routes,
`.askToApprove` for Messages or `.approveInPerson` for the Screen Time
passcode flow. Inspect [`PermissionResult`](https://sosumi.ai/documentation/permissionkit/permissionresult)
before changing the UI. SwiftUI exposes the same decision through
[`PermissionButton(question:permissionFlow:onPermissionResult:label:)`](https://sosumi.ai/documentation/permissionkit/permissionbutton/init(question:permissionflow:onpermissionresult:label:)).

```swift
import PermissionKit
import UIKit

enum UpdateDecision {
    case awaitingResponse, approved, denied, notSent
}

@available(iOS 26.2, *)
@MainActor
func requestUpdate(
    describing change: String,
    in presenter: UIViewController
) async throws -> (questionID: UUID, decision: UpdateDecision) {
    let question = PermissionQuestion(
        significantAppUpdateTopic: SignificantAppUpdateTopic(description: change)
    )
    let questionID = question.id
    let center = AskCenter.shared
    if #available(iOS 27, *) {
        let result = try await center.askSignificantChangePermission(
            for: question, permissionFlow: .acknowledgmentAlert, in: presenter
        )
        switch result {
        case .approveInPerson(let approved):
            return (questionID, approved ? .approved : .denied)
        case .askToApprove(let didSend):
            return (questionID, didSend ? .awaitingResponse : .notSent)
        case .cancel:
            return (questionID, .notSent)
        @unknown default:
            return (questionID, .notSent)
        }
    } else {
        try await center.ask(question, in: presenter)
        return (questionID, .awaitingResponse)
    }
}
```

Observe `AskCenter.shared.responses(for: SignificantAppUpdateTopic.self)` from
the app’s long-lived coordinator before presenting. Match `response.question.id`,
apply the parent’s approval or denial, and expire unanswered requests. On iOS
26.2 through 26.x, `ask(_:in:)` can finish even if the child abandons the
compose sheet. A pending request never grants access.

## Common Mistakes

| Mistake | Fix |
|---|---|
| Known-handle lookup is treated as proof that limits are enabled | Handle `.communicationLimitsNotEnabled` from the ask operation as the normal unconfigured path. |
| `AskError` is collapsed into one message | Distinguish limits-disabled, contact-sync, invalid-question, unavailable, system, and unknown cases. |
| Question has no handle or person information | Validate at least one meaningful communication target before presentation. |
| Ask is fire-and-forget | Observe response and pending state, while allowing child cancellation/abandonment. |
| Deprecated `CommunicationLimitsButton` is used | Use `PermissionButton`. |

## Review Checklist

- [ ] Communication requests use iMessage. Significant updates distinguish a sent request, a completed in-person decision and cancellation.
- [ ] The centralized availability matrix is applied to every API in use
- [ ] `CommunicationHandle` created with correct `Kind` (phone, email, custom)
- [ ] Known-handle examples guard a non-nil, nonempty bundle identifier before
  `knownHandles(in:)`
- [ ] Person information includes name components for a clear permission prompt
- [ ] Communication actions match the app's actual communication capabilities
- [ ] Response handling updates UI on the main actor
- [ ] Error states provide clear guidance to the user

## References

- [Coordinate requests, response observation and recovery in UIKit, SwiftUI and AppKit](references/permissionkit-patterns.md)
- [PermissionKit framework](https://sosumi.ai/documentation/permissionkit)
- [AskCenter](https://sosumi.ai/documentation/permissionkit/askcenter)
- [Present a significant change in UIKit](https://sosumi.ai/documentation/permissionkit/askcenter/asksignificantchangepermission(for:permissionflow:in:)-nm9w)
- [PermissionQuestion](https://sosumi.ai/documentation/permissionkit/permissionquestion)
- [PermissionButton](https://sosumi.ai/documentation/permissionkit/permissionbutton)
- [PermissionResponse](https://sosumi.ai/documentation/permissionkit/permissionresponse)
- [CommunicationTopic](https://sosumi.ai/documentation/permissionkit/communicationtopic)
- [CommunicationHandle](https://sosumi.ai/documentation/permissionkit/communicationhandle)
- [CommunicationLimits](https://sosumi.ai/documentation/permissionkit/communicationlimits)
- [SignificantAppUpdateTopic](https://sosumi.ai/documentation/permissionkit/significantappupdatetopic)
- [AskError](https://sosumi.ai/documentation/permissionkit/askerror)
- [Creating a communication experience](https://sosumi.ai/documentation/permissionkit/creating-a-communication-experience)
