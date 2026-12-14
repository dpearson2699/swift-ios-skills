# Media Accessibility

Accessibility patterns for audio and video content using AVFoundation.

## Contents

- [Closed Captions and Subtitles](#closed-captions-and-subtitles)
- [SwiftUI VideoPlayer](#swiftui-videoplayer)
- [Custom Player Controls](#custom-player-controls)

## Closed Captions and Subtitles

### AVMediaCharacteristic Tags

AVFoundation uses media characteristics to identify accessibility tracks:

Docs: [AVMediaCharacteristic](https://sosumi.ai/documentation/avfoundation/avmediacharacteristic)

| Characteristic | Purpose |
| -------------- | ------- |
| `.transcribesSpokenDialogForAccessibility` | Captions/SDH — transcribes dialog for deaf or hard of hearing users |
| `.describesMusicAndSoundForAccessibility` | Captions that include descriptions of music and sound effects |
| `.describesVideoForAccessibility` | Audio descriptions — narrates visual content for blind or low-vision users |
| `.easyToRead` | Simplified captions for cognitive accessibility |
| `.containsOnlyForcedSubtitles` | Subtitles that display only when content differs from the device language |
| `.languageTranslation` | Subtitles providing a language translation |

### Selecting Accessible Media

For a custom track picker, load each group asynchronously and filter by media characteristics. Keep the selected language and the person’s choice of track. The same player item must own both groups.

```swift
import AVFoundation

func accessibleOptions(
    for asset: AVURLAsset,
    type: AVMediaCharacteristic,
    matching characteristic: AVMediaCharacteristic
) async throws -> [AVMediaSelectionOption] {
    guard let group = try await asset.loadMediaSelectionGroup(for: type) else {
        return []
    }
    return AVMediaSelectionGroup.mediaSelectionOptions(
        from: group.options, withMediaCharacteristics: [characteristic]
    )
}
```

Use `.legible` with `.transcribesSpokenDialogForAccessibility` for captions. Use `.audible` with `.describesVideoForAccessibility` for audio descriptions. When the user selects a track, pass the option and the corresponding group to `playerItem.select(_:in:)`.

### System Accessibility Settings

AVPlayer automatically selects captioned/described tracks when the user
enables these in Settings → Accessibility → Subtitles & Captioning. You don't
need manual selection unless providing a custom media selection UI.

Check user preferences:

```swift
import MediaAccessibility

let captioningEnabled = MACaptionAppearanceIsDisplayedAutomatically(.user)
```

## SwiftUI VideoPlayer

SwiftUI's `VideoPlayer` inherits AVPlayer's automatic accessibility track
selection:

```swift
import AVKit
import SwiftUI

struct AccessibleVideoView: View {
    let player: AVPlayer

    var body: some View {
        VideoPlayer(player: player)
            .accessibilityLabel("Training video")
            .accessibilityHint("Double-tap to play or pause")
    }
}
```

## Custom Player Controls

When building custom video controls, ensure:

- Play/pause, seek, and volume controls are all focusable and labeled
- Current time and duration are announced on focus changes
- Captions toggle is available and labeled
- Progress slider uses `accessibilityValue` to announce time position
- Controls remain visible/accessible when captions overlay is active

```swift
Button(action: toggleCaptions) {
    Image(systemName: captionsEnabled ? "captions.bubble.fill" : "captions.bubble")
}
.accessibilityLabel(captionsEnabled ? "Captions on" : "Captions off")
.accessibilityHint("Toggles closed captions")
```
