import CoreLocation

/// Follows the drive while another app is in front, when the page is asleep: knows how far along the route you are and which
/// instruction is due. While Rasta is on the screen it only keeps count, so nothing is said twice.
final class Guide {
    struct Say: Equatable { let text, lang: String }
    private struct Prompt { let from, to: Double; let key: String; let say: Say }

    private let points: [(lat: Double, lon: Double)]
    private let along: [Double]                         // metres from the start, per point
    private let prompts: [Prompt]
    private let lost: Say?
    private var done = Set<String>()
    private var segment = 0
    private var astray = 0

    private struct Turn { let at: Double, kind, road: String }
    private let turns: [Turn]
    private var times: [(at: Double, s: Double)]        // when each step is reached, in seconds from the start
    private let to: String
    /// How fast you are against what the route expects, as in Pace in web/app.js: for the next 4 km, and for the rest.
    private(set) var pace: (near: Double, far: Double) = (1, 1)
    private(set) var moved = false
    private var last: Date?
    private(set) var kept: Double?
    private var still = 0.0
    /// A demo drive has no positions: the page says how far it is, and behind other apps it goes on at the expected speed.
    let demo: Bool
    private(set) var metres = 0.0                       // from the start

    /// `route`: {coords: [[lat, lon]], says: [{at, end, key, text, lang}], lost: {text, lang},
    /// turns: [{at, kind, road}], times: [[metres, seconds]], to, demo} from Nav.script() in web/app.js
    init?(_ route: [String: Any]) {
        guard let coords = route["coords"] as? [[Double]], coords.count > 1 else { return nil }
        points = coords.map { (lat: $0[0], lon: $0[1]) }
        var total = 0.0, list = [0.0]
        for (a, b) in zip(points, points.dropFirst()) { total += Guide.gap(a, b).length; list.append(total) }
        along = list
        prompts = (route["says"] as? [[String: Any]] ?? []).compactMap { p in
            guard let from = p["at"] as? Double, let to = p["end"] as? Double, let key = p["key"] as? String, let say = Guide.say(p) else { return nil }
            return Prompt(from: from, to: to, key: key, say: say)
        }
        turns = (route["turns"] as? [[String: Any]] ?? []).compactMap { t in
            guard let at = t["at"] as? Double, let kind = t["kind"] as? String, let road = t["road"] as? String else { return nil }
            return Turn(at: at, kind: kind, road: road)
        }
        times = Guide.pairs(route["times"])
        to = route["to"] as? String ?? ""
        demo = route["demo"] as? Bool ?? false
        lost = (route["lost"] as? [String: Any]).flatMap(Guide.say)
        if let p = route["pace"] as? [Double], p.count == 2 { set(pace: p) }
    }

    private static func say(_ p: [String: Any]) -> Say? {
        guard let text = p["text"] as? String, let lang = p["lang"] as? String else { return nil }
        return Say(text: text, lang: lang)
    }

    /// From a to b in metres, east and north: over such distances the ground is flat.
    private static func gap(_ a: (lat: Double, lon: Double), _ b: (lat: Double, lon: Double)) -> (x: Double, y: Double, length: Double) {
        let x = (b.lon - a.lon) * 111_195 * cos(a.lat * .pi / 180), y = (b.lat - a.lat) * 111_195
        return (x, y, hypot(x, y))
    }

    /// The next position; returns what should be said now, if anything.
    func move(to fix: CLLocation) -> Say? {
        guard fix.horizontalAccuracy < 60 else { return nil }
        let say = move(lat: fix.coordinate.latitude, lon: fix.coordinate.longitude)
        if let last, fix.speed >= 0 { feed(speed: fix.speed, seconds: fix.timestamp.timeIntervalSince(last)) }
        last = fix.timestamp
        return say
    }

    func move(lat: Double, lon: Double) -> Say? {
        var best = Double.infinity, at = 0.0, hit = segment
        for i in max(0, segment - 3)..<min(points.count - 1, segment + 150) {
            let way = Guide.gap(points[i], points[i + 1]), p = Guide.gap(points[i], (lat: lat, lon: lon)), l2 = way.length * way.length
            let f = l2 > 0 ? min(1, max(0, (p.x * way.x + p.y * way.y) / l2)) : 0
            let d = hypot(p.x - f * way.x, p.y - f * way.y)
            if d < best { best = d; at = along[i] + f * (along[i + 1] - along[i]); hit = i }
        }
        astray = best > 45 ? astray + 1 : 0
        if best > 45 { return astray == 5 ? lost : nil }
        segment = hit
        return reach(at)
    }

