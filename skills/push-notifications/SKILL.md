---
name: push-notifications
description: "Implement and debug local and remote APNs notifications in Apple apps. Use when configuring UNUserNotificationCenter permissions, alerts, badges, sounds, categories, or actions, registering for APNs payloads or silent pushes, building Notification Service or Content Extensions, or troubleshooting delivery. Use nowplaying for iOS 27+ remote media pushes and callkit for VoIP."
---

# Push Notifications

Use `UserNotifications` for local delivery and APNs for remote notifications.
For specialized pushes, use `activitykit` for Live Activities, `callkit` for
VoIP, and `nowplaying` for iOS 27+ remote media sessions
(`apns-push-type: nowplaying`, topic `<bundle-id>.push-type.nowplaying`).
Use `app-clips` for ephemeral permission and `background-processing` for
scheduled work beyond a short background push.

## Contents

- [Permission Flow](#permission-flow)
- [APNs Registration](#apns-registration)
- [Local Notifications](#local-notifications)
- [Remote Notification Payload](#remote-notification-payload)
- [Notification Handling](#notification-handling)
- [Notification Actions and Categories](#notification-actions-and-categories)
- [Notification Grouping](#notification-grouping)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Permission Flow

Request notification authorization before scheduling or displaying user-visible alerts, sounds, or badges. The system prompt appears only once; subsequent calls return the stored decision. APNs token registration is separate: call `registerForRemoteNotifications()` when the app needs a device token, even if the user hasn't granted alert authorization.

```swift
import UserNotifications

@MainActor
func requestNotificationPermission() async -> Bool {
    let center = UNUserNotificationCenter.current()
    do {
        let granted = try await center.requestAuthorization(
            options: [.alert, .sound, .badge]
        )
        return granted
    } catch {
        print("Authorization request failed: \(error)")
        return false
    }
}
```

### Checking Current Status

Always check status before assuming permissions. The user can change settings at any time.

```swift
@MainActor
func checkNotificationStatus() async -> UNAuthorizationStatus {
    let settings = await UNUserNotificationCenter.current().notificationSettings()
    return settings.authorizationStatus
    // .notDetermined, .denied, .authorized, .provisional, .ephemeral
}
```

### Provisional Notifications

Provisional notifications deliver quietly to the notification center without interrupting the user. The user can then choose to keep or turn them off. Use for onboarding flows where you want to demonstrate value before asking for full permission.

```swift
// Delivers silently -- no permission prompt shown to the user
try await center.requestAuthorization(options: [.alert, .sound, .badge, .provisional])
```

### Critical Alerts

Critical alerts bypass Do Not Disturb and the mute switch. Requires a special entitlement from Apple (request via developer portal). Use only for health, safety, or security scenarios.

```swift
// Requires com.apple.developer.usernotifications.critical-alerts entitlement
try await center.requestAuthorization(
    options: [.alert, .sound, .badge, .criticalAlert]
)
```

### Handling Denied Permissions

When the user has denied notifications, guide them to Settings with `UIApplication.openSettingsURLString`. Do not repeatedly prompt or nag.

## APNs Registration

Enable Push Notifications and verify the signed app’s `aps-environment`.
For SwiftUI use `@UIApplicationDelegateAdaptor` to receive registration
callbacks. Set the notification center delegate and categories before launch
finishes. Register with APNs on each launch, independently of alert permission.

```swift
@MainActor
func registerForPush(using application: UIApplication) {
    application.registerForRemoteNotifications()
}
```

- On every `didRegisterForRemoteNotificationsWithDeviceToken`, forward the
  opaque token to the provider. For hex use
  `deviceToken.map { String(format: "%02x", $0) }.joined()`. Avoid logging it,
  assuming a fixed length, or skipping upload because of a cached token.
- On `didFailToRegisterForRemoteNotificationsWithError`, inspect signing,
  connectivity and the selected environment. Retry transient failures later.
- `simctl push` and `.apns` files exercise local payload handling. Eligible
  iOS simulators can separately register for the APNs sandbox. Check the
  [test setup and limitations](references/notification-patterns.md#simulator-limitations)
  before diagnosing a failed registration as a production issue.

See [the SwiftUI app delegate](references/notification-patterns.md#complete-appdelegate-adaptor-setup)
for callback wiring and [token refresh](references/notification-patterns.md#token-refresh-and-update-flow)
for provider updates and logout.

## Local Notifications

Schedule notifications directly from the device without a server. Useful for reminders, timers, and location-based alerts.

### Creating Content

```swift
let content = UNMutableNotificationContent()
content.title = "Workout Reminder"
content.subtitle = "Time to move"
content.body = "You have a scheduled workout in 15 minutes."
content.sound = .default
content.badge = NSNumber(value: 1)
content.userInfo = ["workoutId": "abc123"]
content.categoryIdentifier = "WORKOUT_CATEGORY"
content.threadIdentifier = "workouts"  // groups in notification center
```

### Trigger Types

```swift
// Fire after a time interval (minimum 60 seconds for repeating)
let timeTrigger = UNTimeIntervalNotificationTrigger(timeInterval: 300, repeats: false)

// Fire at a specific date/time
var dateComponents = DateComponents()
dateComponents.hour = 8
dateComponents.minute = 30
let calendarTrigger = UNCalendarNotificationTrigger(
    dateMatching: dateComponents, repeats: true  // daily at 8:30 AM
)

// Fire when entering a geographic region
let region = CLCircularRegion(
    center: CLLocationCoordinate2D(latitude: 37.33, longitude: -122.01),
    radius: 100,
    identifier: "gym"
)
region.notifyOnEntry = true
region.notifyOnExit = false
let locationTrigger = UNLocationNotificationTrigger(region: region, repeats: false)
// Requires "When In Use" location permission at minimum
```

### Scheduling and Managing

```swift
let request = UNNotificationRequest(
    identifier: "workout-reminder-abc123",
    content: content,
    trigger: timeTrigger
)

let center = UNUserNotificationCenter.current()
try await center.add(request)

// Remove specific pending notifications
center.removePendingNotificationRequests(withIdentifiers: ["workout-reminder-abc123"])

// Remove all pending
center.removeAllPendingNotificationRequests()

// Remove delivered notifications from notification center
center.removeDeliveredNotifications(withIdentifiers: ["workout-reminder-abc123"])
center.removeAllDeliveredNotifications()

// List all pending requests
let pending = await center.pendingNotificationRequests()
```

## Remote Notification Payload

### Standard APNs Payload

```json
{
    "aps": {
        "alert": {
            "title": "New Message",
            "subtitle": "From Alice",
            "body": "Hey, are you free for lunch?"
        },
        "badge": 3,
        "sound": "default",
        "thread-id": "chat-alice",
        "category": "MESSAGE_CATEGORY"
    },
    "chatId": "chat-alice",
    "messageId": "msg-789",
    "senderId": "user-alice"
}
```

### Silent / Background Push

Set `content-available: 1` with no alert, sound, or badge. Requires "Background Modes > Remote notifications" plus APNs headers `apns-push-type: background` and `apns-priority: 5`. The system treats these as low priority, throttled, and not guaranteed; do not send them every few minutes or rely on them for immediate freshness. In `didReceiveRemoteNotification`, do bounded work and return a `UIBackgroundFetchResult` promptly, within the background execution window.

```json
{
    "aps": {
        "content-available": 1
    },
    "updateType": "new-data"
}
```

Handle in AppDelegate:
```swift
func application(
    _ application: UIApplication,
    didReceiveRemoteNotification userInfo: [AnyHashable: Any]
) async -> UIBackgroundFetchResult {
    guard let updateType = userInfo["updateType"] as? String else {
        return .noData
    }
    do {
        try await DataSyncService.shared.sync(trigger: updateType)
        return .newData
    } catch {
        return .failed
    }
}
```

### Mutable Content

Set `mutable-content: 1` and provide an `alert` dictionary. A silent push
doesn’t invoke a Notification Service Extension. Finish exactly once on
success, download failure or `serviceExtensionTimeWillExpire()`, using the
best available content. Stage supported attachments on disk for system
validation. Share files via App Groups and secrets via Keychain Sharing.

For communication notifications, enable the capability, add `NSUserActivityTypes`,
donate the `INInteraction` and use `content.updating(from:)`. Follow the
[extension recipes](references/rich-notifications.md) for attachments and timeouts.

```json
{
    "aps": {
        "alert": { "title": "Photo", "body": "Alice sent a photo" },
        "mutable-content": 1
    },
    "imageUrl": "https://example.com/photo.jpg"
}
```

### Localized Notifications

Use localization keys so the notification displays in the user's language:

```json
{
    "aps": {
        "alert": {
            "title-loc-key": "NEW_MESSAGE_TITLE",
            "loc-key": "NEW_MESSAGE_BODY",
            "loc-args": ["Alice"]
        }
    }
}
```

## Notification Handling

### UNUserNotificationCenterDelegate

Install `NotificationDelegate.shared` before launch finishes and retain
it. Read the category, action and typed fields inside each `nonisolated`
callback. Send only the extracted values to the main actor. See the
[full delegate](references/notification-patterns.md#full-unusernotificationcenterdelegate)
for active-chat handling, workout actions and the app's service hooks.

```swift
import UserNotifications

@MainActor
final class NotificationDelegate: NSObject, UNUserNotificationCenterDelegate {
    static let shared = NotificationDelegate()

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        willPresent notification: UNNotification
    ) async -> UNNotificationPresentationOptions {
        [.banner, .sound, .badge, .list]
    }

    nonisolated func userNotificationCenter(
        _ center: UNUserNotificationCenter,
        didReceive response: UNNotificationResponse
    ) async {
        let content = response.notification.request.content
        let category = content.categoryIdentifier
        let chatId = content.userInfo["chatId"] as? String
        let messageId = content.userInfo["messageId"] as? String
        let workoutId = content.userInfo["workoutId"] as? String
        let replyText = (response as? UNTextInputNotificationResponse)?.userText

        switch response.actionIdentifier {
        case UNNotificationDefaultActionIdentifier:
            if category == "MESSAGE_CATEGORY", let chatId, !chatId.isEmpty {
                await DeepLinkRouter.shared.navigate(to: .chat(id: chatId))
            } else if category == "WORKOUT_CATEGORY", let workoutId, !workoutId.isEmpty {
                await DeepLinkRouter.shared.navigate(to: .workout(id: workoutId))
            }
        case UNNotificationDismissActionIdentifier:
            await NotificationAnalytics.shared.recordDismissal(category: category, messageId: messageId)
        default:
            guard category == "MESSAGE_CATEGORY" else { return }
            await handleCustomAction(response.actionIdentifier, chatId: chatId,
                                     messageId: messageId, replyText: replyText)
        }
    }
}
```

### Deep Linking from Notifications

Install `NotificationRootView().environment(DeepLinkRouter.shared)` at
the scene root. Consume the initial value so a cold-launch tap is handled.
Validate access to the destination in the signed-in session before showing
its contents. See [multi-tab routing](references/notification-patterns.md#deep-link-router).

```swift
import Observation
import SwiftUI

enum AppDestination: Hashable, Sendable {
    case chat(id: String)
    case workout(id: String)
}

@Observable @MainActor
final class DeepLinkRouter {
    static let shared = DeepLinkRouter()
    var pendingDestination: AppDestination?

    func navigate(to destination: AppDestination) {
        pendingDestination = destination
    }
}

struct NotificationRootView: View {
    @Environment(DeepLinkRouter.self) private var router
    @State private var path = NavigationPath()

    var body: some View {
        NavigationStack(path: $path) {
            HomeView().navigationDestination(for: AppDestination.self) { route in
                switch route {
                case .chat(let id): ChatDetailView(chatId: id)
                case .workout(let id): WorkoutDetailView(workoutId: id)
                }
            }
        }
        .onChange(of: router.pendingDestination, initial: true) { _, destination in
            guard let destination else { return }
            path.append(destination)
            router.pendingDestination = nil
        }
    }
}
```

## Notification Actions and Categories

Register all categories together at launch. A later call to
`setNotificationCategories` replaces the existing set.

### Defining Categories and Actions

Use the [complete registration](references/notification-patterns.md#category-registration)
for message and workout actions. Match category and action identifiers
exactly. Include `.customDismissAction` for categories where the app
needs a dismissal callback.

### Handling Action Responses

Pass only extracted `Sendable` fields from the `nonisolated` delegate callback into your app-owned `MessageService` action handler.

```swift
@MainActor
func handleCustomAction(
    _ identifier: String,
    chatId: String?,
    messageId: String?,
    replyText: String?
) async {
    switch identifier {
    case "REPLY_ACTION":
        guard let chatId, !chatId.isEmpty,
              let text = replyText?.trimmingCharacters(in: .whitespacesAndNewlines),
              !text.isEmpty else { return }
        await MessageService.shared.sendReply(text: text, chatId: chatId)
    case "LIKE_ACTION":
        guard let messageId, !messageId.isEmpty else { return }
        await MessageService.shared.likeMessage(id: messageId)
    case "MARK_READ_ACTION":
        guard let chatId, !chatId.isEmpty else { return }
        await MessageService.shared.markAsRead(chatId: chatId)
    default:
        break
    }
}
```

Action options:
- `.authenticationRequired` -- device must be unlocked to perform the action
- `.destructive` -- displayed in red; use for delete/remove actions
- `.foreground` -- launches the app to the foreground when tapped

## Notification Grouping

Use `threadIdentifier` or the APNs `thread-id` key to group related messages.
The system ignores `summaryArgument` and `summaryArgumentCount` from iOS 15.
For hidden previews, supply a localized placeholder. The `%u` placeholder
represents the number of messages in the thread.

```swift
func makeGroupedMessageContent() -> UNMutableNotificationContent {
    let content = UNMutableNotificationContent()
    content.title = "Alice"
    content.body = "Are you still on for lunch?"
    content.threadIdentifier = "chat-alice"
    content.categoryIdentifier = "MESSAGE_CATEGORY"
    content.userInfo = ["chatId": "chat-alice", "messageId": "msg-789"]
    return content
}
```

## Common Mistakes

| Symptom | What to check |
|---|---|
| Silent refresh stops after permission denial | Register for APNs independently of visible alerts. Verify the Remote notifications background mode. |
| Foreground alerts disappear | Set the delegate before launch finishes. Return the intended presentation options from `willPresent`. |
| Token rejected by APNs | Match the token, topic, environment and provisioning profile. Hex-encode all bytes. |
| Attachments missing | Inspect the alert payload, extension timeout and local file type. Test via APNs. |
| Refresh arrives late | Background pushes are throttled and delivery is discretionary. Fetch on foreground entry as well. |

## Review Checklist

- [ ] Authorization requested before visible alerts/sounds/badges; denied case handled (Settings link)
- [ ] APNs registration not incorrectly blocked by alert authorization status
- [ ] Device token converted to hex, uploaded on every callback, and not treated as a locally cached or fixed-length constant
- [ ] `UNUserNotificationCenterDelegate` set in `App.init` or `application(_:didFinishLaunching:)`
- [ ] Foreground (`willPresent`) and tap (`didReceive`) handling implemented
- [ ] Categories/actions registered at launch if interactive notifications needed
- [ ] Silent push uses `content-available: 1`, no alert/sound/badge, `apns-push-type: background`, `apns-priority: 5`, Background Modes > Remote notifications, throttling caveats, and correct `UIBackgroundFetchResult`

## References
- [references/notification-patterns.md](references/notification-patterns.md) — AppDelegate setup, APNs callbacks, deep-link router, silent push, debugging
- [references/rich-notifications.md](references/rich-notifications.md) — Service Extension, Content Extension, attachments, communication notifications
- Apple docs: [APNs registration](https://sosumi.ai/documentation/usernotifications/registering-your-app-with-apns), [permission](https://sosumi.ai/documentation/usernotifications/asking-permission-to-use-notifications), [payloads](https://sosumi.ai/documentation/usernotifications/generating-a-remote-notification), [background pushes](https://sosumi.ai/documentation/usernotifications/pushing-background-updates-to-your-app)
