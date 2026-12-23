import ActivityKit
import SwiftUI
import WidgetKit

/// The card on the lock screen while you drive. The app keeps it up to date (App/RideShow.swift).
@main
struct RideCard: Widget {
    var body: some WidgetConfiguration {
        ActivityConfiguration(for: RideAttributes.self) { context in
            RideView(ride: context.state).activityBackgroundTint(RideView.ink).activitySystemActionForegroundColor(.white)
        } dynamicIsland: { context in         // not on an iPhone 12, but iOS asks for it
            DynamicIsland {
                DynamicIslandExpandedRegion(.bottom) { RideView(ride: context.state) }
            } compactLeading: {
                Arrow(kind: context.state.kind).fill(.white).frame(width: 22, height: 22)
            } compactTrailing: {
                Text(context.state.title).monospacedDigit()
            } minimal: {
                Arrow(kind: context.state.kind).fill(.white).frame(width: 20, height: 20)
            }
        }
    }
}