    /// A demo drive behind another app: three times as fast as a real one, like on the screen.
    func pretend(seconds: Double) -> Say? {
        let now = time(at: metres) + 3 * seconds
        guard let i = times.indices.dropFirst().first(where: { times[$0].s >= now }) else { return reach(along.last ?? 0) }
        let a = times[i - 1], b = times[i]
        return reach(a.at + (b.at - a.at) * min(1, max(0, (now - a.s) / max(0.1, b.s - a.s))))
    }

    /// This many metres from the start; returns what should be said now, if anything.
    @discardableResult
    func reach(_ at: Double) -> Say? {
        metres = at
        guard let due = prompts.last(where: { $0.from <= at && at < $0.to && !done.contains($0.key) }) else { return nil }
        for p in prompts where p.from <= at { done.insert(p.key) }
        return due.say
    }

    private static func pairs(_ a: Any?) -> [(at: Double, s: Double)] {
        (a as? [[Double]] ?? []).filter { $0.count == 2 }.map { (at: $0[0], s: $0[1]) }
    }

    /// New live traffic for the rest of the road: it knows the jams, so your pace starts afresh.
    func set(times t: Any?) {
        let new = Guide.pairs(t)
        guard !new.isEmpty else { return }
        times = new
        pace = (near: 1, far: 1)
        kept = nil
    }

    func set(pace p: [Double]) {
        pace = (near: p[0], far: p[1])
        moved = moved || p != [1, 1]
    }

    func feed(speed: Double, seconds: Double) {
        let end = along.last ?? 0, a = max(0, min(metres, end) - 150), b = min(end, metres + 150)
        let expected = min(45, (b - a) / max(1, time(at: b) - time(at: a))), r = min(2.5, speed / max(1, expected))
        if speed > min(2, expected / 2) { moved = true }
        guard moved, seconds > 0 else { return }            // not on the way yet
        still = speed < min(1.5, expected / 4) ? still + min(seconds, 5) : 0
        func step(_ was: Double, _ tau: Double) -> Double { was + (r - was) * (1 - exp(-min(seconds, 5) / tau)) }
        pace = (near: min(1.8, max(0.35, step(pace.near, still > 90 ? 60 : still > 0 ? 300 : 45))), far: min(1.6, max(0.5, step(pace.far, still > 0 ? max(600, (times.last?.s ?? 0) - time(at: metres)) : 600))))
    }

    /// Seconds to the end; the arrival time stays put until it is 20 s out (a minute on a trip of hours), as in Nav.remaining() in web/app.js.
    private var left: Double {
        let now = Date().timeIntervalSince1970, raw = atPace
        if demo { return raw }
        if abs(now + raw - (kept ?? 0)) > min(max(20, raw / 200), raw / 6) { kept = now + raw }
        return max(0, (kept ?? 0) - now)
    }

    /// Seconds to the end at your pace.
    private var atPace: Double {
        let end = times.last?.s ?? 0, here = time(at: metres), soon = time(at: metres + 4000)
        return max(0, soon - here) / pace.near + max(0, end - soon) / pace.far
    }

    private func time(at m: Double) -> Double {
        guard let i = times.indices.dropFirst().first(where: { m <= times[$0].at }) else { return times.last?.s ?? 0 }
        let a = times[i - 1], b = times[i]
        return a.s + (b.s - a.s) * min(1, max(0, (m - a.at) / max(1, b.at - a.at)))
    }

    /// What the lock screen and the small window show.
    var ride: Ride {
        let end = along.last ?? 0, i = turns.firstIndex { $0.at > metres }
        let turn = i.map { turns[$0] } ?? Turn(at: end, kind: "arrive", road: "Destination")
        let ahead = max(0, turn.at - metres), left = self.left
        var ride = Ride()
        ride.kind = turn.kind
        let step = ahead < 1000 ? 10.0 : ahead < 10_000 ? 100 : 1000
        ride.metres = max(10, Int((ahead / step).rounded() * step))
        ride.road = turn.road
        if let i, i + 1 < turns.count, turns[i + 1].at - turn.at < 600 { ride.next = turns[i + 1].kind }
        ride.minutes = max(1, Int((left / 60).rounded()))
        ride.arrival = Date(timeIntervalSinceReferenceDate: ((Date().timeIntervalSinceReferenceDate + left) / 60).rounded() * 60)
        ride.km = max(0, ((end - metres) / 100).rounded() / 10)
        ride.done = end > 0 ? min(1, (metres / end * 100).rounded() / 100) : 0
        ride.lost = astray >= 5
        ride.arrived = end - metres < 25
        ride.to = to
        return ride
    }
}
