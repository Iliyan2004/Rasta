import ActivityKit
import SwiftUI

/// What the card on the lock screen and the small window over other apps show of a drive. Belongs to the app and to the card (Card/).
struct RideAttributes: ActivityAttributes {
    struct ContentState: Codable, Hashable {
        var kind = "straight"           // the next turn: a name in Arrow.shapes
        var metres = 0                  // to that turn, rounded as it is shown
        var road = ""
        var next: String?               // the turn right after it
        var minutes = 0                 // to the end
        var arrival = Date()
        var km = 0.0
        var done = 0.0                  // part of the way, 0 to 1
        var lost = false
        var arrived = false
        var to = ""
    }
}
typealias Ride = RideAttributes.ContentState

extension Ride {
    /// The same wording as in the app: "3hrs 10mins"; a colon is only for a time of day.
    var timeLeft: String {
        func part(_ n: Int, _ unit: String) -> String? { n > 0 ? "\(n)\(unit)\(n > 1 ? "s" : "")" : nil }
        return [part(minutes / 60, "hr"), part(minutes % 60, "min")].compactMap { $0 }.joined(separator: " ")
    }
    var distance: String { metres < 1000 ? "\(metres) m" : String(format: metres < 10_000 ? "%.1f km" : "%.0f km", Double(metres) / 1000) }
    var way: String { String(format: km < 10 ? "%.1f km" : "%.0f km", km) }
    var title: String { arrived ? "Arrived" : lost ? "Off the route" : distance }
    var detail: String { arrived ? to : lost ? "Open Rasta for a new one" : road }
}

/// The arrows of the app (ICON in web/app.js), arcs written as curves.
struct Arrow: Shape {
    let kind: String

    func path(in box: CGRect) -> Path {
        let words = (Self.shapes[kind] ?? Self.shapes["straight"]!).split(separator: " ")
        var path = Path(), at = 0
        func point() -> CGPoint {
            defer { at += 2 }
            return CGPoint(x: box.minX + (Double(words[at]) ?? 0) / 24 * box.width, y: box.minY + (Double(words[at + 1]) ?? 0) / 24 * box.height)
        }
        while at < words.count {
            let what = words[at]
            at += 1
            switch what {
            case "M": path.move(to: point())
            case "L": path.addLine(to: point())
            case "C":
                let a = point(), b = point()
                path.addCurve(to: point(), control1: a, control2: b)
            default: path.closeSubpath()
            }
        }
        return path
    }

