import SwiftUI
import WebKit

/// The web view that shows the screens in web/.
struct MapScreen: UIViewRepresentable {
    static let home = URL(string: "http://127.0.0.1:8765/")!          // the port is fixed: saved places belong to this address
    let bridge: Bridge

    func makeCoordinator() -> Pages { Pages() }

    func makeUIView(context: Context) -> UIView {
        let setup = WKWebViewConfiguration()
        setup.userContentController.add(bridge, name: "rasta")
        setup.userContentController.addUserScript(WKUserScript(source: bridge.introduction, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        let view = WKWebView(frame: .zero, configuration: setup)
        view.navigationDelegate = context.coordinator
        view.uiDelegate = context.coordinator
        view.scrollView.contentInsetAdjustmentBehavior = .never       // the page keeps clear of the notch by itself
        view.scrollView.isScrollEnabled = false
        view.isOpaque = false
        view.backgroundColor = UIColor(named: "Launch")
        view.isInspectable = true
        bridge.page = view
        let whole = UIView(), small = bridge.show.screen       // the small window starts behind the page, where its turn card is
        small.frame = CGRect(origin: CGPoint(x: 8, y: 50), size: RideShow.size)
        view.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        whole.addSubview(small)
        whole.addSubview(view)
        let tour = ProcessInfo.processInfo.environment["RASTA_TOUR"].flatMap(Int.init)       // a test run started by the Mac (web/tour.js)
        view.load(URLRequest(url: tour.map { Self.home.appending(queryItems: [URLQueryItem(name: "tour", value: String($0))]) } ?? Self.home))
        return whole
    }

    func updateUIView(_ view: UIView, context: Context) {}
}

/// Links that lead out of the app, the page's questions, and recovery when iOS reclaims the page's memory.
final class Pages: NSObject, WKNavigationDelegate, WKUIDelegate {
    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping @MainActor (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, url.host != MapScreen.home.host, url.scheme != "about", url.scheme != "blob" else { return decisionHandler(.allow) }
        if action.targetFrame?.isMainFrame ?? true { UIApplication.shared.open(url) }          // phone numbers, web sites
        decisionHandler(.cancel)
    }

    func webView(_ view: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = action.request.url { UIApplication.shared.open(url) }
        return nil
    }

    func webViewWebContentProcessDidTerminate(_ view: WKWebView) { view.load(URLRequest(url: MapScreen.home)) }       // a drive under way resumes by itself

    func webView(_ view: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        DispatchQueue.global().async {
            EngineServe()
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { view.load(URLRequest(url: MapScreen.home)) }
        }
    }

    func webView(_ view: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor () -> Void) {
        let box = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        box.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler() })
        if !show(box, over: view) { completionHandler() }
    }

    func webView(_ view: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor (Bool) -> Void) {
        let box = UIAlertController(title: nil, message: message, preferredStyle: .alert)
        box.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in completionHandler(false) })
        box.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler(true) })
        if !show(box, over: view) { completionHandler(false) }
    }

    func webView(_ view: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping @MainActor (String?) -> Void) {
        let box = UIAlertController(title: prompt, message: nil, preferredStyle: .alert)
        box.addTextField { $0.text = defaultText; $0.autocapitalizationType = .sentences }
        box.addAction(UIAlertAction(title: "Cancel", style: .cancel) { _ in completionHandler(nil) })
        box.addAction(UIAlertAction(title: "OK", style: .default) { _ in completionHandler(box.textFields?.first?.text) })
        if !show(box, over: view) { completionHandler(nil) }
    }

    @discardableResult
    private func show(_ box: UIViewController, over view: UIView) -> Bool {
        guard let root = view.window?.rootViewController, root.presentedViewController == nil else { return false }
        root.present(box, animated: true)
        return true
    }
}
