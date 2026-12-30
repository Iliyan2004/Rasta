import AVFoundation
import Combine
import CoreLocation
import UserNotifications
import WebKit

/// What the screens may ask of the iPhone. The page's side is web/native.js; each message is {what: ..., ...}.
@MainActor
final class Bridge: NSObject, ObservableObject {
    @Published var dark: Bool?
    weak var page: WKWebView?
    /// Is Rasta on the screen? If not, the page sleeps and Guide speaks the turns.
    var front = true {
        didSet {
            unanswered = 0
            if let guide { show.update(guide.ride, front: front, now: true) }
            guard front else { return }
            show.fold()
            if let guide { page?.evaluateJavaScript(guide.demo ? "Nav.simTo && Nav.simTo(\(guide.metres))" : "Object.assign(Pace, {near: \(guide.pace.near), far: \(guide.pace.far), moved: \(guide.moved)}); if (Nav.active && \(guide.kept ?? 0)) Nav.kept = {route: Nav.route, at: \(guide.kept ?? 0)}") }
            if let fix = lastFix { send(fix) }
        }
    }
    let show = RideShow()

    /// Goes up when the page has hung and MapScreen should make a new one.
    @Published private(set) var attempt = 0
    private var unanswered = 0

    private let location = CLLocationManager()
    private let voice = Voice()
    private let login = Login()
    private var guide: Guide?
    private var lastFix: CLLocation?

    override init() {
        super.init()
        location.delegate = self
        location.activityType = .automotiveNavigation
        location.pausesLocationUpdatesAutomatically = false
        UNUserNotificationCenter.current().delegate = self
        Timer.scheduledTimer(withTimeInterval: 4, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.check() } }
        Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { [weak self] _ in MainActor.assumeIsolated { self?.pretend() } }
    }

    /// The map can lock up inside WebKit, where the page can't help itself: after 16 s without an answer it is replaced.
    private func check() {
        // an open question box also keeps the page from answering
        guard front, let page, page.window?.rootViewController?.presentedViewController == nil else { unanswered = 0; return }
        if unanswered >= 4 { unanswered = 0; attempt += 1; return }
        unanswered += 1
        page.evaluateJavaScript("1") { [weak self, weak page] _, _ in if let self, page === self.page { self.unanswered = 0 } }
    }

    /// Told to the page before it loads: which voices this iPhone has.
    var introduction: String { "window.RASTA = {urdu: \(Voice.has("ur")), hindi: \(Voice.has("hi"))}" }

    private func locate() {
        location.desiredAccuracy = guide == nil ? kCLLocationAccuracyBest : kCLLocationAccuracyBestForNavigation
        if location.authorizationStatus == .notDetermined { location.requestWhenInUseAuthorization() } else { location.startUpdatingLocation() }
        if front, let fix = lastFix { send(fix) }                     // it may have come before the page was there
    }

    /// A drive starts (route) or ends (nil): keep the screen on, and location running behind other apps.
    private func drive(_ route: [String: Any]?) {
        guide = route.flatMap(Guide.init)
        UIApplication.shared.isIdleTimerDisabled = guide != nil || ProcessInfo.processInfo.environment["RASTA_TOUR"] != nil      // a test run too
        let allowed = [.authorizedWhenInUse, .authorizedAlways].contains(location.authorizationStatus)
        location.allowsBackgroundLocationUpdates = guide != nil && allowed
        location.showsBackgroundLocationIndicator = guide != nil
        let floating = guide != nil && route?["window"] as? Bool != false
        voice.floating = floating
        if let guide { show.start(guide.ride, floating: floating) } else { show.stop() }
        locate()
    }

    /// A demo drive goes on behind other apps.
    private func pretend() {
        guard !front, let guide, guide.demo else { return }
        if let say = guide.pretend(seconds: 1) { voice.say(say.text, in: say.lang) }
        show.update(guide.ride, front: false)
    }

    private func send(_ fix: CLLocation) {
        let moving = fix.speed > 1 && fix.course >= 0 && fix.courseAccuracy >= 0
        page?.evaluateJavaScript("""
            typeof Native === "object" && Native.fix({lat: \(fix.coordinate.latitude), lon: \(fix.coordinate.longitude), accuracy: \(fix.horizontalAccuracy), \
            heading: \(moving ? String(fix.course) : "null"), speed: \(fix.speed >= 0 ? String(fix.speed) : "null")})
            """)
    }

    private func share(_ message: [String: Any]) {
        var items: [Any] = []
        if let text = message["text"] as? String { items.append(text) }
        if let link = message["url"] as? String, let url = URL(string: link) { items.append(url) }
        guard !items.isEmpty, let root = page?.window?.rootViewController else { return }
        let sheet = UIActivityViewController(activityItems: items, applicationActivities: nil)
        root.present(sheet, animated: true)
    }

    private func signIn(_ client: String) {
        Task {
            var out: [String: String]
            do { out = ["proof": try await login.google(client: client, over: page?.window)] } catch { out = ["error": (error as? Login.Failed)?.why ?? "no internet"] }
            guard let json = try? JSONSerialization.data(withJSONObject: out), let text = String(data: json, encoding: .utf8) else { return }
            _ = try? await page?.evaluateJavaScript("Native.signed(\(text)); 0")
        }
    }

    /// One reminder at a time; without a text the current one is taken back.
    private func remind(_ message: [String: Any]) {
        let center = UNUserNotificationCenter.current()
        center.removePendingNotificationRequests(withIdentifiers: ["reminder"])
        guard let text = message["text"] as? String, let at = message["at"] as? Double else { return }
        center.requestAuthorization(options: [.alert, .sound]) { granted, _ in
            guard granted else { return }
            let note = UNMutableNotificationContent()
            note.title = "Rasta"; note.body = text; note.sound = .default
            let wait = UNTimeIntervalNotificationTrigger(timeInterval: max(1, at - Date().timeIntervalSince1970), repeats: false)
            center.add(UNNotificationRequest(identifier: "reminder", content: note, trigger: wait))
        }
    }
}