    static let shapes: [String: String] = [
        "straight": "M 12 2 L 18 8 L 14 8 L 14 22 L 10 22 L 10 8 L 6 8 Z",
        "flyover": "M 12 2 L 17 7 L 13.5 7 L 13.5 12 L 10.5 12 L 10.5 7 L 7 7 Z M 2 19 C 5 13.5 19 13.5 22 19 L 22 21.5 C 19 16.5 5 16.5 2 21.5 Z",
        "underpass": "M 2 4.5 C 5 9.5 19 9.5 22 4.5 L 22 7 C 19 12.5 5 12.5 2 7 Z M 12 22 L 7 17 L 10.5 17 L 10.5 12 L 13.5 12 L 13.5 17 L 17 17 Z",
        "right": "M 4 22 L 4 12 C 4 11.3 4.18 10.61 4.54 10 C 4.89 9.39 5.39 8.89 6 8.54 C 6.61 8.18 7.3 8 8 8 L 16 8 L 16 4 L 22 10 L 16 16 L 16 12 L 8 12 L 8 22 Z",
        "left": "M 20 22 L 20 12 C 20 11.3 19.82 10.61 19.46 10 C 19.11 9.39 18.61 8.89 18 8.54 C 17.39 8.18 16.7 8 16 8 L 8 8 L 8 4 L 2 10 L 8 16 L 8 12 L 16 12 L 16 22 Z",
        "uturn": "M 8 22 L 8 9 C 8 8.12 8.23 7.26 8.67 6.5 C 9.11 5.74 9.74 5.11 10.5 4.67 C 11.26 4.23 12.12 4 13 4 C 13.88 4 14.74 4.23 15.5 4.67 C 16.26 5.11 16.89 5.74 17.33 6.5 C 17.77 7.26 18 8.12 18 9 L 18 14 L 21 14 L 16 20 L 11 14 L 14 14 L 14 9 C 14 8.82 13.95 8.65 13.87 8.5 C 13.78 8.35 13.65 8.22 13.5 8.13 C 13.35 8.05 13.18 8 13 8 C 12.82 8 12.65 8.05 12.5 8.13 C 12.35 8.22 12.22 8.35 12.13 8.5 C 12.05 8.65 12 8.82 12 9 L 12 22 Z",
        "slight_right": "M 7 22 L 7 13.5 L 13.2 7.3 L 9 7.3 L 9 3 L 20 3 L 20 14 L 16 14 L 16 10 L 11 15 L 11 22 Z",
        "slight_left": "M 17 22 L 17 13.5 L 10.8 7.3 L 15 7.3 L 15 3 L 4 3 L 4 14 L 8 14 L 8 10 L 13 15 L 13 22 Z",
        "roundabout": "M 10 22 L 10 17.7 C 9 17.36 8.11 16.77 7.42 15.98 C 6.73 15.19 6.25 14.23 6.04 13.2 C 5.84 12.17 5.9 11.1 6.24 10.11 C 6.57 9.11 7.16 8.22 7.95 7.52 C 8.74 6.83 9.69 6.35 10.72 6.14 C 11.75 5.93 12.82 5.99 13.82 6.32 C 14.82 6.66 15.71 7.24 16.41 8.03 C 17.11 8.82 17.59 9.77 17.8 10.8 L 20.8 10 L 17 15.5 L 11.7 11.8 L 14.6 11.4 C 14.51 10.89 14.29 10.41 13.96 10.01 C 13.62 9.61 13.19 9.3 12.71 9.11 C 12.22 8.93 11.69 8.88 11.18 8.96 C 10.67 9.04 10.18 9.25 9.78 9.58 C 9.37 9.9 9.05 10.32 8.86 10.81 C 8.67 11.29 8.6 11.82 8.67 12.33 C 8.74 12.85 8.95 13.33 9.27 13.75 C 9.58 14.16 10 14.48 10.48 14.69 C 10.96 14.89 11.48 14.96 12 14.9 L 14 15.2 L 14 22 Z",
        "arrive": "M 12 2 C 10.77 2 9.56 2.32 8.5 2.94 C 7.44 3.55 6.55 4.44 5.94 5.5 C 5.32 6.56 5 7.77 5 9 C 5 14 12 22 12 22 C 12 22 19 14 19 9 C 19 7.77 18.68 6.56 18.06 5.5 C 17.45 4.44 16.56 3.55 15.5 2.94 C 14.44 2.32 13.23 2 12 2 Z M 12 11.5 C 11.56 11.5 11.13 11.38 10.75 11.17 C 10.37 10.95 10.05 10.63 9.83 10.25 C 9.62 9.87 9.5 9.44 9.5 9 C 9.5 8.56 9.62 8.13 9.83 7.75 C 10.05 7.37 10.37 7.05 10.75 6.83 C 11.13 6.62 11.56 6.5 12 6.5 C 12.44 6.5 12.87 6.62 13.25 6.83 C 13.63 7.05 13.95 7.37 14.17 7.75 C 14.38 8.13 14.5 8.56 14.5 9 C 14.5 9.44 14.38 9.87 14.17 10.25 C 13.95 10.63 13.63 10.95 13.25 11.17 C 12.87 11.38 12.44 11.5 12 11.5 Z",
    ]
}

/// The turn, and under it the rest of the way.
struct RideView: View {
    let ride: Ride
    static let ink = Color(red: 16 / 255, green: 25 / 255, blue: 54 / 255)
    private static let cobalt = Color(red: 125 / 255, green: 151 / 255, blue: 1), green = Color(red: 61 / 255, green: 220 / 255, blue: 151 / 255)

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack(spacing: 12) {
                Arrow(kind: ride.arrived ? "arrive" : ride.lost ? "uturn" : ride.kind).fill(.white).frame(width: 54, height: 54)
                VStack(alignment: .leading, spacing: 1) {
                    Text(ride.title).font(.system(size: 34, weight: .heavy, design: .rounded)).monospacedDigit()
                    Text(ride.detail).font(.system(size: 18, weight: .semibold, design: .rounded)).opacity(0.9)
                }.lineLimit(1).minimumScaleFactor(0.7)
                Spacer(minLength: 0)
                if let next = ride.next, !ride.lost, !ride.arrived {
                    VStack(spacing: 2) {
                        Text("Then").font(.system(size: 13, weight: .semibold, design: .rounded))
                        Arrow(kind: next).fill(.white).frame(width: 26, height: 26)
                    }.opacity(0.75)
                }
            }
            GeometryReader { space in
                ZStack(alignment: .leading) {
                    Capsule().fill(.white.opacity(0.2))
                    Capsule().fill(Self.cobalt).frame(width: max(6, space.size.width * ride.done))
                }
            }.frame(height: 6)
            HStack {
                if ride.arrived {
                    Text("Open Rasta to finish")
                } else {
                    Text(ride.timeLeft).foregroundStyle(Self.green)
                    Spacer()
                    Text(ride.arrival, format: .dateTime.hour().minute())
                    Spacer()
                    Text(ride.way)
                }
            }.font(.system(size: 17, weight: .bold, design: .rounded)).monospacedDigit().lineLimit(1)
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 16).padding(.vertical, 13)
    }
}
