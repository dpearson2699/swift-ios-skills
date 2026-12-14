---
name: sensorkit
description: "Access research-grade sensor data for approved studies using SensorKit. Use when configuring SensorKit entitlements and Research Sensor and Usage Data authorization, or fetching study metrics like ambient light, device usage, keyboard, speech, ECG, PPG, or sleep data with iOS 27+ SRReader or iOS 26 SRSensorReader. Use core-motion or healthkit for standard app sensors."
---

# SensorKit

Choose a typed `SRDataSensor` on iOS 27+ or an `SRSensor` on iOS 26 and verify its individual availability. Use
CoreMotion for ordinary motion/activity features and HealthKit for health
records and workouts.

## Contents

- [Overview and Requirements](#overview-and-requirements)
- [Entitlements](#entitlements)
- [Info.plist Configuration](#infoplist-configuration)
- [Authorization](#authorization)
- [Available Sensors](#available-sensors)
- [SRReader and iOS 26 Compatibility](#srreader-and-ios-26-compatibility)
- [Recording and Fetching Data](#recording-and-fetching-data)
- [SRDevice](#srdevice)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Overview and Requirements

SensorKit enables research apps to record and fetch sensor data across iPhone
and Apple Watch. The framework requires:

1. **Apple-approved research study** -- submit a proposal at
   [researchandcare.org](https://www.researchandcare.org/resources/accessing-sensorkit-data/).
2. **SensorKit entitlement** -- Apple grants `com.apple.developer.sensorkit.reader.allow`
   only for approved studies.
3. **Manual provisioning profile** -- Xcode requires an explicit App ID with the
   SensorKit capability enabled.
4. **User authorization** -- the system presents a Research Sensor & Usage Data
   sheet that users approve per-sensor.
5. **Delayed retrieval** -- design fetch timing around the canonical
   [Data Holding Period](#data-holding-period).

An app can access up to 7 days of prior recorded data for an active sensor.

SensorKit can compile for Mac Catalyst, but the framework ignores calls from
Mac Catalyst apps and from compatible iPhone and iPad apps running on visionOS.

## Entitlements

Add the SensorKit reader entitlement to a `.entitlements` file. List only the
sensors Apple approved for the study. Common entitlement values include:

```xml
<key>com.apple.developer.sensorkit.reader.allow</key>
<array>
    <string>ambient-light-sensor</string>
    <string>motion-accelerometer</string>
    <string>device-usage</string>
    <string>keyboard-metrics</string>
</array>
```

Load the [Entitlement and Usage-Detail Catalog](references/sensorkit-patterns.md#entitlement-and-usage-detail-catalog)
when selecting the exact entitlement string and `NSSensorKitUsageDetail` key
for each approved sensor. Recheck specialized sensors against their individual
`SRSensor` pages.

For manual signing, set Code Signing Entitlements to the entitlements file,
Code Signing Identity to `Apple Developer`, Code Signing Style to `Manual`,
and Provisioning Profile to the explicit profile with SensorKit capability.

## Info.plist Configuration

Three keys are required:

```xml
<!-- Study purpose shown in the authorization sheet -->
<key>NSSensorKitUsageDescription</key>
<string>This study monitors activity patterns for sleep research.</string>

<!-- Link to your study's privacy policy -->
<key>NSSensorKitPrivacyPolicyURL</key>
<string>https://example.com/privacy-policy</string>

<!-- Per-sensor usage explanations -->
<key>NSSensorKitUsageDetail</key>
<dict>
    <key>SRSensorUsageMotion</key>
    <dict>
        <key>Description</key>
        <string>Measures physical activity levels during the study.</string>
        <key>Required</key>
        <true/>
    </dict>
    <key>SRSensorUsageAmbientLightSensor</key>
    <dict>
        <key>Description</key>
        <string>Records ambient light to assess sleep environment.</string>
    </dict>
</dict>
```

If `Required` is `true` and the user denies that sensor, the system warns them
that the study needs it and offers a chance to reconsider.

Use the exact usage-detail dictionary for each requested sensor. Load the
[Entitlement and Usage-Detail Catalog](references/sensorkit-patterns.md#entitlement-and-usage-detail-catalog)
when mapping sensors beyond the motion and ambient-light examples above.

## Authorization

Request user authorization for the sensors your study needs. The system presents
the Research Sensor & Usage Data sheet on first request and lets users approve
per sensor.

Request only approved sensors. A successful request does not imply a grant
for every sensor. Check each reader’s `authorizationStatus` before recording.

```swift
import SensorKit

func requestStudyAuthorization() async throws {
    if #available(iOS 27, *) {
        try await SRAuthorizationStatus.requestAuthorization(
            for: [.ambientLight, .accelerometer, .keyboardMetrics]
        )
    } else {
        try await SRSensorReader.requestAuthorization(
            sensors: [.ambientLightSensor, .accelerometer, .keyboardMetrics]
        )
    }
}
```

Observe `SRReader.authorizationStatus` on iOS 27+. If permission changes,
stop collecting data for that sensor and update the study UI. On iOS 26,
handle `sensorReader(_:didChange:)` on the retained delegate.

## Available Sensors

Load the [Sensor Catalog](references/sensorkit-patterns.md#sensor-catalog) to map
each version’s sensor name to its sample type. Request only sensors approved for the study
and recheck the selected sensor's availability and usage-detail key.

## SRReader and iOS 26 Compatibility

On iOS 27+, create one `try SRReader(sensor: .ambientLight)` per sensor.
Creation can fail, including when the hardware lacks support. Keep the
typed reader for the study. Use the [multi-sensor example](references/sensorkit-patterns.md#multi-sensor-manager)
for heterogeneous sensors and independent authorization.

On iOS 26, retain one `SRSensorReader` per `SRSensor`. Assign its delegate
before recording, discovering devices or fetching. The [delegate catalog](references/sensorkit-patterns.md#delegate-method-catalog)
lists callbacks for recording, device discovery, fetch completion and errors.
The Swift delegate API is deprecated in iOS 27.

## Recording and Fetching Data

Start an authorized reader with `try await reader.startRecording()`. Call
`try await reader.stopRecording()` when collection ends. Fetch over a closed
end time outside the holding period. Pass in `SRAbsoluteTime.current()`
from the caller. A direct cast of wall-clock seconds uses the wrong epoch.

```swift
@available(iOS 27, *)
func fetchAmbientLight(
    using reader: SRReader<SRAmbientLightSensor>,
    now: SRAbsoluteTime,
    consume: (SRAmbientLightSample, SRAbsoluteTime, SRDevice) throws -> Void
) async throws {
    for device in try await reader.devices {
        let request = SRFetchRequest()
        request.device = device
        request.from = SRAbsoluteTime(now.rawValue - 3 * 86_400)
        request.to = SRAbsoluteTime(now.rawValue - 86_400)
        for try await response in reader.samples(matching: request) {
            try Task.checkCancellation()
            try consume(response.sample.get(), response.timestamp, device)
        }
    }
}
```

The sequence can throw and each `response.sample` is itself a `Result`.
This example stops on a bad sample. For partial imports, record that failure
before advancing the cursor. Reconcile [deletion records](references/sensorkit-patterns.md#deletion-records)
for the same sensor, time range and device. On iOS 26, `fetch(_:)` delivers
`SRFetchResult<AnyObject>`. Cast to the exact sample type, including arrays
for recorded motion, ECG and PPG.

### Data Holding Period

SensorKit imposes a **24-hour holding period** on newly recorded data. Fetch
requests whose time range overlaps this period return no results. Design data
collection workflows around this delay.

## SRDevice

A participant may have multiple devices. On iOS 27+, enumerate
`try await reader.devices` and keep `response.sourceDevice` when provided.
On iOS 26, use `fetchDevices()` and handle both `sensorReader(_:didFetch:)`
and `sensorReader(_:fetchDevicesDidFailWithError:)`. Set `request.device`
explicitly for Watch data. The default is `SRDevice.current`.

## Common Mistakes

### DON'T: Attempt to use SensorKit without the entitlement

Obtain Apple's study approval, the sensor-specific entitlement values, and a
matching manual provisioning profile before constructing production readers.

### DON'T: Expect immediate data access

Apply the [Data Holding Period](#data-holding-period); a fetch overlapping the
hold is not proof that recording failed.

### Losing per-sample errors

Handle a failed `response.sample` independently of the sequence ending.
On iOS 26, keep the delegate alive through completion or failure.

### DON'T: Skip per-sensor Info.plist usage detail

Add the exact [Info.plist Configuration](#infoplist-configuration) usage-detail
entry for every requested sensor.

### DON'T: Ignore SRError codes

Distinguish at least `.invalidEntitlement`, `.noAuthorization`,
`.dataInaccessible`, `.fetchRequestInvalid`, `.promptDeclined`, and unknown
future codes. Load the [Full Delegate Implementation](references/sensorkit-patterns.md#full-delegate-implementation)
for the complete switch and callback wiring.

## Review Checklist

- [ ] Apple-approved research study in place before development
- [ ] `com.apple.developer.sensorkit.reader.allow` entitlement lists only needed sensors
- [ ] Manual provisioning profile with explicit App ID and SensorKit capability
- [ ] `NSSensorKitUsageDescription` in Info.plist with clear study purpose
- [ ] `NSSensorKitPrivacyPolicyURL` in Info.plist with valid privacy policy URL
- [ ] `NSSensorKitUsageDetail` entries for every requested sensor
- [ ] `Required` key set appropriately for essential vs. optional sensors
- [ ] Authorization requested before recording, status checked before fetching
- [ ] iOS 27 uses typed readers and handles both sequence and sample errors
- [ ] Fetch request time ranges account for 24-hour data holding period
- [ ] Device discovery and deletion records use the same sensor as the fetch
- [ ] `stopRecording()` called when data collection is complete
- [ ] iOS 26 assigns the delegate before recording and returns `true` from `didFetchResult` to continue, `false` to stop

## References

- Extended patterns (delegate wiring, multi-sensor manager, sample type details): [references/sensorkit-patterns.md](references/sensorkit-patterns.md)
- [SensorKit framework](https://sosumi.ai/documentation/sensorkit)
- [SRReader](https://sosumi.ai/documentation/sensorkit/srreader)
- [SRDataSensor](https://sosumi.ai/documentation/sensorkit/srdatasensor)
- [SRSensorReader](https://sosumi.ai/documentation/sensorkit/srsensorreader)
- [SRSensor](https://sosumi.ai/documentation/sensorkit/srsensor)
- [SRDevice](https://sosumi.ai/documentation/sensorkit/srdevice)
- [SRFetchRequest](https://sosumi.ai/documentation/sensorkit/srfetchrequest)
- [Configuring your project for sensor reading](https://sosumi.ai/documentation/sensorkit/configuring-your-project-for-sensor-reading)
- [com.apple.developer.sensorkit.reader.allow](https://sosumi.ai/documentation/bundleresources/entitlements/com.apple.developer.sensorkit.reader.allow)
