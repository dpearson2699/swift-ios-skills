---
name: ios-simulator
description: "Manage Simulator with xcrun simctl and inspect simulated and physical devices in Xcode 27 Device Hub. Use when scripting boot, install, permissions, push, location, deep links, logs or screen capture, troubleshooting CoreSimulator, or deciding which tests need a real device."
---

# iOS Simulator

Load [the simctl command reference](references/simctl-commands.md) when you need
complete command tables, JSON parsing, privacy/status-bar values, Logger filter
setup, or boot recovery commands.

## Contents

- [Device Hub in Xcode 27](#device-hub-in-xcode-27)
- [Device Lifecycle](#device-lifecycle)
- [App Install and Launch](#app-install-and-launch)
- [Testing Workflows](#testing-workflows)
- [Screenshot and Video Recording](#screenshot-and-video-recording)
- [Log Streaming](#log-streaming)
- [Compile-Time Simulator Detection](#compile-time-simulator-detection)
- [Simulator Limitations](#simulator-limitations)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Device Hub in Xcode 27

Choose **Manage Devices** from Xcode’s run destination menu or open
**Xcode > Open Developer Tool > Device Hub**. Expand the sidebar to add a
simulator or choose **Pair Nearby Device** for a physical iPhone, iPad or
Apple Watch running OS 27+. Earlier versions need an initial cable pairing.

Use Device Hub for interactive inspection, memory warnings, slow animations
and supported fold poses. For scripts, discover a runtime and device first.
`simctl` manages simulators. `devicectl` also supports simulated devices in
Xcode 27. When parsing device details from JSON v5, read `properties` in
place of `hardwareProperties`, `deviceProperties` and `connectionProperties`.

## Device Lifecycle

### Listing Devices and Runtimes

```bash
# List all available simulators grouped by runtime
xcrun simctl list devices available

# List installed runtimes
xcrun simctl list runtimes

# List only booted devices
xcrun simctl list devices booted

# JSON output for scripting
xcrun simctl list -j devices available
```

Parse JSON output to find a specific device programmatically. See [references/simctl-commands.md](references/simctl-commands.md) for `jq` parsing examples.

### Creating a Device

```bash
# Find available device types and runtimes
xcrun simctl list devicetypes
xcrun simctl list runtimes

# Create a device — returns the new UDID
xcrun simctl create "My Test Phone" "iPhone 18 Pro" "com.apple.CoreSimulator.SimRuntime.iOS-27-2"
```

Device types and runtime identifiers in examples throughout this skill are illustrative. Run `simctl list devicetypes` and `simctl list runtimes` to find the identifiers available on your system.

Use the returned UDID for subsequent commands.

### Boot, Shutdown, Erase, Delete

```bash
# Boot a specific device
xcrun simctl boot <UDID>

# Boot if needed and wait until the device is ready
xcrun simctl bootstatus <UDID> -b
xcrun simctl reboot <UDID>

# Shutdown a running device
xcrun simctl shutdown <UDID>

# Factory reset — wipes all data, keeps the device
xcrun simctl erase <UDID>

# Delete a specific device
xcrun simctl delete <UDID>
```

Use `booted` as a UDID shorthand when exactly one simulator is running:

```bash
xcrun simctl shutdown booted
```

If multiple simulators are booted, `booted` picks one of them non-deterministically. Prefer explicit UDIDs when running parallel simulators.

In scripts and CI, `xcrun simctl bootstatus <UDID> -b` is the canonical
boot-and-readiness gate before install, launch, push, or location commands.

## App Install and Launch

### Installing an App

Set `UDID` to the chosen simulator and use the same ID for build and install.

```bash
xcodebuild build \
    -scheme MyApp \
    -destination "platform=iOS Simulator,id=$UDID" \
    -derivedDataPath build/

xcrun simctl bootstatus "$UDID" -b

xcrun simctl install "$UDID" build/Build/Products/Debug-iphonesimulator/MyApp.app
```

Install the `.app` directory from the Simulator build products.

### Launching and Terminating

```bash
xcrun simctl launch "$UDID" com.example.MyApp

xcrun simctl launch --console "$UDID" com.example.MyApp

xcrun simctl launch "$UDID" com.example.MyApp --reset-onboarding -AppleLanguages "(fr)"

xcrun simctl terminate "$UDID" com.example.MyApp
```

`--console` is useful for debugging — it shows `print()` and `os_log` output directly in the terminal.

### App Container Paths

```bash
# App bundle location
xcrun simctl get_app_container booted com.example.MyApp app

# Data container (Documents, Library, tmp)
xcrun simctl get_app_container booted com.example.MyApp data

# Shared app group container
xcrun simctl get_app_container booted com.example.MyApp group.com.example.shared
```

## Testing Workflows

### Push Notification Simulation

Create a JSON payload file:

```json
{
    "aps": {
        "alert": {
            "title": "New Message",
            "body": "You have a new message from Alice"
        },
        "badge": 3,
        "sound": "default"
    },
    "customKey": "customValue"
}
```

Send it to the Simulator:

```bash
# Send push payload from file
xcrun simctl push booted com.example.MyApp payload.json

# Pipe payload from stdin
echo '{"aps":{"alert":"Quick test"}}' | xcrun simctl push booted com.example.MyApp -
```

This tests local payload handling and notification UI, not APNs delivery.

### Location Simulation

```bash
# Set a fixed coordinate (latitude, longitude)
xcrun simctl location booted set 37.3349,-122.0090

# List available predefined scenarios
xcrun simctl location booted list

# Run a predefined scenario
xcrun simctl location booted run "City Run"

# Follow custom command-line waypoints
xcrun simctl location booted start --speed=15 --interval=1 \
    37.3349,-122.0090 37.3317,-122.0307

# Read waypoints from stdin, one "lat,lon" pair per line
printf "37.3349,-122.0090\n37.3317,-122.0307\n" | \
    xcrun simctl location booted start --distance=100 -

# Clear the simulated location
xcrun simctl location booted clear
```

Use `set` for one coordinate, `run` for predefined scenario names, and `start` for custom waypoint routes. The command boundary matters: `simctl location run` accepts built-in scenario names (e.g., "City Run", "Freeway Drive"), not GPX file paths; `simctl location start` is the command-line path for custom coordinate waypoints. Use Xcode's Debug > Simulate Location menu for GPX-based routes.

Location simulation affects all apps using Core Location on the booted device. Clear the location when done to avoid unexpected test results.

### Privacy Permissions

```bash
# Grant a permission
xcrun simctl privacy booted grant photos com.example.MyApp

# Revoke a permission
xcrun simctl privacy booted revoke microphone com.example.MyApp

# Reset all permissions for the app
xcrun simctl privacy booted reset all com.example.MyApp
```

Common service names: `photos`, `microphone`, `contacts`, `calendar`, `reminders`, `location`, `location-always`, `motion`, `siri`. See [references/simctl-commands.md](references/simctl-commands.md) for the full list.

Pre-granting permissions in CI avoids system permission dialogs that block automated test runs, but it can mask missing usage description keys. Keep the required Info.plist privacy strings in place and still test the normal prompt flow.

### Deep Links and URLs

```bash
# Open a URL (triggers universal links or custom URL schemes)
xcrun simctl openurl booted "https://example.com/product/123"

# Custom URL scheme
xcrun simctl openurl booted "myapp://settings/notifications"
```

For universal links, the app's associated domains entitlement must be configured. The Simulator uses the `apple-app-site-association` file from the domain.

### Status Bar Overrides

```bash
# Set a clean status bar for screenshots
xcrun simctl status_bar booted override \
    --time "9:41" \
    --batteryState charged \
    --batteryLevel 100 \
    --cellularMode active \
    --cellularBars 4 \
    --wifiBars 3 \
    --operatorName ""

# Clear all overrides
xcrun simctl status_bar booted clear
```

Use status bar overrides to produce consistent App Store screenshots. Always clear overrides after capturing to avoid confusing other testing.

## Screenshot and Video Recording

```bash
# Capture a screenshot
xcrun simctl io booted screenshot screenshot.png

# Record video (press Ctrl+C to stop)
xcrun simctl io booted recordVideo recording.mov

# Screenshot with specific display mask
xcrun simctl io booted screenshot --mask black screenshot.png
```

`--mask` options: `ignored` (default, no mask), `alpha` (transparent corners), `black` (black corners). Use `alpha` or `black` when capturing screenshots that show the device shape. The `alpha` mask is only supported for screenshots — video recording falls back to `black`.

Video recording continues until the process receives SIGINT (Ctrl+C). The recording is saved only after stopping — killing the process with SIGKILL loses the file.

## Log Streaming

### Basic Log Stream

```bash
# Stream all logs at debug level and above
xcrun simctl spawn booted log stream --level debug

# Filter by subsystem
xcrun simctl spawn booted log stream --level debug \
    --predicate 'subsystem == "com.example.app"'

# Filter by subsystem and category
xcrun simctl spawn booted log stream --level debug \
    --predicate 'subsystem == "com.example.app" AND category == "networking"'

# Filter by process name
xcrun simctl spawn booted log stream \
    --predicate 'process == "MyApp"'
```

Load [Logger and Filtered Streaming](references/simctl-commands.md#logger-and-filtered-streaming)
when defining `Logger` subsystems/categories and matching `log stream`
predicates.

## Compile-Time Simulator Detection

Use `#if canImport` for a module absent from the Simulator SDK, and
`#if targetEnvironment(simulator)` for target-specific behavior. Keep unsupported
types inside the same guard. Check runtime availability separately on devices.

```swift
#if canImport(ScreenCaptureKit)
import ScreenCaptureKit
#endif
```

Allow APNs registration on supported simulators. [Sandbox support](https://sosumi.ai/documentation/xcode-release-notes/xcode-14-release-notes)
started with iOS 16 Simulator on macOS 13 using Apple silicon or T2 Macs.
The token belongs to the simulator and host combination.

## Simulator Limitations

Use this table as the authoritative classification. A supported trigger or proxy
does not establish real-device fidelity.

| Capability | Simulator Support |
|-----------|------------------|
| APNs | Sandbox on supported hosts and runtimes. `simctl push` only injects a local payload. Verify release delivery on hardware. |
| Performance fidelity | Relative only — Simulator is not accurate for CPU/processing performance, networking speed, graphics/Metal, memory bandwidth, frame timing, memory pressure, Jetsam, shader correctness, or thermal behavior; verify performance-sensitive work on hardware |
| Metal GPU family parity | Partial — Simulator uses the host Mac GPU, not the device GPU; some shaders and limits differ |
| Camera hardware | No — use photo library injection or mock `AVCaptureSession` |
| Audio input / microphone | No general app audio input; Siri can be activated from Simulator menus |
| Secure Enclave | No — `kSecAttrTokenIDSecureEnclave` operations fail |
| App Attest (DCAppAttestService) | No — `isSupported` returns `false` |
| DockKit motor control | No — no physical accessory connection |
| Accelerometer / Gyroscope | No motion sensor support; use real devices for motion-dependent behavior |
| Barometer | No |
| NFC (Core NFC) | No |
| Bluetooth (Core Bluetooth) | No — use a real device for BLE testing |
| CarPlay | In Xcode 27.2, use Device Hub with a physical iPhone over USB. iOS Simulator cannot host this CarPlay session. |
| Face ID / Touch ID hardware | No hardware — use Features > Face ID / Touch ID menu in Simulator |
| Memory warnings, location changes, manual iCloud sync trigger | Supported through Simulator menus or `simctl`; manual sync can test app callback handling |
| Automatic iCloud propagation and conflicts | Hardware required for real accounts/devices, notification-triggered sync, background delivery, conflicts, and account/device state differences |
| Cellular network conditions | No — use Network Link Conditioner on Mac |

## Common Mistakes

### DON'T: Hardcode simulator UDIDs in scripts

UDIDs change when simulators are deleted and recreated. Hardcoded values break on other machines and CI.

```bash
# WRONG — hardcoded UDID
xcrun simctl boot "A1B2C3D4-E5F6-7890-ABCD-EF1234567890"

# CORRECT — look up by name and runtime
UDID=$(xcrun simctl list -j devices available | \
    jq -r '.devices["com.apple.CoreSimulator.SimRuntime.iOS-27-2"][] | select(.name == "iPhone 18 Pro") | .udid')
xcrun simctl boot "$UDID"

# CORRECT — use "booted" when one simulator is running
xcrun simctl install booted MyApp.app
```

### DON'T: Install or launch on a shutdown simulator

`simctl install` and `simctl launch` require a booted device. They fail silently or with an unhelpful error on a shutdown device.

```bash
# WRONG — device is not booted
xcrun simctl install <UDID> MyApp.app  # fails

# CORRECT — boot if needed and wait for readiness, then install
xcrun simctl bootstatus <UDID> -b
xcrun simctl install <UDID> MyApp.app
xcrun simctl launch <UDID> com.example.MyApp
```

### DON'T: Leave zombie simulators running in CI

Each booted simulator consumes memory and CPU. CI pipelines that create simulators without cleanup accumulate zombie devices.

```bash
set -eu
UDID=$(xcrun simctl create "CI Phone" "iPhone 18 Pro" "com.apple.CoreSimulator.SimRuntime.iOS-27-2")
cleanup_ci_phone() {
    xcrun simctl shutdown "$UDID" || true
    xcrun simctl delete "$UDID"
}
trap cleanup_ci_phone EXIT
xcrun simctl bootstatus "$UDID" -b
xcodebuild test -scheme MyApp -destination "platform=iOS Simulator,id=$UDID"
```

### Recover a stuck boot

Inspect `simctl list devices` and `simctl list runtimes` before retrying.
Wait for `bootstatus`. If startup is stuck, shut down that UDID and boot it
once. Preserve logs and app data before any erase. Prefer a new disposable
device for comparison. Load [troubleshooting](references/simctl-commands.md#troubleshooting)
for missing runtimes and failed starts.

## Review Checklist

- [ ] Simulator devices created with explicit device type and runtime identifiers
- [ ] Scripts use `booted` or parsed UDID from JSON output, not hardcoded values
- [ ] Push notification payloads tested via `simctl push` during development
- [ ] Push notification delivery verified on a real device before release
- [ ] Location simulation tested with fixed coordinates, predefined scenarios, and custom waypoints when needed
- [ ] Privacy permissions pre-granted in CI to avoid blocking dialogs
- [ ] `#if targetEnvironment(simulator)` guards around APIs unavailable in Simulator
- [ ] Status bar overrides cleared after capturing screenshots
- [ ] CI pipelines shut down and delete simulators in teardown
- [ ] Log streaming configured with subsystem/category predicates for focused debugging
- [ ] App container paths used for inspecting sandboxed data during debugging

## References

- [Running your app on simulated or physical devices](https://sosumi.ai/documentation/xcode/running-your-app-on-simulated-or-physical-devices)
- [Downloading and installing additional Xcode components](https://sosumi.ai/documentation/xcode/downloading-and-installing-additional-xcode-components)
- [Device Hub](https://sosumi.ai/documentation/xcode/device-hub)
- [Configuring the environment of a simulated device](https://sosumi.ai/documentation/xcode/configuring-the-environment-of-a-simulated-device)
- [Testing your app in CarPlay Simulator](https://sosumi.ai/documentation/carplay/testing-your-app-in-carplay-simulator)
- [Look up simctl commands, privacy service names, log filters and JSON examples](references/simctl-commands.md)
