import AuthenticationServices
import CryptoKit
import UIKit

/// Signing in with Google. Google refuses to do it inside an app's own web page, so iOS shows it in a safe sheet of its own;
/// Rasta never sees the password, only Google's signed note saying who it is, which the page hands to the shared server (web/cloud.js).
@MainActor
final class Login: NSObject, ASWebAuthenticationPresentationContextProviding {
    private var session: ASWebAuthenticationSession?
    private weak var window: UIWindow?

    struct Failed: Error { let why: String }

    /// client: the iOS client ID of the Firebase project ("….apps.googleusercontent.com").
    func google(client: String, over window: UIWindow?) async throws -> String {
        self.window = window
        let scheme = client.split(separator: ".").reversed().joined(separator: "."), back = scheme + ":/oauth2redirect"
        let secret = Self.random(), state = Self.random()
        var page = URLComponents(string: "https://accounts.google.com/o/oauth2/v2/auth")!
        page.queryItems = ["client_id": client, "redirect_uri": back, "response_type": "code", "scope": "openid email profile", "state": state,
                           "code_challenge": Self.text(Data(SHA256.hash(data: Data(secret.utf8)))), "code_challenge_method": "S256", "prompt": "select_account"]
            .map { URLQueryItem(name: $0.key, value: $0.value) }
        let answer: URL = try await withCheckedThrowingContinuation { done in
            var waiting = true
            let end = { (result: Result<URL, Error>) in if waiting { waiting = false; done.resume(with: result) } }      // once, whoever comes first
            let session = ASWebAuthenticationSession(url: page.url!, callbackURLScheme: scheme) { url, error in
                if let url { end(.success(url)) } else { end(.failure(Failed(why: (error as? ASWebAuthenticationSessionError)?.code == .canceledLogin ? "cancelled" : "no answer"))) }
            }
            session.presentationContextProvider = self
            self.session = session
            if !session.start() { end(.failure(Failed(why: "no answer"))) }
        }
        session = nil
        let got = URLComponents(url: answer, resolvingAgainstBaseURL: false)?.queryItems ?? []
        let value = { (name: String) in got.first { $0.name == name }?.value }
        guard value("state") == state, let code = value("code") else { throw Failed(why: value("error") == "access_denied" ? "cancelled" : "refused") }

        var ask = URLRequest(url: URL(string: "https://oauth2.googleapis.com/token")!)
        ask.httpMethod = "POST"
        ask.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        var form = URLComponents()
        form.queryItems = ["client_id": client, "code": code, "code_verifier": secret, "grant_type": "authorization_code", "redirect_uri": back].map { URLQueryItem(name: $0.key, value: $0.value) }
        ask.httpBody = form.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B").data(using: .utf8)
        let (data, _) = try await URLSession.shared.data(for: ask)
        guard let proof = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["id_token"] as? String else { throw Failed(why: "refused") }
        return proof
    }

    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor { window ?? ASPresentationAnchor() }

    private static func text(_ data: Data) -> String { data.base64EncodedString().replacingOccurrences(of: "+", with: "-").replacingOccurrences(of: "/", with: "_").replacingOccurrences(of: "=", with: "") }
    private static func random() -> String { text(Data((0..<48).map { _ in UInt8.random(in: 0...255) })) }
}
