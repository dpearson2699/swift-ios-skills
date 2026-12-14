# AccessorySetupKit Patterns

Extended patterns and recipes for AccessorySetupKit. Covers custom filtering,
multiple accessory types, removal handling, accessory images, batch setup,
error handling, authorization management, and picker display settings.

## Contents

- [Custom Filtering](#custom-filtering)
- [Multiple Accessory Types](#multiple-accessory-types)
- [Removal and Lifecycle Management](#removal-and-lifecycle-management)
- [Accessory Images](#accessory-images)
- [Picker Display Settings](#picker-display-settings)
- [Authorization Management](#authorization-management)
- [Error Handling](#error-handling)
- [Full Manager Pattern](#full-manager-pattern)
- [SwiftUI Integration](#swiftui-integration)

## Custom Filtering

The picker normally shows accessories that match your descriptors. Keep this
path on iOS 26.0. Starting in iOS 26.1 the app can screen discovered
accessories before showing them.

### Enabling Filtered Discovery

Use the session from the [full manager](#full-manager-pattern).
[Configure its settings](#combining-settings) before showing the picker.
Enable `filterDiscoveryResults` only when the session handles discovery
events. Otherwise the picker can time out with no results.

### Processing Discovered Accessories

Forward `.accessoryDiscovered` from the existing main-queue event handler
to this filter. Supply a parser for the vendor's documented payload. Check
the company identifier, known model and pairing state before returning a
candidate. Map the model to a local name and image asset.

```swift
import AccessorySetupKit
import CoreBluetooth
import UIKit

struct PairingCandidate: Sendable {
    let displayName: String
    let modelAssetName: String
}

@MainActor
struct DiscoveryFilter {
    let fallbackImage: UIImage
    let parsePairingCandidate: (Data) -> PairingCandidate?

    func process(
        _ event: ASAccessoryEvent,
        in session: ASAccessorySession,
        onFailure: @escaping @MainActor (any Error) -> Void
    ) {
        guard #available(iOS 26.1, *),
              event.eventType == .accessoryDiscovered,
              let discovered = event.accessory as? ASDiscoveredAccessory,
              let rssi = discovered.bluetoothRSSI, (-60...0).contains(rssi),
              let data = discovered.bluetoothAdvertisementData?[
                  CBAdvertisementDataManufacturerDataKey
              ] as? Data,
              let candidate = parsePairingCandidate(data) else { return }

        let item = ASDiscoveredDisplayItem(
            name: candidate.displayName,
            productImage: UIImage(named: candidate.modelAssetName) ?? fallbackImage,
            accessory: discovered
        )
        session.updatePicker(showing: [item]) { @Sendable error in
            guard let error else { return }
            Task { @MainActor in onFailure(error) }
        }
    }
}
```

### Validating and Displaying Accessories

The RSSI range is an example proximity heuristic. Neither signal strength
nor the shape of an advertisement authenticates the device. When identity
matters, verify a vendor signature or use a cryptographic challenge on the
connected transport before trusting the accessory. Keep that check on the
descriptor-only path too.

### Finishing Discovery Early

Prefer a finite timeout. Reserve `.unbounded` on iOS 26.1+ for work such as
fetching artwork. Give that work a deadline. If no item qualifies, call
[finishPickerDiscovery](https://sosumi.ai/documentation/accessorysetupkit/asaccessorysession/finishpickerdiscovery(completionhandler:))
to show the timeout and handle the completion error. The call has no effect
once the app has updated the picker with results. Cancel pending work on
dismissal or invalidation.

### Retry After Timeout

The system limits how many accessories it exposes. After a timeout, suggest
checking power and proximity. Wait for `.pickerDidDismiss` before offering
another attempt. A user cancellation needs no retry prompt.

## Multiple Accessory Types

Apps supporting multiple accessory models create separate display items with
distinct descriptors for each model. The picker shows all matching devices in
a scrollable carousel.

### Distinct Models with Different Service UUIDs

```swift
@MainActor
func modelItems(
    sensorService: CBUUID,
    sensorImage: UIImage,
    hubService: CBUUID,
    hubImage: UIImage
) -> [ASPickerDisplayItem] {
    let sensor = ASDiscoveryDescriptor()
    sensor.bluetoothServiceUUID = sensorService
    sensor.bluetoothNameSubstring = "TempSensor"

    let hub = ASDiscoveryDescriptor()
    hub.bluetoothServiceUUID = hubService
    hub.bluetoothNameSubstring = "SmartHub"

    return [
        ASPickerDisplayItem(name: "Temperature Sensor", productImage: sensorImage, descriptor: sensor),
        ASPickerDisplayItem(name: "Smart Hub", productImage: hubImage, descriptor: hub)
    ]
}
```

Pass the returned items to the activated manager. Declare both service UUIDs
and both name substrings in the app's AccessorySetupKit settings.

### Mixed Bluetooth and Wi-Fi Accessories

A descriptor can specify Bluetooth and Wi-Fi properties. Include both
transports in the app’s declarations and finish any partial authorization
before using the second interface.

```swift
let descriptor = ASDiscoveryDescriptor()
descriptor.bluetoothServiceUUID = CBUUID(string: "12345678-1234-1234-1234-123456789ABC")
descriptor.ssid = "MyAccessory-WiFi"
descriptor.supportedOptions = [.bluetoothPairingLE]
```

### Using Company Identifiers

When multiple accessories share a company identifier but differ by
manufacturer data:

```swift
let modelA = ASDiscoveryDescriptor()
modelA.bluetoothCompanyIdentifier = ASBluetoothCompanyIdentifier(0x1234)
modelA.bluetoothManufacturerDataBlob = Data([0x01, 0x00])
modelA.bluetoothManufacturerDataMask = Data([0xFF, 0x00])

let modelB = ASDiscoveryDescriptor()
modelB.bluetoothCompanyIdentifier = ASBluetoothCompanyIdentifier(0x1234)
modelB.bluetoothManufacturerDataBlob = Data([0x02, 0x00])
modelB.bluetoothManufacturerDataMask = Data([0xFF, 0x00])
```

Manufacturer data filters require a company identifier. The blob and mask must
be the same length. The system performs a bitwise AND with the mask on the
scanned data and compares to the blob.

### Service Data Matching

Match accessories by service data instead of manufacturer data. Service data
filters require a service UUID, and the blob and mask must have the same length:

```swift
let descriptor = ASDiscoveryDescriptor()
descriptor.bluetoothServiceUUID = CBUUID(string: "12345678-1234-1234-1234-123456789ABC")
descriptor.bluetoothServiceDataBlob = Data([0xAB, 0xCD])
descriptor.bluetoothServiceDataMask = Data([0xFF, 0xFF])
```

## Removal and Lifecycle Management

### Removing an Accessory Programmatically

```swift
func removeAccessory(_ accessory: ASAccessory) {
    session.removeAccessory(accessory) { error in
        if let error {
            print("Removal failed: \(error)")
        }
    }
}
```

After removal, the session fires `.accessoryRemoved`. Clean up any
CoreBluetooth or NetworkExtension state associated with the accessory.

### Handling External Removal

Users can remove accessories from Settings > Privacy & Security > Accessories.
Handle this in the event handler:

```swift
case .accessoryRemoved:
    guard let accessory = event.accessory else { return }
    disconnectAndCleanUp(accessory)
```

### Renaming Accessories

Rename an accessory programmatically:

```swift
func renameAccessory(_ accessory: ASAccessory) {
    session.renameAccessory(accessory, options: []) { error in
        if let error {
            print("Rename failed: \(error)")
        }
    }
}
```

For Wi-Fi accessories, pass `.ssid` in rename options to also update the SSID:

```swift
session.renameAccessory(accessory, options: .ssid) { error in
    // SSID updated along with display name
}
```

After renaming, the session fires `.accessoryChanged`.

### Session Invalidation

An invalidated session cannot be reused. Create a new session when needed:

```swift
case .invalidated:
    // Clean up references
    currentSession = nil
    // Create a new session if the app needs to continue
    if shouldRestart {
        currentSession = ASAccessorySession()
        currentSession?.activate(on: .main, eventHandler: handleEvent)
    }
```

## Accessory Images

The picker displays product images in a 180x120 point container. The system
scales the image to fit.

### Image Requirements

- Use PNG with transparent background
- Provide sufficient resolution for 3x displays (540x360 pixels minimum)
- Test in both light mode and dark mode
- Use transparent borders around the product to control apparent size

### Dynamic Image Loading

After checking the company identifier, decode the model according to the
vendor's packet format. This example assumes the first byte after the
two-byte company identifier selects the model. Pass an existing image to
cover missing assets and unknown models.

```swift
import UIKit

@MainActor
func loadImageForModel(_ manufacturerData: Data, fallback: UIImage) -> UIImage {
    guard let model = manufacturerData.dropFirst(2).first else { return fallback }
    switch model {
    case 0x01: return UIImage(named: "model-a") ?? fallback
    case 0x02: return UIImage(named: "model-b") ?? fallback
    default: return fallback
    }
}
```

## Picker Display Settings

### Discovery Timeout

Set the discovery timeout on `ASPickerDisplaySettings` starting in iOS 26.0.

| Timeout | Use Case |
|---|---|
| `.short` | Accessory expected to be immediately nearby |
| `.medium` | Standard discovery |
| `.long` | Accessory may take time to become discoverable |
| `.unbounded` | iOS 26.1+ only, requires an app-managed timeout |

### Combining Settings

Call this before presenting the picker. Use the same session for
`showPicker(for:completionHandler:)` and updates from `DiscoveryFilter`.
On iOS 26.0 the descriptor picker keeps the finite timeout.

```swift
@available(iOS 26.0, *)
@MainActor
func applyPickerSettings(to session: ASAccessorySession, filter: DiscoveryFilter?) {
    let settings = ASPickerDisplaySettings.default
    settings.discoveryTimeout = .medium
    if #available(iOS 26.1, *), filter != nil {
        settings.options.insert(.filterDiscoveryResults)
    }
    session.pickerDisplaySettings = settings
}
```

## Authorization Management

### Authorization States

Each accessory tracks its authorization state:

| State | Meaning |
|---|---|
| `.unauthorized` | Not authorized for use |
| `.awaitingAuthorization` | Authorization in progress |
| `.authorized` | Fully authorized, ready to use |

### Finishing Authorization

For accessories using `.finishInApp` setup option, complete authorization
after the picker closes:

```swift
func finishSetup(for accessory: ASAccessory) {
    let settings = ASAccessorySettings.default
    session.finishAuthorization(for: accessory, settings: settings) { error in
        if let error {
            print("Authorization failed: \(error)")
        }
    }
}
```

### Failing Authorization

If app-side validation fails after the picker closes, reject the accessory:

```swift
func rejectAccessory(_ accessory: ASAccessory) {
    session.failAuthorization(for: accessory) { error in
        if let error {
            print("Fail authorization error: \(error)")
        }
    }
}
```

### Updating Authorization

On iOS 26+, [updateAuthorization](https://sosumi.ai/documentation/accessorysetupkit/asaccessorysession/updateauthorization(for:descriptor:completionhandler:))
presents a Wi-Fi Aware upgrade for a previously authorized SSID-based
accessory. Supply the service and role for that accessory. On older
systems, retain the existing SSID connection.

```swift
@available(iOS 26.0, *)
@MainActor
func requestWiFiAwareUpgrade(
    in session: ASAccessorySession,
    accessory: ASAccessory,
    service: String,
    role: ASDiscoveryDescriptor.WiFiAwareServiceRole,
    onFailure: @escaping @MainActor (any Error) -> Void
) {
    let descriptor = ASDiscoveryDescriptor()
    descriptor.wifiAwareServiceName = service
    descriptor.wifiAwareServiceRole = role
    session.updateAuthorization(for: accessory, descriptor: descriptor) { @Sendable error in
        guard let error else { return }
        Task { @MainActor in onFailure(error) }
    }
}
```

### Transport Bridging

For accessories that support transport bridging between Bluetooth and Wi-Fi,
configure the bridging identifier in accessory settings:

```swift
let settings = ASAccessorySettings.default
settings.bluetoothTransportBridgingIdentifier = bridgingData

session.finishAuthorization(for: accessory, settings: settings) { error in
    if let error {
        print("Bridging setup failed: \(error)")
    }
}
```

## Error Handling

### ASError Codes

| Error | Meaning | Recovery |
|---|---|---|
| `.activationFailed` | Session activation failed | Retry activation |
| `.invalidated` | Session was invalidated | Create a new session |
| `.invalidRequest` | Invalid picker/descriptor configuration | Check descriptor and plist values |
| `.extensionNotFound` | Required system extension missing | Verify OS version and entitlements |
| `.pickerRestricted` | Picker unavailable while the app is in the background | Present the picker only when the app is active in the foreground |
| `.pickerAlreadyActive` | Another picker is already showing | Wait for current picker to dismiss |
| `.userCancelled` | User dismissed the picker | No action needed |
| `.userRestricted` | User restricted from adding accessories | Inform the user |
| `.connectionFailed` | Failed to connect to selected accessory | Prompt retry |
| `.discoveryTimeout` | Discovery timed out without results | Suggest user check accessory power |

### Robust Error Handling

`ASAccessorySession` picker completion handlers are `@Sendable` and can run off the
main actor. Capture `self` weakly and hop to `@MainActor` before updating UI
state or deferring foreground presentation on `.pickerRestricted`.

```swift
@MainActor
final class PickerPresenter {
    private let session: ASAccessorySession
    private(set) var retryMessage: String?
    private(set) var alertMessage: String?
    private(set) var shouldRetryWhenActive = false

    init(session: ASAccessorySession) { self.session = session }

    func presentPicker(items: [ASPickerDisplayItem]) {
        retryMessage = nil
        alertMessage = nil
        shouldRetryWhenActive = false
        session.showPicker(for: items) { @Sendable [weak self] error in
            guard let error else { return }
            Task { @MainActor [weak self] in self?.handlePickerError(error) }
        }
    }

    private func handlePickerError(_ error: any Error) {
        guard let asError = error as? ASError else {
            alertMessage = error.localizedDescription
            return
        }
        switch asError.code {
        case .userCancelled, .pickerAlreadyActive:
            break
        case .pickerRestricted:
            shouldRetryWhenActive = true
        case .discoveryTimeout:
            retryMessage = "Accessory not found. Verify it is powered on and nearby."
        case .connectionFailed:
            retryMessage = "Connection failed. Move closer and try again."
        case .invalidRequest:
            alertMessage = "Check the accessory descriptor and app configuration."
        default:
            alertMessage = asError.localizedDescription
        }
    }
}
```

### Handling Picker Events for Error States

Check `event.error` on `.pickerSetupFailed`. Keep the picker marked
as presented until dismissal and drop any pending setup callback.

## Full Manager Pattern

Retain this manager for the feature's lifetime. It activates on the main
queue and tracks one picker at a time. After invalidation, offer an
explicit retry with a new session. An authorized accessory still needs a
separate connection through the transport API. Include the
[filter type](#processing-discovered-accessories) and
[settings helper](#combining-settings) above. Pass a filter only for a
picker that needs manual discovery.

```swift
import AccessorySetupKit
import CoreBluetooth
import UIKit

@Observable
@MainActor
final class AccessoryManager {
    private(set) var pairedAccessories: [ASAccessory] = []
    private(set) var isActivated = false
    private(set) var isPickerPresented = false

    private let filter: DiscoveryFilter?
    private var session = ASAccessorySession()
    private var isActivating = false
    private var pickerRequestID = 0
    private var pendingAccessory: ASAccessory?
    private(set) var errorMessage: String?
    private var onAccessoryReady: ((ASAccessory) -> Void)?

    init(filter: DiscoveryFilter? = nil) {
        self.filter = filter
    }

    func activate() {
        guard !isActivated, !isActivating else { return }
        isActivating = true
        errorMessage = nil
        session.activate(on: .main) { [weak self] event in
            self?.handleEvent(event)
        }
    }

    func showPicker(
        items: [ASPickerDisplayItem],
        onReady: @escaping (ASAccessory) -> Void
    ) {
        guard isActivated, !isPickerPresented else { return }
        pickerRequestID += 1
        let requestID = pickerRequestID
        isPickerPresented = true
        errorMessage = nil
        pendingAccessory = nil
        onAccessoryReady = onReady
        if #available(iOS 26.0, *) {
            applyPickerSettings(to: session, filter: filter)
        }
        session.showPicker(for: items) { @Sendable [weak self] error in
            if let error {
                Task { @MainActor [weak self] in
                    guard let self, self.pickerRequestID == requestID else { return }
                    if (error as? ASError)?.code != .userCancelled {
                        self.errorMessage = error.localizedDescription
                    }
                    self.pickerRequestID += 1
                    self.pendingAccessory = nil
                    self.onAccessoryReady = nil
                    self.isPickerPresented = false
                }
            }
        }
    }

    func remove(_ accessory: ASAccessory) {
        guard isActivated else { return }
        session.removeAccessory(accessory) { @Sendable [weak self] error in
            guard let error else { return }
            Task { @MainActor in self?.errorMessage = error.localizedDescription }
        }
    }

    private func handleEvent(_ event: ASAccessoryEvent) {
        switch event.eventType {
        case .activated:
            isActivating = false
            isActivated = true
            pairedAccessories = session.accessories
        case .accessoryDiscovered:
            guard isPickerPresented else { return }
            let requestID = pickerRequestID
            filter?.process(event, in: session) { [weak self] error in
                guard let self, self.pickerRequestID == requestID else { return }
                self.errorMessage = error.localizedDescription
            }
        case .accessoryAdded:
            if isPickerPresented { pendingAccessory = event.accessory }
            if let accessory = event.accessory,
               !pairedAccessories.contains(accessory) {
                pairedAccessories.append(accessory)
            }
        case .accessoryRemoved:
            if let accessory = event.accessory {
                pairedAccessories.removeAll { $0 == accessory }
            }
        case .accessoryChanged:
            if let accessory = event.accessory,
               let index = pairedAccessories.firstIndex(of: accessory) {
                pairedAccessories[index] = accessory
            }
        case .pickerDidPresent:
            isPickerPresented = true
        case .pickerDidDismiss:
            isPickerPresented = false
            pickerRequestID += 1
            let accessory = pendingAccessory
            let onReady = onAccessoryReady
            pendingAccessory = nil
            onAccessoryReady = nil
            if let accessory {
                onReady?(accessory)
            }
        case .pickerSetupFailed:
            errorMessage = event.error?.localizedDescription ?? "Accessory setup failed."
            pendingAccessory = nil
            onAccessoryReady = nil
        case .invalidated:
            isActivating = false
            isActivated = false
            isPickerPresented = false
            pickerRequestID += 1
            pendingAccessory = nil
            onAccessoryReady = nil
            pairedAccessories = []
            session = ASAccessorySession()
            errorMessage = event.error?.localizedDescription ?? "Accessory session ended."
        default:
            break
        }
    }
}
```

## SwiftUI Integration

### AccessorySetupKit in a SwiftUI View

```swift
import SwiftUI
import AccessorySetupKit
import CoreBluetooth

struct AccessorySetupView: View {
    @State private var manager = AccessoryManager()
    @State private var selectedName: String?

    var body: some View {
        List {
            Section("Paired Accessories") {
                ForEach(manager.pairedAccessories, id: \.self) { accessory in
                    HStack {
                        Text(accessory.displayName)
                        Spacer()
                        Text(accessory.state == .authorized ? "Authorized" : "Pending")
                            .foregroundStyle(.secondary)
                    }
                }
            }

            Section {
                if let error = manager.errorMessage {
                    Text(error)
                    if !manager.isActivated {
                        Button("Retry") { manager.activate() }
                    }
                }
                if let selectedName { Text("Selected \(selectedName)") }
                Button("Add Accessory") {
                    addAccessory()
                }
                .disabled(!manager.isActivated || manager.isPickerPresented)
            }
        }
        .onAppear {
            manager.activate()
        }
    }

    private func addAccessory() {
        let descriptor = ASDiscoveryDescriptor()
        descriptor.bluetoothServiceUUID = CBUUID(string: "ABCD1234-0000-1000-8000-00805F9B34FB")

        guard let image = UIImage(named: "my-accessory") else { return }

        let item = ASPickerDisplayItem(
            name: "My Accessory",
            productImage: image,
            descriptor: descriptor
        )

        manager.showPicker(items: [item]) { accessory in
            selectedName = accessory.displayName
        }
    }
}
```

### Tracking Picker State

Disable UI elements while the picker is active to prevent double presentation:

```swift
Button("Add Accessory") {
    addAccessory()
}
.disabled(!manager.isActivated || manager.isPickerPresented)
```

The picker runs in a separate process and occludes part of the app. Avoid
making UI updates that would not be visible while the picker is shown. Use
`.pickerDidPresent` and `.pickerDidDismiss` events to track visibility.
