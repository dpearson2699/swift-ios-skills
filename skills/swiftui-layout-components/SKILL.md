---
name: swiftui-layout-components
description: "Build SwiftUI layouts with stacks, grids, lists, scroll views, adaptive arrangements, forms, and controls. Use when constructing LazyVGrid or LazyHGrid collections, sectioned Lists, ScrollView with ScrollPosition, iOS 27+ reorderContainer or swipeActionsContainer flows, iOS 27.1+ ArrangementView and ReservedRegion foldable layouts, validated Forms, searchable views, or overlays."
---

# SwiftUI Layout & Components

Layout and component patterns for SwiftUI apps targeting iOS 26+ and iOS 27+ with Swift 6.4. Covers stack, adaptive arrangement, and grid layouts, list patterns, scroll views, reordering and swipe containers, forms, controls, search, and overlays. Patterns are backward-compatible to iOS 17 unless noted.

## Contents

- [Layout Fundamentals](#layout-fundamentals)
- [Adaptive Arrangement and Reserved Regions (iOS 27.1+)](#adaptive-arrangement-and-reserved-regions-ios-271)
- [Grid Layouts](#grid-layouts)
- [List Patterns](#list-patterns)
- [ScrollView](#scrollview)
- [Form and Controls](#form-and-controls)
- [Searchable](#searchable)
- [Overlay and Presentation](#overlay-and-presentation)
- [Common Mistakes](#common-mistakes)
- [Review Checklist](#review-checklist)
- [References](#references)

## Layout Fundamentals

### Standard Stacks

Use `VStack`, `HStack`, and `ZStack` for small, fixed-size content. They render all children immediately.

```swift
VStack(alignment: .leading) {
    Text(title).font(.headline)
    Text(subtitle).font(.subheadline).foregroundStyle(.secondary)
}
```

### Lazy Stacks

Use `LazyVStack` and `LazyHStack` inside `ScrollView` for large or dynamic collections. They create child views on demand as they scroll into view.

```swift
ScrollView {
    LazyVStack {
        ForEach(items) { item in
            ItemRow(item: item)
        }
    }
    .padding(.horizontal)
}
```

**When to use which:**
- **Non-lazy stacks:** Small, fixed content (headers, toolbars, forms with few fields)
- **Lazy stacks:** Large or unknown-size collections, feeds, chat messages

On iOS 27+ resizable iPhone and iPad windows, treat `horizontalSizeClass` as coarse host trait semantics instead of a direct proxy for window width. Drive width-sensitive layouts from available space (`containerRelativeFrame`, `.adaptive` grids, `ViewThatFits`, or measured geometry), as explained in [From Size Class to Available Space](https://fatbobman.com/en/posts/from-size-class-to-available-space/).

## Adaptive Arrangement and Reserved Regions (iOS 27.1+)

Use [`ArrangementView`](https://sosumi.ai/documentation/swiftui/arrangementview) (iOS 27.1+) to lay out a related primary and secondary view that adapt to size classes, orientation, and reserved regions such as the iPhone Duo fold.

```swift
ArrangementView {
    PlayerControls()
} secondary: {
    VideoPlayer()
}
.arrangementViewStyle(.overlay)
```

- **`.arrangementViewStyle(.split)`** keeps primary and secondary side by side (landscape) or stacked (portrait), collapsing to primary only when constrained (for example, closed iPhone Duo in landscape). Tune split geometry with `.axes(_:)`, `.splitArrangementLayoutRatio(...)`, `.splitArrangementLayoutSize(...)`, and `.splitArrangementFixedLayoutSize(...)`.
- **`.arrangementViewStyle(.overlay)`** layers primary over secondary on flat displays and separates them around an active fold. Anchor with `.overlayArrangementEdge(_:)` and constrain separation axes with `.axes(_:)`.
- Keep `ArrangementView` out of `ScrollView`, `List`, `NavigationSplitView`, and grids, and avoid placing `NavigationSplitView` or `TabView` inside an `ArrangementView`.
- Keep secondary content reachable in constrained splits, because the secondary view may hide temporarily and `splitArrangementAxis` / `overlayArrangementZIndex` expose partial layout signals instead of one resolved state enum ([ArrangementView: Think Before You Arrange](https://fatbobman.com/en/posts/arrangementview-think-before-you-arrange/)).
- Rely on system containers for standard fold and camera avoidance, and use `ReservedRegion` or `DeviceHinge` (iOS 27.1+) only in custom overlays or custom `Layout`s by querying `proxy.reservedRegions(kind: .occlusion)` or `.division` (optionally `options: .includeInactive`) via `GeometryReader` or observing hinge state with `.onHingeChange(isEnabled:_:)`.
- For iOS 26 fallbacks, gate `ArrangementView` and `ReservedRegion` with `#available(iOS 27.1, *)` and fall back to adaptive stacks, `ViewThatFits`, or `NavigationSplitView`.

## Grid Layouts

Use `LazyVGrid` for icon pickers, media galleries, and dense visual selections. Use `.adaptive` columns for layouts that scale across device sizes, or `.flexible` columns for a fixed column count.

```swift
// Adaptive grid -- columns adjust to fit
let columns = [GridItem(.adaptive(minimum: 120, maximum: 1024))]

LazyVGrid(columns: columns) {
    ForEach(items) { item in
        ThumbnailView(item: item)
            .aspectRatio(1, contentMode: .fit)
    }
}
```

```swift
// Fixed 3-column grid
let columns = Array(repeating: GridItem(.flexible(minimum: 100), spacing: 4), count: 3)

LazyVGrid(columns: columns, spacing: 4) {
    ForEach(items) { item in
        ThumbnailView(item: item)
    }
}
```

Use `.aspectRatio` for cell sizing. Never place `GeometryReader` inside lazy containers -- it forces eager measurement and defeats lazy loading. Use `.onGeometryChange` (iOS 16+) if you need to read dimensions.

Use the [grid sizing recipes](references/grids.md) for adaptive columns, aspect ratios and selection.

## List Patterns

Use `List` for feed-style content and settings rows where built-in row reuse, selection, and accessibility matter.

```swift
List {
    Section("General") {
        NavigationLink("Display") { DisplaySettingsView() }
        NavigationLink("Haptics") { HapticsSettingsView() }
    }
    Section("Account") {
        Button("Sign Out", role: .destructive) { }
    }
}
.listStyle(.insetGrouped)
```

**Key patterns:**
- `.listStyle(.plain)` for feed layouts, `.insetGrouped` for settings
- `.scrollContentBackground(.hidden)` + custom background for themed surfaces
- `.listRowInsets(...)` and `.listRowSeparator(.hidden)` for spacing and separator control
- **Edge scrolling:** use `List` + `ScrollPosition` with `.scrollPosition($scrollPosition)` for top/bottom scroll actions
- **Item or section jumps:** use `ScrollView` + lazy stacks with `.scrollTargetLayout()` and stable targets for reliable jump-to-id behavior
- Use `.refreshable { }` for pull-to-refresh feeds
- Use `.contentShape(Rectangle())` on rows that should be tappable end-to-end
- For layout review or migration guidance, lead with container choice and constraints; keep code snippets tiny, and defer spring, transition, and timing choices to `swiftui-animation`

On iOS 26+, apply `.scrollEdgeEffectStyle(.soft, for: .top)` for modern scroll edge effects. On iOS 27.0+, drag-to-reorder and coordinated swipe actions also work outside `List` via `.reorderable()` + `.reorderContainer(for:isEnabled:move:)` and `.swipeActionsContainer()`. Keep `.onMove` / `EditButton` for iOS 26 and edit-mode `List` workflows.

See [references/list.md](references/list.md) for full list patterns, row-height diagnostics, and `List` vs `LazyVStack` tradeoffs.

## ScrollView

Use `ScrollView` with lazy stacks when you need custom layout, mixed content, or horizontal scrolling.

```swift
ScrollView(.horizontal, showsIndicators: false) {
    LazyHStack {
        ForEach(chips) { chip in
            ChipView(chip: chip)
        }
    }
}
```

**ScrollPosition:** Enables declarative, bidirectional scroll position tracking and programmatic scrolling.

```swift
@State private var scrollPosition = ScrollPosition(edge: .bottom)

ScrollView {
    LazyVStack {
        ForEach(messages) { message in
            MessageRow(message: message)
        }
    }
    .scrollTargetLayout()
}
.scrollPosition($scrollPosition)
.onChange(of: messages.last?.id) {
    withAnimation { scrollPosition.scrollTo(edge: .bottom) }
}
```

**`safeAreaInset(edge:)`** pins content (input bars, toolbars) above the keyboard without affecting scroll layout.

- `.scrollEdgeEffectStyle(.soft, for: .top)` (iOS 26+) -- fading edge effect
- `.backgroundExtensionEffect()` (iOS 26+) -- mirror/blur at safe area edges (use sparingly, one per screen)
- `.safeAreaBar(edge:)` (iOS 26+) -- attach bar views that integrate with scroll effects
- Reorder items in stacks, grids, and custom layouts (iOS 27.0+, tvOS unavailable) by attaching `.reorderable()` (or `.reorderable(collectionID:)` for multi-section collections) to `ForEach` and `.reorderContainer(for:isEnabled:move:)` (or `for:in:isEnabled:move:`) to the enclosing container, applying the `ReorderDifference` in `move`. Combine with `.dragContainer` and `.dropDestination` for external drag/drop.
- Coordinate swipe actions outside `List` (iOS 27.0+, tvOS unavailable) by attaching `.swipeActionsContainer()` to a `ScrollView` or lazy stack holding rows with `.swipeActions(edge:allowsFullSwipe:content:onPresentationChanged:)` so only one row opens at a time and scrolling or tapping outside dismisses open actions.
- Account for lazy stack sizing because `LazyVStack` ideal width and `LazyHStack` ideal height come from the first subview (fix cross-axis heights in `LazyHStack` so variable text is not clipped), and prefer `onScrollTargetVisibilityChange` over absolute `contentOffset` in lazy stacks. On iOS 27.0+, status-bar scroll-to-top updates bound `scrollPosition`, and `containerRelativeFrame` accounts for non-scrollable-axis safe-area insets correctly.

See [references/scrollview.md](references/scrollview.md) for full `ScrollPosition`, iOS 27 reordering and swipe container recipes, paged reveal, zoom/crop conflict, and edge-effect patterns.

## Form and Controls

### Form

Use `Form` for structured settings and input screens. Group related controls into `Section` blocks.

```swift
Form {
    Section("Notifications") {
        Toggle("Mentions", isOn: $prefs.mentions)
        Toggle("Follows", isOn: $prefs.follows)
    }
    Section("Appearance") {
        Picker("Theme", selection: $theme) {
            ForEach(Theme.allCases, id: \.self) { Text($0.title).tag($0) }
        }
        Slider(value: $fontScale, in: 0.5...1.5, step: 0.1)
    }
}
.formStyle(.grouped)
.scrollContentBackground(.hidden)
```

Use `@FocusState` to manage keyboard focus in input-heavy forms. Wrap in `NavigationStack` only when presented standalone or in a sheet.

### Controls

| Control | Usage |
|---------|-------|
| `Toggle` | Boolean preferences |
| `Picker` | Discrete choices, using `.segmented` for 2-4 value options and `.tabs` (`TabsPickerStyle`, iOS 27.0+) for tab-style navigation/content selection |
| `Slider` | Numeric ranges with visible value label |
| `DatePicker` | Date/time selection |
| `TextField` | Text input with `.keyboardType` and `.textInputAutocapitalization`. On iOS 27.0+, prefer `.textFieldStyle(.bordered)` + `.textInputBorderShape(_:)` over soft-deprecated `.roundedBorder`/`.squareBorder` |

Bind controls directly to `@State`, `@Binding`, or `@AppStorage`. Group related controls in `Form` sections. Use `.disabled(...)` to reflect locked or inherited settings. Use `Label` inside toggles to combine icon + text when it adds clarity.

Avoid `.pickerStyle(.segmented)` for large sets; use menu or inline styles. Don't hide labels for sliders; always show context.

For modal validation or submit state, see [form recipes](references/form.md).

## Searchable

Add native search UI with `.searchable`. Use `.searchScopes` for multiple modes and `.task(id:)` for debounced async results.

```swift
@MainActor
struct ExploreView: View {
  @State private var searchQuery = ""
  @State private var searchScope: SearchScope = .all
  @State private var isSearching = false
  @State private var results: [SearchResult] = []

  var body: some View {
    List {
      if isSearching {
        ProgressView()
      } else {
        ForEach(results) { result in
          SearchRow(result: result)
        }
      }
    }
    .searchable(
      text: $searchQuery,
      placement: .navigationBarDrawer(displayMode: .always),
      prompt: Text("Search")
    )
    .searchScopes($searchScope) {
      ForEach(SearchScope.allCases, id: \.self) { scope in
        Text(scope.title)
      }
    }
    .task(id: searchQuery) {
      await runSearch()
    }
  }

  private func runSearch() async {
    guard !searchQuery.isEmpty else {
      results = []
      return
    }
    isSearching = true
    defer { isSearching = false }
    try? await Task.sleep(for: .milliseconds(250))
    results = await fetchResults(query: searchQuery, scope: searchScope)
  }
}
```

Show a placeholder when search is empty. Debounce input to avoid overfetching. Keep search state local to the view. Avoid running searches for empty strings.

## Overlay and Presentation

Use `.overlay(alignment:)` for transient UI (toasts, banners) without affecting layout.

```swift
struct AppRootView: View {
  @State private var toast: Toast?

  var body: some View {
    content
      .overlay(alignment: .top) {
        if let toast {
          ToastView(toast: toast)
            .transition(.move(edge: .top).combined(with: .opacity))
            .onAppear {
              Task {
                try? await Task.sleep(for: .seconds(2))
                withAnimation { self.toast = nil }
              }
            }
        }
      }
  }
}
```

Prefer overlays for transient UI rather than embedding in layout stacks. Use transitions and short auto-dismiss timers. Keep overlays aligned to a clear edge (`.top` or `.bottom`). Avoid overlays that block all interaction unless explicitly needed. Don't stack many overlays; use a queue or replace the current toast.

For modal routing, sheet detents, and full-screen presentation policy, hand off to the `swiftui-navigation` skill.

## Common Mistakes

1. Placing `GeometryReader` inside lazy containers defeats lazy loading; use `.onGeometryChange` when dimensions are needed.
2. Array indices make unstable `ForEach` IDs and produce incorrect diffing.
3. Same-axis nested scroll views create gesture conflicts.
4. Heavy custom or expanding `List` rows belong in `ScrollView` + `LazyVStack`.
5. Large option sets should use menu or inline picker styles, not `.segmented`.
6. Omit stack/grid `spacing:` for platform-adaptive defaults unless a specific gap is intentional.
7. Drive a scroll reveal from one normalized progress value, not parallel booleans or a duplicate drag gesture.
8. Keep per-frame scroll geometry local and avoid changing the geometry used to calculate progress.
9. Nesting `ArrangementView` inside `ScrollView`/`List`/`NavigationSplitView`, or assuming `horizontalSizeClass` tracks window width on resizable iPhone/iPad scenes.
10. Placing `.swipeActions` on `ScrollView`/`LazyVStack` rows without `.swipeActionsContainer()` (iOS 27.0+), leaving multiple rows open simultaneously.

## Review Checklist

- [ ] `LazyVStack`/`LazyHStack` used for large or dynamic collections
- [ ] Stable `Identifiable` IDs on all `ForEach` items (not array indices)
- [ ] No `GeometryReader` inside lazy containers
- [ ] `List` style matches context (`.plain` for feeds, `.insetGrouped` for settings)
- [ ] `Form` used for structured input screens (not custom stacks)
- [ ] `.searchable` debounces input with `.task(id:)`
- [ ] `.refreshable` added where data source supports pull-to-refresh
- [ ] Overlays use transitions and auto-dismiss timers
- [ ] `.contentShape(Rectangle())` on tappable rows
- [ ] `@FocusState` manages keyboard focus in forms
- [ ] Stack/grid `spacing:` omitted unless a specific value is required
- [ ] Scroll-driven reveals use one normalized progress value and keep geometry updates in a narrow subtree
- [ ] Conflicting zoom/crop interactions disable scrolling, and discrete visibility effects do not drive continuous animation
- [ ] `ArrangementView` and `ReservedRegion` are gated to iOS 27.1+ with fallbacks and respect container nesting limits
- [ ] Reordering (`reorderable()`/`reorderContainer`) and non-`List` swipe coordination (`swipeActionsContainer()`) are gated to iOS 27.0+ where needed

## References

- [Size cells and choose eager or lazy grids](references/grids.md)
- [Diagnose list row sizing and customize sections](references/list.md)
- [Manage scroll position, paging and horizontal rows](references/scrollview.md)
- [Validate modal and settings forms](references/form.md)
- Architecture and state management: see `swiftui-patterns` skill
- Navigation patterns: see `swiftui-navigation` skill
