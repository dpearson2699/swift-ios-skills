# SpeechAnalyzer Patterns

Use this reference when implementing iOS 26+ speech-to-text with
`SpeechAnalyzer`, `SpeechTranscriber`, `DictationTranscriber`, `SpeechDetector`,
or `AssetInventory`.

## Contents

- [Choosing Modules](#choosing-modules)
- [Preparing Assets](#preparing-assets)
- [Transcribing Files](#transcribing-files)
- [Live Audio](#live-audio)
- [Handling Results](#handling-results)
- [Finishing Sessions](#finishing-sessions)
- [References](#references)

## Choosing Modules

Prefer `SpeechTranscriber` for the newer general-purpose on-device model.
Before building UI around it, check both device and locale support:

```swift
guard SpeechTranscriber.isAvailable,
      let locale = await SpeechTranscriber.supportedLocale(equivalentTo: Locale.current)
else {
    // Disable the feature or try DictationTranscriber for compatible devices/locales.
    return
}
```

Use documented presets only:

- `.transcription` for basic accurate transcription.
- `.transcriptionWithAlternatives` for editing suggestions.
- `.timeIndexedTranscriptionWithAlternatives` for audio-time metadata plus alternatives.
- `.progressiveTranscription` for low-latency live UI updates.
- `.timeIndexedProgressiveTranscription` for live UI updates with time ranges.

Use `DictationTranscriber` when `SpeechTranscriber` is unavailable and the app
can accept dictation-model behavior. Add `SpeechDetector` only with a
transcriber module, and only when voice activity detection is worth the risk of
dropping speech-like audio.

## Preparing Assets

`SpeechAnalyzer` modules require model assets. The system installs and shares
them outside the app bundle, but the app must request installation for the
module configuration it plans to use.

```swift
let transcriber = SpeechTranscriber(locale: locale, preset: .transcription)

if let request = try await AssetInventory.assetInstallationRequest(
    supporting: [transcriber]
) {
    try await request.downloadAndInstall()
}
```

For language pickers, use `installedLocales`, `supportedLocales`, and
`AssetInventory.status(forModules:)` to distinguish installed, downloadable,
and unsupported choices. The app has a limited number of locale reservations;
release unused reservations with `AssetInventory.release(reservedLocale:)`.

## Transcribing Files

Read the first audio track with the iOS 27 asset provider. To select another track use `provider(from:track:compatibleWith:)`. Use `AVAudioFile` on iOS 26. This example uses the final-only transcription preset.

```swift
import AVFoundation
import Speech

enum TranscriptionError: Error { case unsupportedLocale }

func transcribeFile(at url: URL, locale: Locale) async throws -> AttributedString {
    guard SpeechTranscriber.isAvailable,
          let supportedLocale = await SpeechTranscriber.supportedLocale(equivalentTo: locale) else {
        throw TranscriptionError.unsupportedLocale
    }

    let transcriber = SpeechTranscriber(
        locale: supportedLocale,
        preset: .transcription
    )

    if let request = try await AssetInventory.assetInstallationRequest(
        supporting: [transcriber]
    ) {
        try await request.downloadAndInstall()
    }

    let analyzer = SpeechAnalyzer(modules: [transcriber])
    async let transcript = transcriber.results.reduce(into: AttributedString()) {
        text, result in
        text.append(result.text)
    }

    do {
        let lastSampleTime: CMTime?
        if #available(iOS 27, *) {
            let provider = try await AssetInputSequenceProvider.provider(
                from: AVURLAsset(url: url), compatibleWith: [transcriber]
            )
            lastSampleTime = try await analyzer.analyzeSequence(provider.analyzerInputs)
        } else {
            let file = try AVAudioFile(forReading: url)
            lastSampleTime = try await analyzer.analyzeSequence(from: file)
        }
        if let lastSampleTime {
            try await analyzer.finalizeAndFinish(through: lastSampleTime)
        } else {
            await analyzer.cancelAndFinishNow()
        }
        return try await transcript
    } catch {
        await analyzer.cancelAndFinishNow()
        throw error
    }
}
```

## Live Audio

On iOS 27+, authorize the microphone first. Create the provider for the
selected capture device and the same modules as the analyzer. Start a
separate task to read `transcriber.results` before sending audio.

```swift
@available(iOS 27, *)
nonisolated func prepareCapture(
    device: sending AVCaptureDevice,
    transcriber: SpeechTranscriber,
    analyzer: SpeechAnalyzer
) async throws -> CaptureInputSequenceProvider {
    let provider = try await CaptureInputSequenceProvider.providerWithSession(
        from: device, compatibleWith: [transcriber]
    )
    try await analyzer.start(inputSequence: provider.analyzerInputs)
    return provider
}
```

Manage `provider.captureSession` on a serial, non-main executor. Call
`startRunning()` to begin capture and `stopRunning()` to stop it.
The provider configures the default audio session on iOS. To keep an
existing session use `provider(from:in:compatibleWith:)`. Stopping capture
alone need not end the input sequence. Release the output, session and
provider before waiting for end-of-input, or finalize at a known audio time.

For an existing engine on iOS 27+, create `try await AnalyzerInputConverter.converter(compatibleWith: [transcriber])`.
Yield every element returned by `try converter.convert(buffer, at: audioTime)`
and then by `try converter.flush()` before finishing the input stream.

On iOS 26, get `await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber])`.
Handle a missing format. Convert microphone buffers with `AVAudioConverter`,
yield `AnalyzerInput(buffer: convertedBuffer)` into an `AsyncStream`,
and explicitly finish the analyzer once input ends.

## Handling Results

`SpeechTranscriber.Result.text` is an `AttributedString`. Time-indexed presets
include audio time range attributes that can drive playback highlighting.

When using progressive presets, volatile results may be replaced by later final
results. Keep volatile display state separate so the UI does not duplicate text.

```swift
for try await result in transcriber.results {
    if result.isFinal {
        volatileTranscript = AttributedString()
        finalizedTranscript.append(result.text)
    } else {
        volatileTranscript = result.text
    }
}
```

## Finishing Sessions

The analyzer can only analyze one input sequence at a time. Ending your stream
does not finish the analyzer session; call a finish or cancel method.

Use:

- `finalizeAndFinish(through:)` after `analyzeSequence(_:)` returns a final sample time.
- `finalizeAndFinishThroughEndOfInput()` after autonomous `start(inputSequence:)`.
- `cancelAndFinishNow()` for immediate cancellation.

After the session finishes, result streams terminate and most analyzer methods
no longer accept new work. Create a new analyzer for a new finished session.

## References

- [SpeechAnalyzer](https://sosumi.ai/documentation/speech/speechanalyzer)
- [SpeechTranscriber](https://sosumi.ai/documentation/speech/speechtranscriber)
- [SpeechTranscriber.Preset](https://sosumi.ai/documentation/speech/speechtranscriber/preset)
- [DictationTranscriber](https://sosumi.ai/documentation/speech/dictationtranscriber)
- [SpeechDetector](https://sosumi.ai/documentation/speech/speechdetector)
- [AssetInventory](https://sosumi.ai/documentation/speech/assetinventory)
- [WWDC25: Bring advanced speech-to-text to your app with SpeechAnalyzer](https://sosumi.ai/videos/play/wwdc2025/277)
