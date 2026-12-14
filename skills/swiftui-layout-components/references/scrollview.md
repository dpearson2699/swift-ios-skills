# ScrollView and Lazy stacks

## Contents

- [Intent](#intent)
- [Core patterns](#core-patterns)
- [Example: vertical custom feed](#example-vertical-custom-feed)
- [ScrollPosition capabilities](#scrollposition-capabilities)
- [Paged primary and detail reveals](#paged-primary-and-detail-reveals)
- [Example: horizontal chips](#example-horizontal-chips)
- [Example: adaptive grid](#example-adaptive-grid)
- [Design choices to keep](#design-choices-to-keep)
- [iOS 26 Scroll Edge Effects](#ios-26-scroll-edge-effects)
- [iOS 27 Reordering and Swipe Actions Outside List](#ios-27-reordering-and-swipe-actions-outside-list)
- [Pitfalls](#pitfalls)

## Intent

Use `ScrollView` with `LazyVStack`, `LazyHStack`, or `LazyVGrid` when you need custom layout, mixed content, or horizontal/ grid-based scrolling.

## Core patterns

- Prefer `ScrollView` + `LazyVStack` for chat-like or custom feed layouts.
- Use `ScrollView(.horizontal)` + `LazyHStack` for chips, tags, avatars, and media strips.
- Use `LazyVGrid` for icon/media grids; prefer adaptive columns when possible.
- Use `ScrollPosition` for programmatic scrolling: scroll-to-id, scroll-to-edge, and point-based offsets.
- Use `safeAreaInset(edge:)` for input bars that should stick above the keyboard.

## Example: vertical custom feed

```swift
@MainActor
struct ConversationView: View {
  @State private var scrollPosition = ScrollPosition(edge: .bottom)

  var body: some View {
    ScrollView {
      LazyVStack {
        ForEach(messages) { message in
          MessageRow(message: message)
        }
      }
      .scrollTargetLayout()
      .padding(.horizontal)
    }
    .scrollPosition($scrollPosition)
    .safeAreaInset(edge: .bottom) {
      MessageInputBar()
    }
    .onChange(of: messages.last?.id) {
      withAnimation { scrollPosition.scrollTo(edge: .bottom) }
    }
  }
}
```

## ScrollPosition capabilities

`ScrollPosition` (iOS 18+) replaces `ScrollViewReader` for programmatic scrolling. It is declarative, supports bidirectional position tracking, and does not require a closure wrapper.

**Setup:** Declare state and attach to the scroll view. Apply `.scrollTargetLayout()` to the inner layout container so SwiftUI can track individual view identities.

```swift
@State private var scrollPosition = ScrollPosition(idType: Message.ID.self)

ScrollView {
    LazyVStack {
        ForEach(messages) { message in
            MessageRow(message: message)
        }
    }
    .scrollTargetLayout()
}
.scrollPosition($scrollPosition)
```

**Scroll to a specific item:**

```swift
scrollPosition.scrollTo(id: message.id, anchor: .top)
```

**Scroll to an edge:**

```swift
scrollPosition.scrollTo(edge: .bottom)
```

**Read the current position:**

```swift
if let currentID = scrollPosition.viewID(type: Message.ID.self) {
    // The view with this ID is currently at the scroll anchor
}
```

**Detect user-initiated scrolls:**

```swift
.onChange(of: scrollPosition.isPositionedByUser) { _, byUser in
    if byUser {
        // User scrolled manually -- show "scroll to bottom" button
    }
}
```

## Paged primary and detail reveals

For a primary surface that pages into secondary details, let the scroll view remain the interaction source of truth. Use `ScrollPosition` for semantic or programmatic positioning, then derive one normalized progress value from scroll offset for continuous presentation.

```swift
private enum RevealPage: Hashable {
    case primary
    case details
}

@MainActor
struct RevealPager: View {
    @State private var position = ScrollPosition(idType: RevealPage.self)
    @State private var progress: CGFloat = 0
    @State private var isZooming = false
    @State private var isCropping = false

    var body: some View {
        ScrollView(.vertical) {
            LazyVStack(spacing: 0) {
                PrimarySurface(progress: progress)
                    .containerRelativeFrame(.vertical)
                    .id(RevealPage.primary)

                DetailSurface(progress: progress)
                    .containerRelativeFrame(.vertical)
                    .id(RevealPage.details)
            }
            .scrollTargetLayout()
        }
        .scrollPosition($position)
        .scrollTargetBehavior(.paging)
        .onScrollGeometryChange(for: CGFloat.self) { geometry in
            let revealDistance = max(geometry.containerSize.height, 1)
            let offset = geometry.visibleRect.minY
            return min(max(offset / revealDistance, 0), 1)
        } action: { _, newProgress in
            progress = newProgress
        }
        .scrollDisabled(isZooming || isCropping)
    }
}
```

Use the same `progress` to derive opacity, offset, scale, blur, toolbar treatment, and reveal affordances. Keep these calculations in `RevealPager`'s small presentation subtree; do not publish pixel-by-pixel offsets into a shared store or invalidate an entire screen.

Avoid parallel state such as `isDetailsVisible`, `isToolbarVisible`, and a separate drag gesture that all describe the same transition. Derive thresholds from `progress` when a Boolean presentation choice is needed. Retain separate state only for a genuinely discrete event or interaction.

`onScrollGeometryChange` runs as the geometry changes frequently. Transform `ScrollGeometry` into the smallest useful `Equatable` value. A scalar is appropriate for smooth progress; use a threshold `Bool` or quantized value when per-pixel precision is unnecessary.

Use `onScrollVisibilityChange` or `onScrollTargetVisibilityChange` for discrete threshold-crossing effects such as deduplicated haptics, analytics, media activation, or accessibility announcements. Do not use visibility callbacks as continuous animation progress. A visibility threshold does not guarantee that paging has settled; when an effect must wait for rest, gate the discrete visibility result with an idle `onScrollPhaseChange`.

Disable scrolling while a conflicting interaction owns the same gesture, such as zoom, crop, or precision editing. Remember that `.scrollDisabled` propagates through the environment to nested scrollable views.

Prevent feedback loops: presentation derived from `progress` must not change the page height, content inset, or other geometry used to calculate that progress. Prefer render-only effects such as opacity, offset, scale, and blur; isolate unavoidable layout changes from the measured scroll content.

> **Docs:** [ScrollPosition](https://sosumi.ai/documentation/swiftui/scrollposition) · [onScrollGeometryChange](https://sosumi.ai/documentation/swiftui/view/onscrollgeometrychange(for:of:action:)) · [onScrollVisibilityChange](https://sosumi.ai/documentation/swiftui/view/onscrollvisibilitychange(threshold:_:)) · [scrollDisabled](https://sosumi.ai/documentation/swiftui/view/scrolldisabled(_:))

## Example: horizontal chips

```swift
ScrollView(.horizontal, showsIndicators: false) {
  LazyHStack {
    ForEach(chips) { chip in
      ChipView(chip: chip)
    }
  }
}
```

## Example: adaptive grid

```swift
let columns = [GridItem(.adaptive(minimum: 120))]

ScrollView {
  LazyVGrid(columns: columns) {
    ForEach(items) { item in
      GridItemView(item: item)
    }
  }
  .padding()
}
```

## Design choices to keep

- Use `Lazy*` stacks when item counts are large or unknown.
- Use non-lazy stacks for small, fixed-size content to avoid lazy overhead.
- Keep IDs stable for `ScrollPosition` tracking; changing IDs causes position jumps.
- Prefer explicit animations (`withAnimation`) when scrolling to an ID.

## iOS 26 Scroll Edge Effects

### scrollEdgeEffectStyle

Configure the visual treatment at scroll view edges (iOS 26+):

```swift
ScrollView {
    content
}
.scrollEdgeEffectStyle(.soft, for: .top)   // Soft fading edge at top
.scrollEdgeEffectStyle(.hard, for: .bottom) // Hard cutoff at bottom
```

`ScrollEdgeEffectStyle` values:
- `.automatic` -- platform default
- `.soft` -- soft fading edge effect
- `.hard` -- hard cutoff with dividing line

Use `scrollEdgeEffectHidden(_:for:)` to hide the edge effect entirely.

### backgroundExtensionEffect

Duplicates, mirrors, and blurs the view to extend behind safe area edges (iOS 26+):

```swift
NavigationSplitView {
    sidebar
} detail: {
    BannerView()
        .backgroundExtensionEffect()
}
```

Use sparingly -- Apple recommends only a single instance for visual clarity and performance. The modifier clips the view to prevent mirror overlap.

### safeAreaBar

Attach a bar view to the safe area edge, integrating with scroll edge effects (iOS 26+):

```swift
content
    .safeAreaBar(edge: .top) {
        FilterBar()
    }
```

## iOS 27 Reordering and Swipe Actions Outside List

### Drag-to-Reorder in Stacks, Grids, and Custom Layouts (iOS 27.0+, tvOS unavailable)

Make item IDs `Hashable & Sendable`, mark the `ForEach` `.reorderable()`, and attach `.reorderContainer(for:isEnabled:move:)` to the enclosing container.

```swift
ScrollView {
    LazyVStack {
        ForEach(photos) { photo in
            PhotoRow(photo: photo)
        }
        .reorderable()
    }
    .reorderContainer(for: Photo.self, isEnabled: !model.isSaving) { difference in
        model.apply(difference)
    }
}
```

For multi-section collections, use `.reorderable(collectionID: section.id)` on each inner `ForEach` and `.reorderContainer(for: Photo.self, in: Section.ID.self) { difference in ... }` on the enclosing container. To also support dragging out or dropping from other apps, attach `.dragContainer(for:)` and `.dropDestination(for:)` after `.reorderContainer`, using `session.reorderDestination(for:)` to resolve the insertion position.

> See [Reordering items in lists, stacks, grids, and custom layouts](https://sosumi.ai/documentation/swiftui/reordering-items-in-lists-stacks-grids-and-custom-layouts).

### Coordinated Swipe Actions Outside `List` (iOS 27.0+, tvOS unavailable)

Apply `.swipeActionsContainer()` to a `ScrollView` or lazy stack holding rows that use `.swipeActions(edge:allowsFullSwipe:content:onPresentationChanged:)`. It ensures mutual exclusion (one open row at a time) and dismisses open actions on scroll or outside tap.

```swift
ScrollView {
    LazyVStack {
        ForEach(items) { item in
            ItemRow(item: item)
                .swipeActions {
                    Button("Delete", role: .destructive) {
                        delete(item)
                    }
                }
        }
    }
}
.swipeActionsContainer()
```

> See [swipeActionsContainer()](https://sosumi.ai/documentation/swiftui/view/swipeactionscontainer()).

## Pitfalls

- Avoid nesting scroll views of the same axis; it causes gesture conflicts.
- Don’t combine `List` and `ScrollView` in the same hierarchy without a clear reason.
- Overuse of `LazyVStack` for tiny content can add unnecessary complexity.
- Set explicit heights or `lineLimit(_:reservesSpace:)` in horizontal lazy stacks so taller later items are not clipped, because `LazyVStack` ideal width and `LazyHStack` ideal height come from the first subview.
- Avoid `.scrollTransition` transforms that pull off-screen lazy-stack items into the visible rect, because lazy stacks materialize subviews by un-transformed position and items can pop out early.
- Prefer `onScrollTargetVisibilityChange` over estimated absolute `contentOffset` in lazy stacks.
- Apply `scrollEdgeEffectStyle` on the ScrollView, not on inner content.
- Use `backgroundExtensionEffect()` on only one view per screen.
- Do not mirror one reveal transition into multiple booleans or a parallel drag state machine.
- Do not write raw per-frame scroll geometry into broad app state.
- Do not let progress-driven layout change the geometry used to calculate progress.
- Use visibility callbacks for discrete threshold effects, not continuous interpolation or an assumed settled state.
