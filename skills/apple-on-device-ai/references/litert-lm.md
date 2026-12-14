# LiteRT-LM Reference

Use Google's open-source LiteRT-LM runtime for an iPhone, iPad or Mac app
that needs a specific `.litertlm` model. Choose a build supported by both
platforms if you share the model with Android. Some files target one device
or accelerator.

## Contents

- [Add the Package](#add-the-package)
- [Load a Model and Stream a Reply](#load-a-model-and-stream-a-reply)
- [Stop and Unload](#stop-and-unload)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)

## Add the Package

Add `https://github.com/google-ai-edge/LiteRT-LM.git` with Swift Package Manager.
Pin [version 0.19.1](https://github.com/google-ai-edge/LiteRT-LM/blob/v0.19.1/Package.swift)
and link `LiteRTLM` (iOS 15+, macOS 12+). Use this direct Swift API on
iOS 26 and 27. The separate
`LiteRTLMFoundationModels` product in this release references
[`Transcript.CustomSegment`](https://github.com/google-ai-edge/LiteRT-LM/blob/v0.19.1/swift/apple_fm/LiteRTSegments.swift#L42),
which the iOS 27.2 SDK lacks.

For Git LFS checkout errors, use the
[upstream resolution command](https://github.com/google-ai-edge/LiteRT-LM/tree/v0.19.1/samples/ios_and_mac)
with your project name. SwiftPM downloads the Apple frameworks separately.
If Git invokes an LFS filter, it still needs `git-lfs` on the build tool's `PATH`.

```sh
GIT_LFS_SKIP_SMUDGE=1 xcodebuild -resolvePackageDependencies -project YourApp.xcodeproj
```

Prebuilt examples include [Gemma 4 E2B](https://huggingface.co/litert-community/gemma-4-E2B-it-litert-lm)
and [E4B](https://huggingface.co/litert-community/gemma-4-E4B-it-litert-lm).
Check access, licensing, disk space and the exact artifact before downloading.
Verify its digest against trusted metadata before opening it. Keep weights
in app-managed storage and pass a writable cache directory separately.

## Load a Model and Stream a Reply

Use one owner per conversation. Pass `.cpu()` or `.gpu` based on device
measurements. Budget for cold initialization, cached files and the active
context. The actor guards loading and the entire reply, including time spent
waiting for the UI to consume each chunk. This example uses
[`Mutex`](https://sosumi.ai/documentation/synchronization/mutex) to share
the stop flag with the cancellation handler.

```swift
import LiteRTLM
import Synchronization

@available(iOS 18.0, macOS 15.0, *)
actor LocalModel {
    enum ModelError: Error { case busy, alreadyLoaded, notLoaded, invalidTokenLimit }
    private var engine: Engine?
    private var conversation: Conversation?
    private var canReuseConversation = false
    private var busy = false

    func load(modelPath: String, cacheDir: String, backend: Backend) async throws {
        guard !busy else { throw ModelError.busy }
        guard engine == nil else { throw ModelError.alreadyLoaded }
        try Task.checkCancellation()
        busy = true
        defer { busy = false }

        let config = try EngineConfig(modelPath: modelPath, backend: backend, cacheDir: cacheDir)
        let engine = Engine(engineConfig: config)
        try await engine.initialize()
        try Task.checkCancellation()
        self.engine = engine
    }

    func reply(
        to prompt: String,
        maxOutputTokens: Int,
        emit: @escaping @Sendable (String) async -> Void
    ) async throws {
        guard !busy else { throw ModelError.busy }
        guard let engine else { throw ModelError.notLoaded }
        guard maxOutputTokens > 0, Int32(exactly: maxOutputTokens) != nil else {
            throw ModelError.invalidTokenLimit
        }
        try Task.checkCancellation()
        busy = true
        defer { busy = false }

        let current: Conversation
        if let conversation, canReuseConversation {
            current = conversation
        } else {
            conversation = nil
            current = try await engine.createConversation()
            conversation = current
        }
        try Task.checkCancellation()
        canReuseConversation = false
        let stream = current.sendMessageStream(Message(prompt), maxOutputTokens: maxOutputTokens)
        let stopped = Mutex(false)
        let reader = Task {
            for try await chunk in stream {
                let text = chunk.toString
                if !text.isEmpty && !stopped.withLock({ $0 }) {
                    await emit(text)
                }
            }
        }
        try await withTaskCancellationHandler {
            try await reader.value
        } onCancel: {
            stopped.withLock { $0 = true }
            try? current.cancel()
        }
        try Task.checkCancellation()
        canReuseConversation = true
    }

    func unload() throws {
        guard !busy else { throw ModelError.busy }
        canReuseConversation = false
        conversation = nil
        engine = nil
    }
}
```

## Stop and Unload

Retain the task calling `reply`. On Stop or dismissal, mark the turn inactive
in the UI before calling `cancel()`. The reader skips buffered text once it
sees the stop flag. Check the active turn ID in the UI before applying an
update already in flight.

Await the task's `result` before retrying or calling `try await model.unload()`.
Restore UI state on both native errors and Swift cancellation.

The engine can keep decoding after a Swift consumer stops iterating. The
cancellation handler requests a native stop. Even if that request fails,
the separate reader drains the stream. The [native callback](https://github.com/google-ai-edge/LiteRT-LM/blob/v0.19.1/swift/Conversation.swift#L871-L878)
finishes the Swift stream before releasing its reference. The actor retains
an interrupted conversation until it replaces it on retry or releases it on unload.

## Common Mistakes

1. Returning a live stream from the actor lets another request enter before
   decoding ends. Consume it inside `reply`.
2. Loading a new engine over a live conversation can keep the old weights
   in memory. Unload first.
3. Reusing conversation history across users can expose private prompts.
   Finish the turn and call `unload()` when the account changes.

## Review Checklist

- [ ] Pin the package and verify the model artifact on each target platform.
- [ ] Test missing and truncated downloads, overlapping prompts and cancellation.
- [ ] Confirm that stopping, retrying, unloading and reloading work on a physical device.
