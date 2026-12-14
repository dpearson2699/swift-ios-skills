# Core Bluetooth Extended Patterns

Use these recipes for SwiftUI state, reconnects, ranging and peripheral data exchange.

## Contents

- [SwiftUI BLE Integration](#swiftui-ble-integration)
- [Reconnection Strategies](#reconnection-strategies)
- [Channel Sounding](#channel-sounding)
- [Data Parsing Helpers](#data-parsing-helpers)
- [Write Flow Control](#write-flow-control)
- [Multiple Peripheral Management](#multiple-peripheral-management)
- [L2CAP Channels](#l2cap-channels)
- [Peripheral Role: Responding to Requests](#peripheral-role-responding-to-requests)

## SwiftUI BLE Integration

### Observable Bluetooth Manager

```swift
import CoreBluetooth
import SwiftUI

@Observable
@MainActor
final class BLEViewModel: NSObject {
    private var centralManager: CBCentralManager?
    private var connectedPeripheral: CBPeripheral?

    var isBluetoothOn = false
    var isScanning = false
    var isConnected = false
    var isReconnecting = false
    var discoveredDevices: [DiscoveredDevice] = []
    var heartRate: Int = 0

    struct DiscoveredDevice: Identifiable {
        let id: UUID
        let name: String
        let rssi: Int
        let peripheral: CBPeripheral
    }

    func activate() {
        guard centralManager == nil else { return }
        centralManager = CBCentralManager(delegate: self, queue: nil)
    }

    func startScan() {
        guard isBluetoothOn, !isScanning, let centralManager else { return }
        discoveredDevices.removeAll()
        isScanning = true
        centralManager.scanForPeripherals(
            withServices: [CBUUID(string: "180D")],
            options: nil
        )
    }

    func stopScan() {
        if isBluetoothOn {
            centralManager?.stopScan()
        }
        isScanning = false
    }

    func connect(to device: DiscoveredDevice) {
        guard isBluetoothOn, let centralManager else { return }
        stopScan()
        if let current = connectedPeripheral {
            guard current.identifier != device.id else { return }
            current.delegate = nil
            centralManager.cancelPeripheralConnection(current)
            isConnected = false
            heartRate = 0
        }
        isReconnecting = false
        connectedPeripheral = device.peripheral
        centralManager.connect(device.peripheral, options: [
            CBConnectPeripheralOptionEnableAutoReconnect: true
        ])
    }

    func disconnect() {
        guard let peripheral = connectedPeripheral else { return }
        peripheral.delegate = nil
        connectedPeripheral = nil
        isConnected = false
        isReconnecting = false
        heartRate = 0
        if isBluetoothOn {
            centralManager?.cancelPeripheralConnection(peripheral)
        }
    }
}

extension BLEViewModel: @MainActor CBCentralManagerDelegate {
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        isBluetoothOn = central.state == .poweredOn
        guard !isBluetoothOn else { return }
        isScanning = false
        isConnected = false
        isReconnecting = false
        heartRate = 0
        discoveredDevices.removeAll()
        connectedPeripheral?.delegate = nil
        connectedPeripheral = nil
    }

    func centralManager(
        _ central: CBCentralManager,
        didDiscover peripheral: CBPeripheral,
        advertisementData: [String: Any],
        rssi RSSI: NSNumber
    ) {
        guard isScanning, isBluetoothOn else { return }
        let name = peripheral.name ?? "Unknown"
        let device = DiscoveredDevice(
            id: peripheral.identifier,
            name: name,
            rssi: RSSI.intValue,
            peripheral: peripheral
        )
        if let index = discoveredDevices.firstIndex(where: { $0.id == device.id }) {
            discoveredDevices[index] = device
        } else {
            discoveredDevices.append(device)
        }
    }

    func centralManager(
        _ central: CBCentralManager,
        didConnect peripheral: CBPeripheral
    ) {
        guard connectedPeripheral?.identifier == peripheral.identifier else {
            central.cancelPeripheralConnection(peripheral)
            return
        }
        connectedPeripheral = peripheral
        isConnected = true
        isReconnecting = false
        peripheral.delegate = self
        peripheral.discoverServices([CBUUID(string: "180D")])
    }

    func centralManager(
        _ central: CBCentralManager,
        didFailToConnect peripheral: CBPeripheral,
        error: (any Error)?
    ) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        peripheral.delegate = nil
        connectedPeripheral = nil
        isConnected = false
        isReconnecting = false
        heartRate = 0
    }

    func centralManager(
        _ central: CBCentralManager,
        didDisconnectPeripheral peripheral: CBPeripheral,
        timestamp: CFAbsoluteTime,
        isReconnecting: Bool,
        error: (any Error)?
    ) {
        guard connectedPeripheral?.identifier == peripheral.identifier else { return }
        isConnected = false
        self.isReconnecting = isReconnecting
        heartRate = 0
        if isReconnecting {
            connectedPeripheral = peripheral
        } else {
            peripheral.delegate = nil
            connectedPeripheral = nil
        }
    }
}

extension BLEViewModel: @MainActor CBPeripheralDelegate {
    func peripheral(
        _ peripheral: CBPeripheral,
        didDiscoverServices error: (any Error)?
    ) {
        guard error == nil,
              connectedPeripheral?.identifier == peripheral.identifier,
              let services = peripheral.services else { return }
        for service in services {
            peripheral.discoverCharacteristics(
                [CBUUID(string: "2A37")],
                for: service
            )
        }
    }

    func peripheral(
        _ peripheral: CBPeripheral,
        didDiscoverCharacteristicsFor service: CBService,
        error: (any Error)?
    ) {
        guard error == nil,
              connectedPeripheral?.identifier == peripheral.identifier,
              let characteristics = service.characteristics else { return }
        for char in characteristics where char.properties.contains(.notify) {
            peripheral.setNotifyValue(true, for: char)
        }
    }

    func peripheral(
        _ peripheral: CBPeripheral,
        didUpdateValueFor characteristic: CBCharacteristic,
        error: (any Error)?
    ) {
        guard error == nil,
              connectedPeripheral?.identifier == peripheral.identifier,
              characteristic.uuid == CBUUID(string: "2A37"),
              let data = characteristic.value,
              data.count >= 2 else { return }
        let flags = data[0]
        let bpm: Int
        if (flags & 0x01) != 0 {
            guard data.count >= 3 else { return }
            bpm = Int(data[1]) | (Int(data[2]) << 8)
        } else {
            bpm = Int(data[1])
        }
        heartRate = bpm
    }
}
```

Passing `nil` for `queue` delivers `CBCentralManagerDelegate` and `CBPeripheralDelegate` callbacks serially on the main queue, so `@MainActor` isolated conformances preserve callback order synchronously. Retain `connectedPeripheral` when `isReconnecting` is `true`, and clear peripheral delegates and cached references when disconnecting or leaving `.poweredOn`.

### SwiftUI View

```swift
struct HeartRateView: View {
    @State private var viewModel = BLEViewModel()

    var body: some View {
        NavigationStack {
            Group {
                if viewModel.isConnected {
                    VStack {
                        Image(systemName: "heart.fill")
                            .font(.system(size: 60))
                            .foregroundStyle(.red)
                        Text("\(viewModel.heartRate) BPM")
                            .font(.largeTitle.monospacedDigit())
                        Button("Disconnect") { viewModel.disconnect() }
                    }
                } else if viewModel.isReconnecting {
                    ProgressView("Reconnecting")
                    Button("Cancel") { viewModel.disconnect() }
                } else {
                    List(viewModel.discoveredDevices) { device in
                        Button {
                            viewModel.connect(to: device)
                        } label: {
                            HStack {
                                Text(device.name)
                                Spacer()
                                Text("\(device.rssi) dBm")
                                    .foregroundStyle(.secondary)
                            }
                        }
                    }
                }
            }
            .navigationTitle("Heart Rate Monitor")
            .toolbar {
                if !viewModel.isConnected && !viewModel.isReconnecting {
                    Button(viewModel.isScanning ? "Stop" : "Scan") {
                        viewModel.isScanning ? viewModel.stopScan() : viewModel.startScan()
                    }
                }
            }
        }
        .onAppear { viewModel.activate() }
        .onDisappear {
            viewModel.stopScan()
            viewModel.disconnect()
        }
    }
}
```

## Reconnection Strategies

### Auto-Reconnect on Disconnect

For a view-owned connection, opt in with
[`CBConnectPeripheralOptionEnableAutoReconnect`](https://sosumi.ai/documentation/corebluetooth/cbconnectperipheraloptionenableautoreconnect)
on iOS 17 or later. Keep the peripheral while `isReconnecting` is true.
Avoid issuing a second connect during a system retry. After an explicit
disconnect or a final failure, let the user choose whether to reconnect.
Move ownership above the view if monitoring should outlive it.

### Reconnecting to Known Peripherals

Store the peripheral's UUID and reconnect at next launch using
`retrievePeripherals(withIdentifiers:)`.

```swift
func reconnectToKnownDevice(uuid: UUID) {
    let peripherals = centralManager.retrievePeripherals(
        withIdentifiers: [uuid]
    )
    if let peripheral = peripherals.first {
        connectedPeripheral = peripheral
        centralManager.connect(peripheral, options: nil)
    }
}
```

### Retrieving Already-Connected Peripherals

If another app has connected to the peripheral, you can retrieve it by service.

```swift
func findConnectedHeartRateMonitors() -> [CBPeripheral] {
    centralManager.retrieveConnectedPeripherals(
        withServices: [CBUUID(string: "180D")]
    )
}
```

## Channel Sounding

Use the [Apple sample](https://sosumi.ai/documentation/corebluetooth/measuring-distance-between-devices-using-channel-sounding)
for the full AccessorySetupKit picker and connection flow. Keep the selected
identifier while the central powers on. On a cache miss, scan for the declared
service and connect only to a matching identifier.

Run this single-accessory example from `didConnect` on the central’s serial
queue. Retain the delegate for the connection. If the accessory already has
a GATT delegate, add the callbacks to that delegate instead of replacing it.

```swift
import CoreBluetooth
import Foundation

final class DistanceReader: NSObject, CBPeripheralDelegate {
    private(set) var meters: Double?
    private(set) var rssi: Int?
    private(set) var failure: (any Error)?

    func start(central: CBCentralManager, peripheral: CBPeripheral) {
        guard central.state == .poweredOn, peripheral.state == .connected else { return }
        meters = nil
        rssi = nil
        failure = nil
        peripheral.delegate = self
        if #available(iOS 27, *), CBCentralManager.supports(.channelSounding) {
            peripheral.startChannelSoundingSession(.init(role: .initiator))
        } else {
            peripheral.readRSSI()
        }
    }

    @available(iOS 27, *)
    func peripheral(
        _ peripheral: CBPeripheral,
        didReceive results: CBChannelSoundingProcedureResults?,
        error: (any Error)?
    ) {
        failure = error
        guard error == nil, let value = results?.distance, value > 0 else {
            meters = nil
            return
        }
        meters = value
    }

    @available(iOS 27, *)
    func peripheral(_ peripheral: CBPeripheral, didCompleteChannelSoundingSession error: (any Error)?) {
        meters = nil
        failure = error
        if error != nil, peripheral.state == .connected {
            peripheral.readRSSI()
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didReadRSSI value: NSNumber, error: (any Error)?) {
        rssi = error == nil ? value.intValue : nil
    }
}
```

A negative distance indicates a missing measurement. A procedure failure can
affect one reading. Handle `CBError.channelSoundingProcedureFailed` separately
from `.channelSoundingConfigurationFailed`, which warrants checking accessory
support. Cancel an active session with `cancelChannelSoundingSession()` on
iOS 27+. Discard the reader on disconnect and hide stale results when the
app backgrounds. Simulator can exercise UI with injected measurements only.

For a directional arrow, use the Nearby Interaction path after pairing and
connecting. Check `NISession.deviceCapabilities.supportsBluetoothChannelSounding`
and `supportsCameraAssistance`. Pass `peripheral.identifier` as the
`bluetoothChannelSoundingIdentifier` of `NINearbyAccessoryConfiguration`,
enable `isCameraAssistanceEnabled` and run the session with a retained
delegate. Hide the arrow when `horizontalAngle` is absent. Distance and angle
can be missing independently. Invalidate the session at teardown.

## Data Parsing Helpers

### Generic Data Reader

```swift
extension Data {
    func readUInt8(at offset: Int) -> UInt8? {
        guard offset < count else { return nil }
        return self[offset]
    }

    func readUInt16LE(at offset: Int) -> UInt16? {
        guard offset + 1 < count else { return nil }
        return UInt16(self[offset]) | (UInt16(self[offset + 1]) << 8)
    }

    func readUInt32LE(at offset: Int) -> UInt32? {
        guard offset + 3 < count else { return nil }
        return UInt32(self[offset])
            | (UInt32(self[offset + 1]) << 8)
            | (UInt32(self[offset + 2]) << 16)
            | (UInt32(self[offset + 3]) << 24)
    }
}
```

### Battery Level Parser

```swift
func parseBatteryLevel(_ data: Data) -> Int? {
    data.readUInt8(at: 0).map { Int($0) }
}
```

## Write Flow Control

Use `.withResponse` for commands that need delivery confirmation. Reserve
`.withoutResponse` for streaming or fire-and-forget payloads, and pause when the
peripheral cannot accept more unacknowledged writes.

```swift
func writeChunks(_ chunks: [Data],
                 to characteristic: CBCharacteristic,
                 on peripheral: CBPeripheral) {
    for chunk in chunks {
        guard chunk.count <= peripheral.maximumWriteValueLength(for: .withoutResponse),
              peripheral.canSendWriteWithoutResponse else { return }
        peripheral.writeValue(chunk, for: characteristic, type: .withoutResponse)
    }
}

func peripheralIsReady(toSendWriteWithoutResponse peripheral: CBPeripheral) {
    // Continue draining queued chunks here.
}
```

## Multiple Peripheral Management

### Managing Several Connections

```swift
@MainActor
final class MultiDeviceManager: NSObject {
    private var centralManager: CBCentralManager!
    private var connectedPeripherals: [UUID: CBPeripheral] = [:]

    func centralManager(
        _ central: CBCentralManager,
        didDiscover peripheral: CBPeripheral,
        advertisementData: [String: Any],
        rssi RSSI: NSNumber
    ) {
        let id = peripheral.identifier
        guard connectedPeripherals[id] == nil else { return }
        connectedPeripherals[id] = peripheral
        central.connect(peripheral)
    }

    func centralManager(
        _ central: CBCentralManager,
        didConnect peripheral: CBPeripheral
    ) {
        peripheral.delegate = self
        peripheral.discoverServices(nil)
    }

    func disconnectAll() {
        for peripheral in connectedPeripherals.values {
            centralManager.cancelPeripheralConnection(peripheral)
        }
        connectedPeripherals.removeAll()
    }
}
```

## L2CAP Channels

Use L2CAP channels for higher-throughput, stream-oriented data transfer.

### Central Side

This example owns the peripheral delegate. If one already exists, forward the channel callback from it. Use a main-queue central manager so stream events and peripheral callbacks run on the same queue. Retain the owner through disconnection and call `close()` when the connection ends.

```swift
import CoreBluetooth
import Foundation

final class L2CAPChannelSession: NSObject, CBPeripheralDelegate, StreamDelegate {
    private var channel: CBL2CAPChannel?

    func open(on peripheral: CBPeripheral, psm: CBL2CAPPSM) {
        close()
        peripheral.delegate = self
        peripheral.openL2CAPChannel(psm)
    }

    func peripheral(
        _ peripheral: CBPeripheral,
        didOpen channel: CBL2CAPChannel?,
        error: (any Error)?
    ) {
        guard
            error == nil,
            let channel,
            let inputStream = channel.inputStream,
            let outputStream = channel.outputStream
        else { return }

        close()
        self.channel = channel
        inputStream.delegate = self
        outputStream.delegate = self
        inputStream.schedule(in: .main, forMode: .default)
        outputStream.schedule(in: .main, forMode: .default)
        inputStream.open()
        outputStream.open()
    }

    func stream(_ aStream: Stream, handle eventCode: Stream.Event) {
        guard aStream === channel?.inputStream || aStream === channel?.outputStream else { return }
        if eventCode.contains(.endEncountered) || eventCode.contains(.errorOccurred) {
            close()
        }
    }

    func close() {
        guard let channel else { return }
        if let inputStream = channel.inputStream {
            inputStream.delegate = nil
            inputStream.close()
            inputStream.remove(from: .main, forMode: .default)
        }
        if let outputStream = channel.outputStream {
            outputStream.delegate = nil
            outputStream.close()
            outputStream.remove(from: .main, forMode: .default)
        }
        self.channel = nil
    }
}
```

### Peripheral Side

```swift
// Publish a channel listener
peripheralManager.publishL2CAPChannel(withEncryption: true)

func peripheralManager(
    _ peripheral: CBPeripheralManager,
    didPublishL2CAPChannel PSM: CBL2CAPPSM,
    error: Error?
) {
    // Share the PSM with centrals via a characteristic value
    print("Published L2CAP channel on PSM: \(PSM)")
}
```

## Peripheral Role: Responding to Requests

When acting as a peripheral, respond to read and write requests from connected centrals.

```swift
extension BLEPeripheralManager: CBPeripheralManagerDelegate {
    func peripheralManager(
        _ peripheral: CBPeripheralManager,
        didReceiveRead request: CBATTRequest
    ) {
        if request.characteristic.uuid == charUUID {
            let value = currentSensorData()
            request.value = value.subdata(
                in: request.offset..<value.count
            )
            peripheral.respond(to: request, withResult: .success)
        } else {
            peripheral.respond(to: request, withResult: .attributeNotFound)
        }
    }

    func peripheralManager(
        _ peripheral: CBPeripheralManager,
        didReceiveWrite requests: [CBATTRequest]
    ) {
        for request in requests {
            if let value = request.value {
                handleIncomingData(value)
            }
        }
        // Respond to the first request -- Core Bluetooth sends the
        // response for all requests in the batch
        if let first = requests.first {
            peripheral.respond(to: first, withResult: .success)
        }
    }

    func peripheralManager(
        _ peripheral: CBPeripheralManager,
        central: CBCentral,
        didSubscribeTo characteristic: CBCharacteristic
    ) {
        // Central subscribed to notifications -- start sending updates
        startSendingUpdates()
    }

    func peripheralManager(
        _ peripheral: CBPeripheralManager,
        central: CBCentral,
        didUnsubscribeFrom characteristic: CBCharacteristic
    ) {
        stopSendingUpdates()
    }
}
```
