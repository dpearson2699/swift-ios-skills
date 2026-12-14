# Local Content and Custom URL Schemes

## Contents
- When to use custom schemes
- Registering a scheme handler
- Returning responses and data
- Loading bundled content
- Cancellation behavior

## When to use custom schemes

Use `URLSchemeHandler` when the app owns the content source and needs WebKit to resolve resources under a custom scheme.

Good fits:
- bundled HTML, CSS, and JavaScript assets
- offline documentation
- app-owned rich content assembled on device

Do not use custom schemes for ordinary server-hosted pages that should just load over HTTPS.

## Registering a scheme handler

Preload local document bytes off the main actor and inject them into the handler when registering the custom scheme on `WebPage.Configuration`.

```swift
import Foundation
import WebKit

@MainActor
func makeDocsPage(documents: [String: Data]) -> WebPage {
    var configuration = WebPage.Configuration()
    if let scheme = URLScheme("docs") {
        configuration.urlSchemeHandlers[scheme] = DocsSchemeHandler(documents: documents)
    }
    return WebPage(configuration: configuration)
}
```

If WebKit already owns a scheme, `URLScheme("https")` style registration does not work. Use a genuinely custom scheme.

## Returning responses and data

A handler replies with `some AsyncSequence<URLSchemeTaskResult, any Error>` that yields a `URLResponse` followed by one or more `Data` chunks. Finish the stream with a thrown error such as `URLError` when a request URL is malformed or a document is missing.

```swift
nonisolated struct DocsSchemeHandler: URLSchemeHandler, Sendable {
    let documents: [String: Data]

    func reply(
        for request: URLRequest
    ) -> some AsyncSequence<URLSchemeTaskResult, any Error> {
        AsyncThrowingStream { continuation in
            guard let url = request.url, let slug = url.host(), !slug.isEmpty else {
                continuation.finish(throwing: URLError(.badURL))
                return
            }

            guard let data = documents[slug] else {
                continuation.finish(throwing: URLError(.fileDoesNotExist))
                return
            }

            let response = URLResponse(
                url: url,
                mimeType: "text/html",
                expectedContentLength: data.count,
                textEncodingName: "utf-8"
            )
            continuation.yield(.response(response))
            continuation.yield(.data(data))
            continuation.finish()
        }
    }
}
```

Keep MIME type and encoding aligned with the actual content you serve.

## Loading bundled content

Preload bundled HTML files off the main actor, pass the resulting dictionary into `makeDocsPage`, and load the custom URL like any other page.

```swift
@concurrent
func preloadDocs(from bundle: Bundle) async throws -> [String: Data] {
    let urls = bundle.urls(forResourcesWithExtension: "html", subdirectory: "Docs") ?? []
    var documents: [String: Data] = [:]
    for fileURL in urls {
        let slug = fileURL.deletingPathExtension().lastPathComponent
        documents[slug] = try Data(contentsOf: fileURL)
    }
    return documents
}

@MainActor
func loadWelcomePage(bundle: Bundle) async throws -> WebPage {
    let documents = try await preloadDocs(from: bundle)
    let page = makeDocsPage(documents: documents)
    if let url = URL(string: "docs://welcome") {
        for try await _ in page.load(url) {
        }
    }
    return page
}
```

This handler serves small HTML pages keyed by host. For other resources, check the path and MIME type, and stream large files on demand.

## Cancellation behavior

If WebKit no longer needs the resource, it cancels the task producing the async sequence. Treat cancellation as normal behavior when:
- the user navigates away
- the page reloads before the previous request completes
- the resource is no longer needed by the page

Do not build logic that assumes every scheme-handled request runs to completion.
