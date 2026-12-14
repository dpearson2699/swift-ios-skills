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

If checkout reports `Git LFS is not installed`, make `git-lfs` available on
the build tool's `PATH` and resolve packages again. See the
[upstream Swift setup](https://github.com/google-ai-edge/LiteRT-LM/tree/v0.19.1/samples/ios_and_mac).

Prebuilt examples include [Gemma 4 E2B](https://huggingface.co/litert-community/gemma-4-E2B-it-litert-lm)
and [E4B](https://huggingface.co/litert-community/gemma-4-E4B-it-litert-lm).
Check access, licensing, disk space and the exact artifact before downloading.
Verify its digest against trusted metadata before opening it. Keep weights
in app-managed storage and pass a writable cache directory separately.

## Load a Model and Stream a Reply

Use one owner per conversation. Pass `.cpu()` or `.gpu` based on device
measurements. Budget for cold initialization, cached files and the active
context. The actor guards loading and the entire reply, including time spent
waiting for the UI to consume each chunk.

```swift
import LiteRTLM

actor LocalModel {
    enum ModelError: Error { case busy, alreadyLoaded, notLoaded, invalidTokenLimit }
    private var engine: Engine?
    private var conversation: Conversation?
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
        if let conversation {
            current = conversation
        } else {
            current = try await engine.createConversation()
            conversation = current
        }
        try Task.checkCancellation()
        let stream = current.sendMessageStream(Message(prompt), maxOutputTokens: maxOutputTokens)
        let reader = Task {
            for try await chunk in stream {
                await emit(chunk.toString)
            }
        }
        do {
            try await withTaskCancellationHandler {
                try await reader.value
            } onCancel: {
                try? current.cancel()
            }
            try Task.checkCancellation()
        } catch {
            conversation = nil
            throw error
        }
    }

    func unload() throws {
        guard !busy else { throw ModelError.busy }
        conversation = nil
        engine = nil
    }
}
```

## Stop and Unload

Retain the task calling `reply`. Use its `cancel()` for Stop and await its
`result` before retrying or calling `try await model.unload()`. Restore UI
state on both native errors and Swift cancellation. Ignore late chunks if
the view has gone away.

The [native stream](https://github.com/google-ai-edge/LiteRT-LM/blob/v0.19.1/swift/Conversation.swift)
can keep decoding after a Swift consumer stops iterating. The cancellation
handler requests a native stop. Even if that request fails, the separate
reader drains the stream before the actor releases the conversation.
After an interrupted stream, the next reply starts a new conversation.

## Common Mistakes

1. Returning a live stream from the actor lets another request enter before
   decoding ends. Consume it inside `reply`.
2. Loading a new engine over a live conversation can keep the old weights
   in memory. Unload first.
3. Reusing conversation history across users can expose private prompts.
   Finish the turn and discard the conversation at the account boundary.

## Review Checklist

- [ ] Pin the package and verify the model artifact on each target platform.
- [ ] Test missing and truncated downloads, overlapping prompts and cancellation.
- [ ] Confirm that stopping, retrying, unloading and reloading work on a physical device.
