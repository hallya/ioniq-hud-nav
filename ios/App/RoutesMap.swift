import MapKit
import SwiftUI

/// The ways to go, the best one in front, with its charging stops. It does
/// not move: it lies in a list that scrolls.
struct RoutesMap: View {
    let ways: [RoutePlanner.Way]

    var body: some View {
        Map(interactionModes: []) {
            ForEach(ways.reversed()) { way in
                MapPolyline(coordinates: way.line)
                    .stroke(way.id == 0 ? Color.blue : Color.gray, lineWidth: way.id == 0 ? 5 : 3)
            }
            ForEach(ways.first?.stops ?? []) { stop in
                Marker(stop.name, systemImage: "bolt.fill", coordinate: stop.at)
            }
        }
        .frame(height: 320)
        .accessibilityIdentifier("routesMap")
    }
}
