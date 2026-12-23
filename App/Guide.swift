import CoreLocation

/// Follows the drive while another app is in front, when the page is asleep: knows how far along the route you are and which
/// instruction is due. While Rasta is on the screen it only keeps count, so nothing is said twice.
final class Guide {
    struct Say: Equatable { let text, lang: String }
    private struct Prompt { let from, to: Double; let key: String; let say: Say }

    private let points: [(x: Double, y: Double)]        // metres
    private let along: [Double]                         // metres from the start, per point
    private let prompts: [Prompt]
    private let lost: Say?
    private var done = Set<String>()
    private var segment = 0
    private var astray = 0

    /// `route`: {coords: [[lat, lon]], says: [{at, end, key, text, lang}], lost: {text, lang}} from Nav.script() in web/app.js
    init?(_ route: [String: Any]) {
        guard let coords = route["coords"] as? [[Double]], coords.count > 1 else { return nil }
        points = coords.map { Guide.flat($0[0], $0[1]) }
        var total = 0.0, list = [0.0]
        for (a, b) in zip(points, points.dropFirst()) { total += hypot(b.x - a.x, b.y - a.y); list.append(total) }
        along = list
        prompts = (route["says"] as? [[String: Any]] ?? []).compactMap { p in
            guard let from = p["at"] as? Double, let to = p["end"] as? Double, let key = p["key"] as? String, let say = Guide.say(p) else { return nil }
            return Prompt(from: from, to: to, key: key, say: say)
        }
        lost = (route["lost"] as? [String: Any]).flatMap(Guide.say)
    }

    private static func say(_ p: [String: Any]) -> Say? {
        guard let text = p["text"] as? String, let lang = p["lang"] as? String else { return nil }
        return Say(text: text, lang: lang)
    }

    private static func flat(_ lat: Double, _ lon: Double) -> (x: Double, y: Double) { (lon * 92_620, lat * 111_320) }

    /// The next position; returns what should be said now, if anything.
    func move(to fix: CLLocation) -> Say? {
        guard fix.horizontalAccuracy < 60 else { return nil }
        return move(lat: fix.coordinate.latitude, lon: fix.coordinate.longitude)
    }

    func move(lat: Double, lon: Double) -> Say? {
        let p = Guide.flat(lat, lon)
        var best = Double.infinity, at = 0.0, hit = segment
        for i in max(0, segment - 3)..<min(points.count - 1, segment + 150) {
            let a = points[i], dx = points[i + 1].x - a.x, dy = points[i + 1].y - a.y, l2 = dx * dx + dy * dy
            let f = l2 > 0 ? min(1, max(0, ((p.x - a.x) * dx + (p.y - a.y) * dy) / l2)) : 0
            let d = hypot(p.x - a.x - f * dx, p.y - a.y - f * dy)
            if d < best { best = d; at = along[i] + f * (along[i + 1] - along[i]); hit = i }
        }
        astray = best > 45 ? astray + 1 : 0
        if best > 45 { return astray == 5 ? lost : nil }
        segment = hit
        guard let due = prompts.last(where: { $0.from <= at && at < $0.to && !done.contains($0.key) }) else { return nil }
        for p in prompts where p.from <= at { done.insert(p.key) }
        return due.say
    }
}
