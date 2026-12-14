---
name: swiftui-patterns
description: "Structure SwiftUI views and view state. Use when deciding who owns @Observable, @State, @Bindable or @Environment data, decomposing views and modifiers, loading data with .task, isolating previews, or adopting SwiftUI documents and clipboard actions. For routing use swiftui-navigation. For lists and forms use swiftui-layout-components."
---

# SwiftUI Patterns

Start with view identity, state ownership and composition. Preserve the host app’s architecture and deployment target. The examples use Swift 6.4 and cover iOS 26 and 27.

## Contents

- [Architecture: Model-View (MV) Pattern](#architecture-model-view-mv-pattern)
- [Workflow](#workflow)
- [State Management](#state-management)
- [View Ordering Convention](#view-ordering-convention)
- [View Composition](#view-composition)
- [Environment](#environment)
- [Async Data Loading](#async-data-loading)
- [iOS 26+ and iOS 27+ APIs](#ios-26-and-ios-27-apis)
- [Performance Guidelines](#performance-guidelines)
- [HIG Alignment](#hig-alignment)
- [Writing Tools (iOS 18+)](#writing-tools-ios-18)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

**Scope boundary:** This skill covers architecture, state ownership, composition, environment wiring, async loading, and related SwiftUI app structure patterns. Detailed navigation patterns are covered in the `swiftui-navigation` skill, including `NavigationStack`, `NavigationSplitView`, sheets, tabs, and deep-linking patterns. Detailed layout, container, and component patterns are covered in the `swiftui-layout-components` skill, including stacks, grids, lists, scroll view patterns, forms, controls, search UI with `.searchable`, overlays, and related layout components. Detailed animation choreography is covered in `swiftui-animation`. Liquid Glass adoption, custom glass controls, scroll edge effects, `.scrollEdgeEffectStyle`, and `.backgroundExtensionEffect` are covered in `swiftui-liquid-glass`.

## Workflow

1. Record the current state ownership, actions, side effects, navigation, and lifecycle behavior.
2. Choose the smallest MV/state/composition change that preserves that contract.
3. Build after each structural step; fix compiler and isolation errors before continuing.
4. Render deterministic previews for loaded, loading, empty, and error states as applicable, including required environment dependencies.
5. Exercise important interactions and side effects. If behavior changes, restore the fixture, fix the smallest boundary, and rerun the same build, preview, and interaction checks.

Load [Behavior-Preserving View Refactoring](references/view-refactoring.md) for restructuring existing views and [Isolated Preview Construction](references/preview-isolation.md) for fixture and dependency patterns.

## Architecture: Model-View (MV) Pattern

Keep transient UI state in the view. Inject shared models and services through
the environment or initializer. Put reusable validation, persistence and loading
policy in testable models or services. Preserve an existing view model when it
owns meaningful behavior. Split a large body along independent UI boundaries.

Use the [feed and dependency examples](references/architecture-patterns.md#mv-pattern-in-practice)
when deciding how to connect a view to a service or where to store loading state.

## State Management

### `@Observable` Ownership Rules

**Important:** Isolate UI-bound `@Observable` stores and view models on `@MainActor` when SwiftUI views own them, mutate them, or bind to their properties. Observation tracks changes; it does not make shared mutable state thread-safe. Domain models that do not touch UI state can use their own isolation strategy.

| Wrapper | When to Use |
|---------|-------------|
| `@State` | View owns the object or value. Creates and manages lifecycle. |
| `let` | View receives an `@Observable` object. Read-only observation -- no wrapper needed. |
| `@Bindable` | View receives an `@Observable` object and needs two-way bindings (`$property`). |
| `@Environment(Type.self)` | Access shared `@Observable` object from environment. |
| `@State` (value types) | View-local simple state: toggles, counters, text field values. Always `private`. |
| `@Binding` | Two-way connection to parent's `@State` or `@Bindable` property. |

### Ownership Pattern

```swift
// UI-bound @Observable store -- main-actor isolated
@MainActor
@Observable final class ItemStore {
    var title = ""
    var items: [Item] = []
}

// View that OWNS the model
struct ParentView: View {
    @State private var viewModel = ItemStore()

    var body: some View {
        ChildView(store: viewModel)
            .environment(viewModel)
    }
}

// View that READS (no wrapper needed for @Observable)
struct ChildView: View {
    let store: ItemStore

    var body: some View { Text(store.title) }
}

// View that BINDS (needs two-way access)
struct EditView: View {
    @Bindable var store: ItemStore

    var body: some View {
        TextField("Title", text: $store.title)
    }
}

// View that reads from ENVIRONMENT
struct DeepView: View {
    @Environment(ItemStore.self) private var store

    var body: some View {
        @Bindable var s = store
        TextField("Title", text: $s.title)
    }
}
```

Track the properties a view reads in `body`. A change to an unread property
won’t invalidate that view through Observation. Other dependencies can still
trigger an update.

### `@State` Macro (Xcode 27+)

Xcode 27 implements [`@State`](https://sosumi.ai/documentation/swiftui/state())
as a macro. An inline default like `ItemStore()` initializes once for that
view identity, including when deploying to iOS 17+. Replacing the identity
creates new state. Older compilers can evaluate the expression each time the
view value is constructed. See [the initialization trace](https://fatbobman.com/en/posts/lazy-initialization-state-in-swiftui/)
when diagnosing repeated work.

- If `init` supplies the initial value, declare `@State private var store: ItemStore`
  without an inline default. Combining both can discard the assignment or fail to compile.
- An initializer in an extension can lose access to the synthesized private
  memberwise initializer. Assign stored members explicitly.
- Add type annotations if inference fails and avoid stacking wrappers on the macro.

### Legacy ObservableObject

For an existing `ObservableObject` keep its wrappers until migrating the model to `@Observable`. Then use `@State` for ownership, `let` for observed inputs and typed `@Environment` for shared objects.

## View Ordering Convention

Order members top to bottom: 1) `@Environment` 2) `let` properties 3) `@State` / stored properties 4) computed `var` 5) `init` 6) `body` 7) view builders / helpers 8) async functions

## View Composition

### Extract Subviews

Break views into focused subviews. Each should have a single responsibility.
When restructuring an existing view, load [Behavior-Preserving View Refactoring](references/view-refactoring.md)
for action/side-effect boundaries and build/preview proof.

```swift
var body: some View {
    VStack {
        HeaderSection(title: title, isPinned: isPinned)
        DetailsSection(details: details)
        ActionsSection(onSave: onSave, onCancel: onCancel)
    }
}
```

### Computed View Properties

Keep computed `some View` properties for small, stateless fragments. Extract a section into a dedicated `View` type when it has any of these signals:

- meaningful branching or substantial layout
- its own state or async lifecycle
- narrower Observation dependencies than the parent
- a useful independent preview
- enough complexity to obscure the parent's data flow

When narrowing dependencies, pass only the values, bindings, and actions the child needs. If they form a large but cohesive interface, pass a feature-scoped `@Observable` model. Observation limits invalidation to properties the child reads, but an app-wide store still creates a broad interface; reserve it for children that genuinely need that cohesive state.

Reuse is a useful outcome, not a prerequisite for decomposition.

Extensions and `// MARK: -` organize a large file; they do not create view boundaries or replace extraction.

### ViewBuilder and ContentBuilder Functions

For conditional logic that does not warrant a separate struct:

```swift
@ViewBuilder
private func statusBadge(for status: Status) -> some View {
    switch status {
    case .active: Text("Active").foregroundStyle(.green)
    case .inactive: Text("Inactive").foregroundStyle(.secondary)
    }
}
```

In Xcode 27, [`ContentBuilder`](https://sosumi.ai/documentation/swiftui/contentbuilder)
aliases `ViewBuilder`. [`TupleContent`](https://sosumi.ai/documentation/swiftui/tuplecontent)
and its `View` conformance date to iOS 26. The general `buildBlock` overload
that returns it and its `ToolbarContent` and `Commands` conformances require
iOS 27. If relaxed constraints make an overload
ambiguous, try `.overlay { Color.blue.opacity(0.2) }` or `Group { EmptyView() }`.
See [builder diagnostics](https://fatbobman.com/en/posts/contentbuilder-explained/)
for examples involving MapKit.

### Custom View Modifiers

Extract repeated styling into `ViewModifier`:

```swift
struct CardStyle: ViewModifier {
    func body(content: Content) -> some View {
        content
            .padding()
            .background(.background)
            .clipShape(.rect(cornerRadius: 12))
            .shadow(radius: 2)
    }
}
extension View { func cardStyle() -> some View { modifier(CardStyle()) } }
```

### Stable View Tree

Avoid top-level conditional view swapping. Prefer a single stable base view with conditions inside sections or modifiers.

When extracted views need independent state coverage, deterministic fixtures, or environment setup, load [Isolated Preview Construction](references/preview-isolation.md).

## Environment

### Custom Environment Values

Use `@Entry` for custom environment values and actions. It generates the entry boilerplate for `EnvironmentValues`.

```swift
extension EnvironmentValues {
    @Entry var theme: Theme = .default
    @Entry var refreshFeed: @Sendable () async -> Void = {}
}

// Usage
.environment(\.theme, customTheme)
.environment(\.refreshFeed) { await feedStore.refresh() }

@Environment(\.theme) private var theme
@Environment(\.refreshFeed) private var refreshFeed
```

For iOS 17-compatible code or older compatibility shims, use manual `EnvironmentKey` types instead. In Xcode 27+, `@Entry` warns if a default value stores a class instance or closure, so prefer value-type defaults or optional entries injected at the scene/root level.

### Common Built-in Environment Values

```swift
@Environment(\.dismiss) var dismiss
@Environment(\.colorScheme) var colorScheme
@Environment(\.dynamicTypeSize) var dynamicTypeSize
@Environment(\.horizontalSizeClass) var sizeClass
@Environment(\.isSearching) var isSearching
@Environment(\.openURL) var openURL
@Environment(\.modelContext) var modelContext
```

## Async Data Loading

Use `.task` for work tied to a view’s lifetime. SwiftUI requests cancellation
on disappearance. Check cancellation before publishing a late response.

```swift
struct ItemListView: View {
    @State private var store = ItemStore()

    var body: some View {
        List(store.items) { item in
            ItemRow(item: item)
        }
        .task { await store.load() }
        .refreshable { await store.refresh() }
    }
}
```

Use `.task(id:)` to re-run when a dependency changes:

```swift
.task(id: searchText) {
    guard !searchText.isEmpty else { return }
    await search(query: searchText)
}
```

Use `Task` to bridge a synchronous action such as a button tap. Decide who cancels that task if the user leaves.

Use `swift-concurrency` for cancellation handlers, debounce and clocks, `AsyncSequence`, or actor isolation.

## iOS 26+ and iOS 27+ APIs

For iOS 26+ rich text use `TextEditor(text: Binding<AttributedString>)`.
Route glass and scroll-edge effects to `swiftui-liquid-glass` and animation
to `swiftui-animation`.

- Use `.copyable`, `.cuttable` and `.pasteDestination(for:action:validator:)`
  on iOS, iPadOS and Mac Catalyst 27+ or macOS 13+. Use `UIPasteboard` for
  custom commands on iOS 26. See [drag, drop and sharing](references/platform-and-sharing.md).
- On iOS 27+, `AsyncImage` honors HTTP cache policy. Pass a `URLRequest`
  or use `.asyncImageURLSession(_:)` to control downloads.
- On iOS 27+, adopt URL-backed `Document` for new read/write apps. Choose
  `ReadableDocument` or `WritableDocument` for one-way access. Preserve
  `FileDocument` or `ReferenceFileDocument` for iOS 26 compatibility.
- For the iOS 27+ status bar, target `.statusBar` with `.toolbarColorScheme`
  or `.toolbarVisibility`.

## Performance Guidelines

- **Lazy stacks/grids:** Use `LazyVStack`, `LazyHStack`, `LazyVGrid`, `LazyHGrid` for large collections. Regular stacks render all children immediately.
- **Stable IDs:** All items in `List`/`ForEach` must conform to `Identifiable` with stable IDs. Never use array indices.
- **Avoid body recomputation:** Move filtering and sorting to computed properties or the model, not inline in `body`.
- **Equatable views:** For complex views that re-render unnecessarily, conform to `Equatable`.

## HIG Alignment

Follow Apple Human Interface Guidelines for layout, typography, color, and accessibility. Key rules:

- Use semantic colors (`Color.primary`, `.secondary`, `Color(uiColor: .systemBackground)`) for automatic light/dark mode
- Use system font styles (`.title`, `.headline`, `.body`, `.caption`) for Dynamic Type support
- Use `ContentUnavailableView` for empty and error states
- Omit `spacing:` on stacks unless a specific value is required — `nil` (the default) uses platform-appropriate adaptive spacing
- Support adaptive layouts using available space (`containerRelativeFrame`, `.adaptive` grids, `ViewThatFits`, or measured geometry) alongside `horizontalSizeClass`, because on iOS 27+ resizable iPhone and iPad windows `horizontalSizeClass` expresses coarse host trait semantics instead of raw window width ([From Size Class to Available Space](https://fatbobman.com/en/posts/from-size-class-to-available-space/)).
- Provide VoiceOver labels (`.accessibilityLabel`) and support Dynamic Type accessibility sizes by switching layout orientation

See [references/design-polish.md](references/design-polish.md) for HIG, theming, haptics, focus, transitions, and loading patterns.

## Writing Tools (iOS 18+)

Control the Apple Intelligence Writing Tools experience on text views with `.writingToolsBehavior(_:)`.

| Level | Effect | When to use |
|-------|--------|-------------|
| `.complete` | Full inline rewriting (proofread, rewrite, transform) | Notes, email, documents |
| `.limited` | Reduced overlay-panel experience | Code editors, validated forms |
| `.disabled` | Writing Tools hidden entirely | Passwords, search bars |
| `.automatic` | System chooses based on context (default) | Most views |

```swift
TextEditor(text: $body)
    .writingToolsBehavior(.complete)
TextField("Search…", text: $query)
    .writingToolsBehavior(.disabled)
```

**Detecting active sessions:** Read `isWritingToolsActive` on `UITextView` (UIKit) to defer validation or suspend undo grouping until a rewrite finishes.

> **Docs:** [WritingToolsBehavior](https://sosumi.ai/documentation/swiftui/writingtoolsbehavior) · [writingToolsBehavior(_:)](https://sosumi.ai/documentation/swiftui/view/writingtoolsbehavior(_:))

## Common Mistakes

| Symptom | Correction |
|---|---|
| A row edits the wrong item after a move | Use a stable model ID. Array offsets move with the collection. |
| A binding to an injected observable is missing | Introduce `@Bindable` where the binding is needed. |
| A preference fails to refresh the UI | Keep `@AppStorage` in the view or expose an observed model property backed by injected storage. |
| A long body still performs expensive work after extraction | A computed property can run on every update. Move reusable work into a model or service. |
| A preview crashes on a required dependency | Supply a deterministic fixture and preserve the production requirement. |
| A sheet’s Boolean and selection disagree | Use `.sheet(item:)` when the selection is the presentation state. |
| Transitions lose identity | Keep structural branches visible with `@ViewBuilder`, `Group` or generics. Reserve `AnyView` for actual type erasure. |
| A migration removes working list editing | Keep `EditButton`, `.onDelete` and `.onMove` for edit mode. Use `.swipeActions` for contextual actions. |

## Review Checklist

- [ ] The owning view uses private `@State`. Children receive values, models or bindings.
- [ ] UI-bound stores are main-actor isolated. Actor crossings carry Sendable values.
- [ ] Changing an input restarts dependent `.task(id:)` work and cancelled results cannot overwrite newer state.
- [ ] Extracted views have independent layout, state or preview needs. Thin actions preserve existing side effects.
- [ ] Use `NavigationStack` for modern navigation and `foregroundStyle` for semantic styling. Check availability before migrating clipboard or document actions.
- [ ] Prefer `#Preview` for new code. `PreviewProvider` is deprecated in iOS 27.
- [ ] Build the affected target and render meaningful loaded, loading, empty and failure states with injected fixtures.

## References

- Architecture, app wiring, and lightweight clients: [references/architecture-patterns.md](references/architecture-patterns.md)
- Design polish (HIG, theming, haptics, transitions, loading, focus): [references/design-polish.md](references/design-polish.md)
- Deprecated API migration: [references/deprecated-migration.md](references/deprecated-migration.md)
- Platform and sharing patterns (Transferable, clipboard availability, media, menus, macOS settings): [references/platform-and-sharing.md](references/platform-and-sharing.md)
- Isolated preview construction (state coverage, fixtures, and environment dependencies): [references/preview-isolation.md](references/preview-isolation.md)
- Existing-view restructuring (behavior contract, action/side-effect boundaries, and verification): [references/view-refactoring.md](references/view-refactoring.md)
