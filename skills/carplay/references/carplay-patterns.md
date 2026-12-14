# CarPlay Extended Patterns

Overflow reference for the `carplay` skill. Contains advanced patterns that
exceed the main skill file's scope.

## Contents

- [Dashboard Scene for Navigation Apps](#dashboard-scene-for-navigation-apps)
- [Instrument Cluster Scene](#instrument-cluster-scene)
- [Full Navigation Session Lifecycle](#full-navigation-session-lifecycle)
- [Lane Guidance](#lane-guidance)
- [Navigation Alerts](#navigation-alerts)
- [Map Panning Delegate](#map-panning-delegate)
- [Advanced List Patterns](#advanced-list-patterns)
- [Audio App: Full Scene Delegate](#audio-app-full-scene-delegate)
- [Communication App Patterns](#communication-app-patterns)
- [Quick Food Ordering Flow](#quick-food-ordering-flow)
- [Session Configuration and Vehicle Limits](#session-configuration-and-vehicle-limits)
- [Handling Multiple Scenes](#handling-multiple-scenes)

## Dashboard Scene for Navigation Apps

Navigation apps can present maps, upcoming maneuvers, and shortcut buttons
in the CarPlay Dashboard. Add `CPSupportsDashboardNavigationScene` and a
dashboard scene configuration to Info.plist alongside the main scene.

```plist
<key>UIApplicationSceneManifest</key>
<dict>
    <key>CPSupportsDashboardNavigationScene</key>
    <true/>
    <key>UISceneConfigurations</key>
    <dict>
        <key>CPTemplateApplicationDashboardSceneSessionRoleApplication</key>
        <array>
            <dict>
                <key>UISceneClassName</key>
                <string>CPTemplateApplicationDashboardScene</string>
                <key>UISceneConfigurationName</key>
                <string>CarPlayDashboardConfiguration</string>
                <key>UISceneDelegateClassName</key>
                <string>$(PRODUCT_MODULE_NAME).DashboardSceneDelegate</string>
            </dict>
        </array>
    </dict>
</dict>
```

### Dashboard Scene Delegate

```swift
import CarPlay

final class DashboardSceneDelegate: UIResponder,
    CPTemplateApplicationDashboardSceneDelegate {

    var dashboardWindow: UIWindow?
    var dashboardController: CPDashboardController?

    func templateApplicationDashboardScene(
        _ scene: CPTemplateApplicationDashboardScene,
        didConnect dashboardController: CPDashboardController,
        to window: UIWindow
    ) {
        self.dashboardController = dashboardController
        self.dashboardWindow = window
        window.rootViewController = DashboardMapViewController()

        dashboardController.shortcutButtons = [
            CPDashboardButton(
                titleVariants: ["Home"], subtitleVariants: ["25 min"],
                image: UIImage(systemName: "house.fill")!) { _ in },
            CPDashboardButton(
                titleVariants: ["Work"], subtitleVariants: ["35 min"],
                image: UIImage(systemName: "building.2.fill")!) { _ in }
        ]
    }

    func templateApplicationDashboardScene(
        _ scene: CPTemplateApplicationDashboardScene,
        didDisconnect dashboardController: CPDashboardController,
        from window: UIWindow
    ) {
        self.dashboardController = nil
        self.dashboardWindow = nil
    }
}
```

## Instrument Cluster Scene

Navigation apps can display turn-by-turn guidance in the vehicle's
instrument cluster using `CPTemplateApplicationInstrumentClusterScene`.

```swift
import CarPlay

final class InstrumentClusterDelegate: UIResponder,
    CPTemplateApplicationInstrumentClusterSceneDelegate {

    var instrumentClusterController: CPInstrumentClusterController?
    var instrumentClusterWindow: UIWindow?
    private(set) var compassSetting: CPInstrumentClusterSetting = .unspecified
    private(set) var speedLimitSetting: CPInstrumentClusterSetting = .unspecified

    func templateApplicationInstrumentClusterScene(
        _ templateApplicationInstrumentClusterScene: CPTemplateApplicationInstrumentClusterScene,
        didConnect instrumentClusterController: CPInstrumentClusterController
    ) {
        self.instrumentClusterController?.delegate = nil
        if let window = instrumentClusterWindow { detachClusterWindow(window) }
        self.instrumentClusterController = instrumentClusterController
        instrumentClusterController.delegate = self
        compassSetting = instrumentClusterController.compassSetting
        speedLimitSetting = instrumentClusterController.speedLimitSetting
        if let window = instrumentClusterController.instrumentClusterWindow {
            attachClusterWindow(window)
        }
    }

    func templateApplicationInstrumentClusterScene(
        _ templateApplicationInstrumentClusterScene: CPTemplateApplicationInstrumentClusterScene,
        didDisconnectInstrumentClusterController instrumentClusterController: CPInstrumentClusterController
    ) {
        guard self.instrumentClusterController === instrumentClusterController else { return }
        instrumentClusterController.delegate = nil
        self.instrumentClusterController = nil
        if let window = instrumentClusterWindow { detachClusterWindow(window) }
    }

    private func attachClusterWindow(_ window: UIWindow) {
        instrumentClusterWindow = window
        if window.rootViewController == nil {
            window.rootViewController = UIViewController()
        }
    }

    private func detachClusterWindow(_ window: UIWindow) {
        guard instrumentClusterWindow === window else { return }
        window.rootViewController = nil
        instrumentClusterWindow = nil
    }
}

extension InstrumentClusterDelegate: @MainActor CPInstrumentClusterControllerDelegate {
    func instrumentClusterControllerDidConnect(_ instrumentClusterWindow: UIWindow) {
        attachClusterWindow(instrumentClusterWindow)
    }

    func instrumentClusterControllerDidDisconnectWindow(_ instrumentClusterWindow: UIWindow) {
        detachClusterWindow(instrumentClusterWindow)
    }

    func instrumentClusterController(
        _ instrumentClusterController: CPInstrumentClusterController,
        didChangeCompassSetting compassSetting: CPInstrumentClusterSetting
    ) {
        self.compassSetting = compassSetting
    }

    func instrumentClusterController(
        _ instrumentClusterController: CPInstrumentClusterController,
        didChangeSpeedLimitSetting speedLimitSetting: CPInstrumentClusterSetting
    ) {
        self.speedLimitSetting = speedLimitSetting
    }
}
```

The scene delegate receives the controller. The controller delegate
receives a `UIWindow` when the instrument display connects or disconnects.
Install the app's map controller in place of the empty root controller.
Remove it and clear the delegate when the scene disconnects.

## Full Navigation Session Lifecycle

Build each route choice from a route calculated by the app. Supply localized
variants in preference order. Retain the manager for the CarPlay scene.

```swift
import CarPlay
import MapKit

@MainActor
final class NavigationManager {
    private let map: CPMapTemplate
    private var session: CPNavigationSession?

    init(map: CPMapTemplate) {
        self.map = map
    }

    func choice(summary: String, details: String, selection: String,
                estimates: CPTravelEstimates) -> CPRouteChoice {
        if #available(iOS 27, *) {
            return CPRouteChoice(
                summaryVariants: [summary],
                additionalInformationVariants: [details],
                selectionSummaryVariants: [selection],
                travelEstimates: estimates)
        }
        return CPRouteChoice(
            summaryVariants: [summary],
            additionalInformationVariants: [details],
            selectionSummaryVariants: [selection])
    }

    func preview(origin: MKMapItem, destination: MKMapItem, choices: [CPRouteChoice]) {
        guard !choices.isEmpty else { return }
        let trip: CPTrip
        if #available(iOS 26.4, *) {
            let start = CPNavigationWaypoint(mapItem: origin, locationThreshold: nil, entryPoints: [])
            let end = CPNavigationWaypoint(mapItem: destination, locationThreshold: nil, entryPoints: [])
            trip = CPTrip(originWaypoint: start, destinationWaypoint: end, routeChoices: choices)
        } else {
            trip = CPTrip(origin: origin, destination: destination, routeChoices: choices)
        }
        map.showTripPreviews([trip], textConfiguration: nil)
    }

    func start(trip: CPTrip, maneuvers: [CPManeuver], firstEstimate: CPTravelEstimates) {
        guard session == nil, let first = maneuvers.first else { return }
        map.hideTripPreviews()
        let active = map.startNavigationSession(for: trip)
        session = active
        active.add(maneuvers)
        active.upcomingManeuvers = maneuvers
        active.updateEstimates(firstEstimate, for: first)
    }

    func update(_ estimates: CPTravelEstimates, for maneuver: CPManeuver) {
        session?.updateEstimates(estimates, for: maneuver)
    }

    func stop(arrived: Bool) {
        if arrived {
            session?.finishTrip()
        } else {
            session?.cancelTrip()
        }
        session = nil
    }
}
```

Call `start` from `mapTemplate(_:startedTrip:using:)`. Pass the selected
route’s maneuvers to `add(_:)` in travel order before assigning
`upcomingManeuvers`. Keep those instances for `updateEstimates(_:for:)`.
If a reroute pauses guidance, resume the same session with
`resumeTrip(updatedRouteSegments:currentSegment:rerouteReason:)` on iOS 26.4+
or `resumeTrip(updatedRouteInformation:)` on earlier iOS 26 releases.
Discard a late route calculation if the user cancelled or changed trips.

## Lane Guidance

Provide lane guidance during active navigation to display lane arrows. On iOS 18+, create lanes that do not serve the maneuver with `CPLane(angles:)` and recommended lanes with `CPLane(angles:highlightedAngle:isPreferred:)`, keeping `highlightedAngle` out of `angles`.

```swift
@MainActor
func provideLaneGuidance(for session: CPNavigationSession) {
    let guidance = CPLaneGuidance()
    guidance.instructionVariants = ["Use the two left lanes"]

    let straight = Measurement<UnitAngle>(value: 0, unit: .degrees)
    let leftTurn = Measurement<UnitAngle>(value: -45, unit: .degrees)
    let rightTurn = Measurement<UnitAngle>(value: 45, unit: .degrees)

    let left = CPLane(angles: [straight], highlightedAngle: leftTurn, isPreferred: true)
    let middle = CPLane(angles: [straight], highlightedAngle: leftTurn, isPreferred: false)
    let right = CPLane(angles: [straight, rightTurn])
    guidance.lanes = [left, middle, right]

    session.add([guidance])
    session.currentLaneGuidance = guidance
}
```

## Navigation Alerts

Display time-sensitive alerts on the map template for incidents or closures.

```swift
@MainActor
func showNavigationAlert(on mapTemplate: CPMapTemplate) {
    let alert = CPNavigationAlert(
        titleVariants: ["Road Closure Ahead", "Road Closed"],
        subtitleVariants: ["Main St closed at 5th Ave"],
        image: UIImage(systemName: "exclamationmark.triangle.fill"),
        primaryAction: CPAlertAction(title: "Reroute", style: .default) { _ in
            mapTemplate.dismissNavigationAlert(animated: true) { _ in }
        },
        secondaryAction: CPAlertAction(title: "Dismiss", style: .cancel) { _ in
            mapTemplate.dismissNavigationAlert(animated: true) { _ in }
        },
        duration: 10.0)

    mapTemplate.present(navigationAlert: alert, animated: true)
}
```

## Map Panning Delegate

Handle user-initiated map panning via touchscreen or rotary controller.

```swift
extension CarPlaySceneDelegate: CPMapTemplateDelegate {
    func mapTemplateDidShowPanningInterface(_ mapTemplate: CPMapTemplate) {
        // User entered panning mode
    }

    func mapTemplateDidDismissPanningInterface(_ mapTemplate: CPMapTemplate) {
        // User exited panning mode
    }

    func mapTemplate(_ mapTemplate: CPMapTemplate,
                     panWith direction: CPMapTemplate.PanDirection) {
        switch direction {
        case .up:    mapViewController.panUp()
        case .down:  mapViewController.panDown()
        case .left:  mapViewController.panLeft()
        case .right: mapViewController.panRight()
        @unknown default: break
        }
    }
}
```

## Advanced List Patterns

### Header Grid Buttons

```swift
let listTemplate = CPListTemplate(
    title: "Browse",
    sections: [CPListSection(items: items)],
    assistantCellConfiguration: nil,
    headerGridButtons: [
        CPGridButton(titleVariants: ["Favorites"],
                     image: UIImage(systemName: "heart.fill")!) { _ in },
        CPGridButton(titleVariants: ["Recents"],
                     image: UIImage(systemName: "clock.fill")!) { _ in }
    ])
```

### Dynamic Updates

Use transactional APIs to update list content without rebuilding templates.

```swift
template.updateSections([
    CPListSection(items: newItems, header: "Results", sectionIndexTitle: nil)
])
```

### Empty State and Loading Spinner

```swift
listTemplate.emptyViewTitleVariants = ["No Results Found"]
listTemplate.emptyViewSubtitleVariants = ["Try a different search"]
listTemplate.showsSpinnerWhileEmpty = true

// After loading:
listTemplate.showsSpinnerWhileEmpty = false
listTemplate.updateSections([CPListSection(items: loadedItems)])
```

### Tab Badge Updates

```swift
var templates = tabBar.templates
templates[0].showsTabBadge = true
tabBar.updateTemplates(templates)
```

## Audio App: Full Scene Delegate

```swift
import CarPlay
import MediaPlayer

final class AudioCarPlaySceneDelegate: UIResponder,
    CPTemplateApplicationSceneDelegate {

    var interfaceController: CPInterfaceController?

    func templateApplicationScene(
        _ scene: CPTemplateApplicationScene,
        didConnect interfaceController: CPInterfaceController
    ) {
        self.interfaceController = interfaceController
        configureNowPlaying()
        interfaceController.setRootTemplate(buildRootTemplate(),
                                            animated: true, completion: nil)
    }

    func templateApplicationScene(
        _ scene: CPTemplateApplicationScene,
        didDisconnectInterfaceController interfaceController: CPInterfaceController
    ) {
        guard self.interfaceController === interfaceController else { return }
        CPNowPlayingTemplate.shared.remove(self)
        self.interfaceController = nil
    }

    private func buildRootTemplate() -> CPTabBarTemplate {
        let items = MusicLibrary.shared.playlists.map { playlist in
            let item = CPListItem(text: playlist.name,
                                  detailText: "\(playlist.count) songs",
                                  image: playlist.artwork)
            item.handler = { [weak self] _, completion in
                MusicLibrary.shared.play(playlist)
                self?.interfaceController?.pushTemplate(
                    CPNowPlayingTemplate.shared, animated: true,
                    completion: nil)
                completion()
            }
            return item
        }
        let tab = CPListTemplate(title: "Library",
                                 sections: [CPListSection(items: items)])
        tab.tabImage = UIImage(systemName: "music.note.list")
        return CPTabBarTemplate(templates: [tab])
    }

    private func configureNowPlaying() {
        let nowPlaying = CPNowPlayingTemplate.shared
        nowPlaying.isAlbumArtistButtonEnabled = false
        nowPlaying.isUpNextButtonEnabled = true
        nowPlaying.updateNowPlayingButtons([
            CPNowPlayingShuffleButton { _ in MusicLibrary.shared.toggleShuffle() },
            CPNowPlayingRepeatButton { _ in MusicLibrary.shared.toggleRepeat() }
        ])
        nowPlaying.add(self)
    }
}

extension AudioCarPlaySceneDelegate: @MainActor CPNowPlayingTemplateObserver {
    func nowPlayingTemplateUpNextButtonTapped(_ nowPlayingTemplate: CPNowPlayingTemplate) {
        let items = MusicLibrary.shared.upNext.map {
            CPListItem(text: $0.title, detailText: $0.artist)
        }
        interfaceController?.pushTemplate(
            CPListTemplate(title: "Up Next",
                           sections: [CPListSection(items: items)]),
            animated: true, completion: nil)
    }
}
```

Isolate `CPNowPlayingTemplateObserver` to `MainActor`, and remove the scene delegate from `CPNowPlayingTemplate.shared` when the scene disconnects.

## Communication App Patterns

### Contact Template

`CPContact(name:image:)` expects a `String`, so format `PersonNameComponents` with `formatted(_:)` before constructing the contact.

```swift
@MainActor
func showContact(
    nameComponents: PersonNameComponents,
    on interfaceController: CPInterfaceController
) {
    guard let contactImage = UIImage(systemName: "person.circle.fill"),
          let phoneImage = UIImage(systemName: "phone.fill"),
          let messageImage = UIImage(systemName: "message.fill") else {
        return
    }

    let formattedName = nameComponents.formatted(.name(style: .medium))
    let contact = CPContact(name: formattedName, image: contactImage)
    contact.actions = [
        CPButton(image: phoneImage) { _ in },
        CPButton(image: messageImage) { _ in }
    ]

    let contactTemplate = CPContactTemplate(contact: contact)
    interfaceController.pushTemplate(contactTemplate, animated: true, completion: nil)
}
```

### Assistant Cell for Calls

```swift
let config = CPAssistantCellConfiguration(
    position: .top, visibility: .always, assistantAction: .startCall)
let messageList = CPListTemplate(
    title: "Messages",
    sections: [CPListSection(items: messageItems)],
    assistantCellConfiguration: config)
```

## Quick Food Ordering Flow

Food ordering apps must not exceed two levels of list hierarchy.

```swift
// Step 1: POI template showing nearby restaurants
func showRestaurants(interfaceController: CPInterfaceController) {
    let pois = fetchNearbyRestaurants().map { r -> CPPointOfInterest in
        let poi = CPPointOfInterest(
            location: r.mapItem, title: r.name, subtitle: r.cuisine,
            summary: r.rating, detailTitle: r.name,
            detailSubtitle: r.priceRange,
            detailSummary: "Open until \(r.closingTime)",
            pinImage: UIImage(systemName: "fork.knife"))
        poi.primaryButton = CPTextButton(title: "Order",
                                         textStyle: .confirm) { _ in
            self.showMenu(for: r, interfaceController: interfaceController)
        }
        return poi
    }
    let template = CPPointOfInterestTemplate(
        title: "Restaurants", pointsOfInterest: pois, selectedIndex: 0)
    template.pointOfInterestDelegate = self
    interfaceController.pushTemplate(template, animated: true, completion: nil)
}

// Step 2: Menu list
func showMenu(for restaurant: Restaurant,
              interfaceController: CPInterfaceController) {
    let items = restaurant.menuItems.map { item in
        let li = CPListItem(text: item.name, detailText: item.formattedPrice)
        li.handler = { _, completion in
            self.addToOrder(item)
            self.showOrderSummary(interfaceController: interfaceController)
            completion()
        }
        return li
    }
    interfaceController.pushTemplate(
        CPListTemplate(title: restaurant.name,
                       sections: [CPListSection(items: items)]),
        animated: true, completion: nil)
}

// Step 3: Order confirmation via CPInformationTemplate
func showOrderSummary(interfaceController: CPInterfaceController) {
    let info = CPInformationTemplate(
        title: "Order Summary", layout: .leading,
        items: currentOrder.items.map {
            CPInformationItem(title: $0.name, detail: $0.formattedPrice)
        },
        actions: [
            CPTextButton(title: "Place Order", textStyle: .confirm) { _ in
                self.placeOrder() },
            CPTextButton(title: "Cancel", textStyle: .cancel) { _ in
                interfaceController.popToRootTemplate(animated: true,
                                                      completion: nil) }
        ])
    interfaceController.pushTemplate(info, animated: true, completion: nil)
}
```

## Session Configuration and Vehicle Limits

Query `CPSessionConfiguration` to adapt content to vehicle constraints. Retain the `CPSessionConfiguration` instance and implement `CPSessionConfigurationDelegate` to observe `sessionConfiguration(_:limitedUserInterfacesChanged:)` and `sessionConfiguration(_:contentStyleChanged:)` updates.

```swift
struct VehicleInterfaceLimits {
    let limitsKeyboard: Bool
    let limitsLists: Bool
    let maxItems: Int
    let maxSections: Int
}

@MainActor
func configureForVehicle(
    sessionConfig: CPSessionConfiguration
) -> VehicleInterfaceLimits {
    let limits = sessionConfig.limitedUserInterfaces
    return VehicleInterfaceLimits(
        limitsKeyboard: limits.contains(.keyboard),
        limitsLists: limits.contains(.lists),
        maxItems: CPListTemplate.maximumItemCount,
        maxSections: CPListTemplate.maximumSectionCount
    )
}
```

## Handling Multiple Scenes

Share one observable state object between the phone and CarPlay scene
delegates. Keep template changes and shared UI state on the main actor.

```swift
@MainActor
@Observable
final class AppState {
    static let shared = AppState()
    var currentPlaylist: Playlist?
    var isPlaying = false
}
```