extension Bridge: WKScriptMessageHandler {
    func userContentController(_ controller: WKUserContentController, didReceive message: WKScriptMessage) {
        guard let m = message.body as? [String: Any], let what = m["what"] as? String else { return }
        switch what {
        case "locate": locate()
        case "drive": drive(m["route"] as? [String: Any])
        case "at": if front, let guide, guide.demo, let s = m["s"] as? Double { if let p = m["pace"] as? [Double], p.count == 2 { guide.set(pace: p) }; guide.reach(s); show.update(guide.ride, front: true) }
        case "times": if let guide { guide.set(times: m["times"]); show.update(guide.ride, front: front) }
        case "speak": if front, let text = m["text"] as? String { voice.say(text, in: m["lang"] as? String ?? "en-GB") }
        case "share": share(m)
        case "login": if let client = m["client"] as? String { signIn(client) }
        case "remind": remind(m)
        case "theme": dark = m["dark"] as? Bool
        default: break
        }
    }
}

extension Bridge: CLLocationManagerDelegate {
    nonisolated func locationManagerDidChangeAuthorization(_ manager: CLLocationManager) {
        MainActor.assumeIsolated { if manager.authorizationStatus != .notDetermined { manager.startUpdatingLocation() } }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didUpdateLocations fixes: [CLLocation]) {
        MainActor.assumeIsolated {
            guard let fix = fixes.last, fix.horizontalAccuracy >= 0 else { return }
            lastFix = fix
            var say: Guide.Say?
            if let guide, !guide.demo { say = guide.move(to: fix); show.update(guide.ride, front: front) }
            if front { send(fix) } else if let say { voice.say(say.text, in: say.lang) }
        }
    }

    nonisolated func locationManager(_ manager: CLLocationManager, didFailWithError error: Error) {}       // no fix yet: the page keeps waiting
}

extension Bridge: UNUserNotificationCenterDelegate {
    nonisolated func userNotificationCenter(_ center: UNUserNotificationCenter, willPresent notification: UNNotification) async -> UNNotificationPresentationOptions { [.banner, .sound] }
}

/// Speaks over music and podcasts, turning them down for as long as it takes.
@MainActor
final class Voice: NSObject, AVSpeechSynthesizerDelegate {
    private let speaker = AVSpeechSynthesizer()

    override init() {
        super.init()
        speaker.delegate = self
        loud()
    }

    private func loud() { try? AVAudioSession.sharedInstance().setCategory(.playback, mode: .voicePrompt, options: [.duckOthers, .interruptSpokenAudioAndMixWithOthers]) }

    /// iOS opens the small window only for an app that is playing something: between two instructions that is silence, which leaves music as it is.
    var floating = false { didSet { if floating != oldValue, !speaker.isSpeaking { rest() } } }

    private func rest() {
        let sound = AVAudioSession.sharedInstance()
        try? sound.setActive(false, options: .notifyOthersOnDeactivation)
        guard floating else { return loud() }
        try? sound.setCategory(.playback, mode: .default, options: .mixWithOthers)
        try? sound.setActive(true)
    }

    static func has(_ language: String) -> Bool { AVSpeechSynthesisVoice.speechVoices().contains { $0.language.hasPrefix(language + "-") } }

    /// The best voice installed for the language: exact region first, then quality.
    private static func best(_ lang: String) -> AVSpeechSynthesisVoice? {
        AVSpeechSynthesisVoice.speechVoices().filter { $0.language.prefix(2) == lang.prefix(2) && !$0.voiceTraits.contains(.isNoveltyVoice) }
            .max { ($0.language == lang ? 1 : 0, $0.quality.rawValue) < ($1.language == lang ? 1 : 0, $1.quality.rawValue) }
    }

    func say(_ text: String, in lang: String) {
        loud()
        try? AVAudioSession.sharedInstance().setActive(true)
        speaker.stopSpeaking(at: .immediate)
        let words = AVSpeechUtterance(string: text)
        words.voice = Self.best(lang)
        speaker.speak(words)
    }

    nonisolated func speechSynthesizer(_ speaker: AVSpeechSynthesizer, didFinish words: AVSpeechUtterance) {
        DispatchQueue.main.async {
            MainActor.assumeIsolated { if !self.speaker.isSpeaking { self.rest() } }
        }
    }
}
