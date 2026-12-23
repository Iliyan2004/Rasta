import SwiftUI

/// Rasta for iPhone. The routing engine and the whole city are inside the app; the screens (web/) are shown in a web view that
/// talks to the engine on this phone, and Bridge.swift gives them the iPhone's location, voice, sharing and reminders.
@main
struct RastaApp: App {
    @StateObject private var model = AppModel()
    @Environment(\.scenePhase) private var phase

    var body: some Scene {
        WindowGroup {
            ZStack {
                Color("Launch").ignoresSafeArea()
                if let problem = model.problem {
                    VStack(spacing: 12) {
                        Text("Rasta could not start").font(.headline)
                        Text(problem).font(.footnote).foregroundStyle(.secondary).multilineTextAlignment(.center).textSelection(.enabled)
                    }.padding(32)
                } else if model.ready {
                    MapScreen(bridge: model.bridge).id(model.bridge.attempt).ignoresSafeArea()
                } else {
                    VStack(spacing: 16) {
                        Text("Rasta").font(.system(size: 44, weight: .heavy, design: .rounded))
                        ProgressView()
                    }
                }
            }
            .preferredColorScheme(model.bridge.dark.map { $0 ? .dark : .light })
            .onChange(of: phase) { _, now in model.moved(to: now) }
        }
    }
}

@MainActor
final class AppModel: ObservableObject {
    @Published var ready = false
    @Published var problem: String?
    let bridge = Bridge()
    private var watch: Any?

    init() {
        watch = bridge.objectWillChange.sink { [weak self] _ in self?.objectWillChange.send() }
        let files = FileManager.default
        let folder = files.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appendingPathComponent("Rasta")
        let cache = files.urls(for: .cachesDirectory, in: .userDomainMask)[0].appendingPathComponent("python")
        try? files.createDirectory(at: folder, withIntermediateDirectories: true)
        let data = Bundle.main.resourceURL!.appendingPathComponent("data").path
        let start = Thread { [weak self] in
            let problem = EngineStart(data, folder.path, cache.path)
            DispatchQueue.main.async { self?.problem = problem; self?.ready = problem == nil }
        }
        start.stackSize = 16 << 20            // Python needs more than the 512 KB a background thread gets here
        start.qualityOfService = .userInitiated
        start.start()
    }

    func moved(to phase: ScenePhase) {
        switch phase {
        case .active where ready:
            DispatchQueue.global(qos: .userInitiated).async {
                EngineServe()
                DispatchQueue.main.async { self.bridge.front = true }
            }
        case .background: bridge.front = false
        default: break
        }
    }
}
