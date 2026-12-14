# HomeKit + Matter Extended Patterns

Overflow reference for the `homekit` skill. Contains advanced patterns
that exceed the main skill file's scope.

## Contents

- [SwiftUI HomeKit Integration](#swiftui-homekit-integration)
- [Full Delegate Wiring](#full-delegate-wiring)
- [Service Type Discovery](#service-type-discovery)
- [Advanced Matter Extension Handler](#advanced-matter-extension-handler)
- [Testing with HomeKit Accessory Simulator](#testing-with-homekit-accessory-simulator)

## SwiftUI HomeKit Integration

### HomeKit Store with `@Observable`

`HMHomeManager.primaryHome` was deprecated in iOS 16.1 and is no longer supported. Track an explicit `selectedHomeID` against `homes`, auto-select only when a single home exists, and let the user pick a home whenever `homes.count > 1`.

```swift
import HomeKit
import SwiftUI

@Observable
@MainActor
final class HomeStore: NSObject {
    let homeManager = HMHomeManager()

    var homes: [HMHome] = []
    var selectedHomeID: UUID?
    var isAuthorized = false
    private(set) var hasLoaded = false

    override init() {
        super.init()
        homeManager.delegate = self
    }

    var selectedHome: HMHome? {
        if let selectedHomeID,
           let matched = homes.first(where: { $0.uniqueIdentifier == selectedHomeID }) {
            return matched
        }
        return homes.count == 1 ? homes.first : nil
    }

    var accessories: [HMAccessory] {
        selectedHome?.accessories ?? []
    }

    var rooms: [HMRoom] {
        selectedHome?.rooms ?? []
    }

    func selectHome(_ home: HMHome) {
        selectedHomeID = home.uniqueIdentifier
    }

    func addHome(name: String) async throws {
        try await withCheckedThrowingContinuation { (continuation: CheckedContinuation<Void, Error>) in
            homeManager.addHome(withName: name) { _, error in
                if let error {
                    continuation.resume(throwing: error)
                } else {
                    continuation.resume()
                }
            }
        }
    }

    private func refreshHomes() {
        isAuthorized = homeManager.authorizationStatus.contains(.authorized)
        homes = homeManager.homes
        selectedHomeID = selectedHome?.uniqueIdentifier
        hasLoaded = true
    }
}

extension HomeStore: HMHomeManagerDelegate {
    nonisolated func homeManagerDidUpdateHomes(_ manager: HMHomeManager) {
        Task { @MainActor in
            refreshHomes()
        }
    }

    nonisolated func homeManager(
        _ manager: HMHomeManager,
        didUpdate status: HMHomeManagerAuthorizationStatus
    ) {
        Task { @MainActor in
            isAuthorized = status.contains(.authorized)
            if hasLoaded { refreshHomes() }
        }
    }

    nonisolated func homeManager(
        _ manager: HMHomeManager,
        didAdd home: HMHome
    ) {
        Task { @MainActor in
            refreshHomes()
        }
    }

    nonisolated func homeManager(
        _ manager: HMHomeManager,
        didRemove home: HMHome
    ) {
        Task { @MainActor in
            refreshHomes()
        }
    }
}
```

### Accessory List View

Pass the shared `HomeStore` from the parent. Keep the home switcher available even when a home has no accessories. Include accessories that lack a named room.

```swift
struct AccessoryListView: View {
    let homeStore: HomeStore

    var body: some View {
        NavigationStack {
            Group {
                if !homeStore.hasLoaded {
                    ProgressView("Loading homes")
                } else if !homeStore.isAuthorized {
                    ContentUnavailableView(
                        "HomeKit Access Required",
                        systemImage: "house.fill",
                        description: Text("Grant access in Settings to manage your home.")
                    )
                } else if homeStore.homes.isEmpty {
                    ContentUnavailableView(
                        "No Homes",
                        systemImage: "house",
                        description: Text("Create a home in the Home app to start adding accessories.")
                    )
                } else if let selectedHome = homeStore.selectedHome {
                    if selectedHome.accessories.isEmpty {
                        ContentUnavailableView(
                            "No Accessories",
                            systemImage: "lightbulb",
                            description: Text("Add accessories to \(selectedHome.name) using the Home app.")
                        )
                    } else {
                        accessoryList(for: selectedHome)
                    }
                } else {
                    homePickerList
                }
            }
            .navigationTitle(homeStore.selectedHome?.name ?? "Homes")
            .toolbar {
                if homeStore.homes.count > 1, homeStore.selectedHome != nil {
                    Menu("Switch Home", systemImage: "house") {
                        homeChoices
                    }
                }
            }
        }
    }

    private var homePickerList: some View {
        List {
            Section("Select a Home") { homeChoices }
        }
    }

    private var homeChoices: some View {
        ForEach(homeStore.homes, id: \.uniqueIdentifier) { home in
            Button(home.name) { homeStore.selectHome(home) }
        }
    }

    private func accessoryList(for home: HMHome) -> some View {
        let namedRoomIDs = Set(home.rooms.map(\.uniqueIdentifier))
        let unassignedAccessories = home.accessories.filter { accessory in
            guard let room = accessory.room else { return true }
            return !namedRoomIDs.contains(room.uniqueIdentifier)
        }
        let defaultRoomName = home.roomForEntireHome().name
        let unassignedSectionTitle = defaultRoomName.isEmpty ? "Unassigned" : defaultRoomName

        return List {
            ForEach(home.rooms, id: \.uniqueIdentifier) { room in
                let roomAccessories = home.accessories.filter {
                    $0.room?.uniqueIdentifier == room.uniqueIdentifier
                }
                if !roomAccessories.isEmpty {
                    Section(room.name.isEmpty ? "Unnamed Room" : room.name) {
                        ForEach(roomAccessories, id: \.uniqueIdentifier) { accessory in
                            AccessoryRow(accessory: accessory)
                        }
                    }
                }
            }

            if !unassignedAccessories.isEmpty {
                Section(unassignedSectionTitle) {
                    ForEach(unassignedAccessories, id: \.uniqueIdentifier) { accessory in
                        AccessoryRow(accessory: accessory)
                    }
                }
            }
        }
    }
}

struct AccessoryRow: View {
    let accessory: HMAccessory

    var body: some View {
        HStack {
            Image(systemName: iconName)
            VStack(alignment: .leading) {
                Text(accessory.name)
                    .font(.headline)
                Text(accessory.isReachable ? "Reachable" : "Not Reachable")
                    .font(.caption)
                    .foregroundStyle(accessory.isReachable ? Color.green : Color.secondary)
            }
        }
    }

    private var iconName: String {
        switch accessory.category.categoryType {
        case HMAccessoryCategoryTypeLightbulb: return "lightbulb.fill"
        case HMAccessoryCategoryTypeThermostat: return "thermometer"
        case HMAccessoryCategoryTypeDoorLock: return "lock.fill"
        case HMAccessoryCategoryTypeSwitch: return "light.switch.2"
        default: return "house.fill"
        }
    }
}
```

### Light Control View

```swift
struct LightControlView: View {
    let accessory: HMAccessory

    private struct LoadedCharacteristics {
        let accessoryID: UUID
        let power: HMCharacteristic
        let brightness: HMCharacteristic?
    }

    @State private var isOn = false
    @State private var brightness: Double = 100
    @State private var loaded: LoadedCharacteristics?
    @State private var isApplying = false
    @State private var errorMessage: String?

    private var lightbulbService: HMService? {
        accessory.services.first {
            $0.serviceType == HMServiceTypeLightbulb
        }
    }

    private var powerCharacteristic: HMCharacteristic? {
        lightbulbService?.characteristics.first {
            $0.characteristicType == HMCharacteristicTypePowerState
        }
    }

    private var brightnessCharacteristic: HMCharacteristic? {
        lightbulbService?.characteristics.first {
            $0.characteristicType == HMCharacteristicTypeBrightness
        }
    }

    private var currentLoaded: LoadedCharacteristics? {
        guard let loaded,
              loaded.accessoryID == accessory.uniqueIdentifier,
              loaded.power.uniqueIdentifier == powerCharacteristic?.uniqueIdentifier,
              loaded.brightness?.uniqueIdentifier == brightnessCharacteristic?.uniqueIdentifier else {
            return nil
        }
        return loaded
    }

    private var canEdit: Bool {
        currentLoaded != nil && !isApplying
    }

    var body: some View {
        VStack {
            Toggle("Power", isOn: $isOn)
            if isOn, currentLoaded?.brightness != nil {
                Slider(value: $brightness, in: 0...100, step: 1)
                Text("Brightness: \(Int(brightness))%")
            }
            Button("Apply") {
                applyChanges()
            }
            if let errorMessage {
                Text(errorMessage)
            }
        }
        .disabled(!canEdit)
        .padding()
        .task(id: accessory.uniqueIdentifier) { await readCurrentState() }
    }

    private func applyChanges() {
        guard !isApplying, let target = currentLoaded else { return }
        let targetIsOn = isOn
        let targetBrightness = Int(brightness)

        isApplying = true
        errorMessage = nil

        Task {
            defer { isApplying = false }
            do {
                try await target.power.writeValue(targetIsOn)
                guard !Task.isCancelled else { return }
                if targetIsOn, let brightnessCharacteristic = target.brightness {
                    try await brightnessCharacteristic.writeValue(targetBrightness)
                }
            } catch {
                guard !Task.isCancelled, loaded?.accessoryID == target.accessoryID else { return }
                errorMessage = error.localizedDescription
            }
        }
    }

    private func readCurrentState() async {
        guard !Task.isCancelled else { return }
        let targetBrightness = brightnessCharacteristic
        loaded = nil
        isOn = false
        brightness = 100
        errorMessage = nil

        guard let targetPower = powerCharacteristic else {
            errorMessage = "Power control is unavailable."
            return
        }

        do {
            try await targetPower.readValue()
            guard !Task.isCancelled else { return }
            guard let powerState = targetPower.value as? Bool else {
                errorMessage = "Invalid power state value."
                return
            }

            var loadedBrightness: Double = 100
            if let targetBrightness {
                try await targetBrightness.readValue()
                guard !Task.isCancelled else { return }
                guard let brightnessValue = targetBrightness.value as? Int else {
                    errorMessage = "Invalid brightness value."
                    return
                }
                loadedBrightness = Double(min(max(brightnessValue, 0), 100))
            }

            isOn = powerState
            brightness = loadedBrightness
            loaded = LoadedCharacteristics(
                accessoryID: accessory.uniqueIdentifier,
                power: targetPower,
                brightness: targetBrightness
            )
        } catch {
            guard !Task.isCancelled else { return }
            errorMessage = error.localizedDescription
        }
    }
}
```

## Full Delegate Wiring

### HMHomeDelegate

```swift
extension HomeStore: HMHomeDelegate {
    nonisolated func home(
        _ home: HMHome,
        didAdd accessory: HMAccessory
    ) {
        accessory.delegate = self
        Task { @MainActor in
            // Refresh accessory list
        }
    }

    nonisolated func home(
        _ home: HMHome,
        didRemove accessory: HMAccessory
    ) {
        Task { @MainActor in
            // Refresh accessory list
        }
    }

    nonisolated func home(
        _ home: HMHome,
        didAdd room: HMRoom
    ) {
        Task { @MainActor in
            // Refresh room list
        }
    }

    nonisolated func home(
        _ home: HMHome,
        didUpdateNameFor room: HMRoom
    ) {
        Task { @MainActor in
            // Update room name display
        }
    }
}
```

### HMAccessoryDelegate

```swift
extension HomeStore: HMAccessoryDelegate {
    nonisolated func accessory(
        _ accessory: HMAccessory,
        service: HMService,
        didUpdateValueFor characteristic: HMCharacteristic
    ) {
        Task { @MainActor in
            // Update UI for the changed characteristic
            let newValue = characteristic.value
            print("\(accessory.name).\(characteristic.characteristicType) = \(newValue ?? "nil")")
        }
    }

    nonisolated func accessoryDidUpdateReachability(
        _ accessory: HMAccessory
    ) {
        Task { @MainActor in
            print("\(accessory.name) reachable: \(accessory.isReachable)")
        }
    }

    nonisolated func accessoryDidUpdateName(
        _ accessory: HMAccessory
    ) {
        Task { @MainActor in
            // Refresh name display
        }
    }
}
```

## Service Type Discovery

### Finding Specific Service Types

```swift
// Find all thermostats in the home
let thermostats = home.servicesWithTypes([HMServiceTypeThermostat]) ?? []

for service in thermostats {
    let currentTemp = service.characteristics.first {
        $0.characteristicType == HMCharacteristicTypeCurrentTemperature
    }
    let targetTemp = service.characteristics.first {
        $0.characteristicType == HMCharacteristicTypeTargetTemperature
    }

    currentTemp?.readValue { _ in
        print("Current: \(currentTemp?.value ?? "?")")
    }
}
```

### Common Service Types

| Constant | Description |
|---|---|
| `HMServiceTypeLightbulb` | Light control (on/off, brightness, color) |
| `HMServiceTypeThermostat` | Temperature control |
| `HMServiceTypeLockMechanism` | Door lock |
| `HMServiceTypeGarageDoorOpener` | Garage door |
| `HMServiceTypeSwitch` | Generic on/off switch |
| `HMServiceTypeMotionSensor` | Motion detection |
| `HMServiceTypeTemperatureSensor` | Temperature reading |
| `HMServiceTypeContactSensor` | Door/window open/close |

### Common Characteristic Types

| Constant | Value Type | Description |
|---|---|---|
| `HMCharacteristicTypePowerState` | Bool | On/off |
| `HMCharacteristicTypeBrightness` | Int (0-100) | Light brightness |
| `HMCharacteristicTypeHue` | Float (0-360) | Light hue |
| `HMCharacteristicTypeSaturation` | Float (0-100) | Light saturation |
| `HMCharacteristicTypeCurrentTemperature` | Float | Celsius reading |
| `HMCharacteristicTypeTargetTemperature` | Float | Celsius target |
| `HMCharacteristicTypeLockCurrentState` | Int | Lock state (0=unsecured) |
| `HMCharacteristicTypeLockTargetState` | Int | Lock target state |

## Advanced Matter Extension Handler

### Full Handler with Network Selection

```swift
import MatterSupport

final class MyMatterHandler: MatterAddDeviceExtensionRequestHandler {

    override func validateDeviceCredential(
        _ deviceCredential:
            MatterAddDeviceExtensionRequestHandler.DeviceCredential
    ) async throws {
        // Validate the Device Attestation Certificate (DAC) against
        // your Product Attestation Authority (PAA) root certificates.
        let dac = deviceCredential.deviceAttestationCertificate
        let pai = deviceCredential.productAttestationIntermediateCertificate
        let cd = deviceCredential.certificationDeclaration

        // If validation fails, throw an error to reject the device
        guard isValidCertificateChain(dac: dac, pai: pai, cd: cd) else {
            throw MatterCommissioningError.invalidCredential
        }
    }

    override func rooms(
        in home: MatterAddDeviceRequest.Home?
    ) async -> [MatterAddDeviceRequest.Room] {
        // Fetch rooms from your backend for the given home
        guard let home else { return [] }

        let roomNames = await fetchRoomsFromBackend(homeName: home.displayName)
        return roomNames.map { MatterAddDeviceRequest.Room(displayName: $0) }
    }

    override func configureDevice(
        named name: String,
        in room: MatterAddDeviceRequest.Room?
    ) async {
        // Save device configuration to your ecosystem backend
        await saveDeviceToBackend(
            deviceName: name,
            roomName: room?.displayName
        )
    }

    override func commissionDevice(
        in home: MatterAddDeviceRequest.Home?,
        onboardingPayload: String,
        commissioningID: UUID
    ) async throws {
        // Commission the device into your Matter fabric
        // using the Matter framework (MTRDeviceController)
        try await commissionToFabric(
            payload: onboardingPayload,
            commissioningID: commissioningID
        )
    }

    override func selectWiFiNetwork(
        from networks:
            [MatterAddDeviceExtensionRequestHandler.WiFiScanResult]
    ) async throws
        -> MatterAddDeviceExtensionRequestHandler.WiFiNetworkAssociation {
        // Use the system default network or specify one
        return .defaultSystemNetwork
    }

    override func selectThreadNetwork(
        from networks:
            [MatterAddDeviceExtensionRequestHandler.ThreadScanResult]
    ) async throws
        -> MatterAddDeviceExtensionRequestHandler.ThreadNetworkAssociation {
        return .defaultSystemNetwork
    }
}
```

## Testing with HomeKit Accessory Simulator

1. Download **Additional Tools for Xcode** from Apple's developer downloads page
2. Launch **HomeKit Accessory Simulator**
3. Create simulated accessories (lights, locks, sensors)
4. Pair them with your app running in Simulator or on device

```swift
#if DEBUG
import os
let homeKitLog = Logger(subsystem: "com.example.app", category: "HomeKit")

func logAccessories(in home: HMHome) {
    for accessory in home.accessories {
        homeKitLog.debug("Accessory: \(accessory.name), reachable: \(accessory.isReachable)")
        for service in accessory.services {
            homeKitLog.debug("  Service: \(service.localizedDescription)")
        }
    }
}
#endif
```
