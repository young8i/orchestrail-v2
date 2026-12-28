import Cocoa
import WebKit

final class Bootstrap190: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    // Only a separately approved, system-trusted HTTPS IdP may leave the pinned origin.
    let identityHost: String? = {
        guard let host = try? String(contentsOfFile: "bootstrap-private/issuer-host", encoding: .utf8),
              host.range(of: #"^[a-z0-9][a-z0-9.-]+[.][a-z]+$"#, options: .regularExpression) != nil,
              !host.contains(".."), !host.contains("\n") else { return nil }
        return host
    }()
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 880, height: 560),
                          styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
    let browser: WKWebView = {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        return WKWebView(frame: .zero, configuration: config)
    }()
    func applicationDidFinishLaunching(_ notification: Notification) {
        window.title = "事项 190 · 独立建单"
        browser.navigationDelegate = self
        window.contentView = browser
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        browser.load(URLRequest(url: URL(string: "https://127.0.0.1:19447/")!))
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, url.scheme == "https", url.user == nil,
              url.password == nil, action.targetFrame?.isMainFrame == true
        else { decisionHandler(.cancel); return }
        if let host = identityHost, url.host == host, (url.port ?? 443) == 443 {
            decisionHandler(.allow)
            return
        }
        guard url.host == "127.0.0.1", url.port == 19447, action.request.httpMethod == "GET",
              (url.path == "/" && url.query == nil) ||
              (identityHost != nil && (url.path == "/v2/auth/oidc/callback" ||
              (url.path == "/v2/auth/oidc/start" && url.query == nil)))
        else { decisionHandler(.cancel); return }
        decisionHandler(.allow)
    }
    func webView(_ webView: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let protection = challenge.protectionSpace
        if let host = identityHost, protection.host == host, protection.port == 443,
           protection.authenticationMethod == NSURLAuthenticationMethodServerTrust {
            completionHandler(.performDefaultHandling, nil)
            return
        }
        guard protection.authenticationMethod == NSURLAuthenticationMethodServerTrust,
            protection.host == "127.0.0.1", protection.port == 19447,
            let trust = protection.serverTrust,
            let data = try? Data(contentsOf: URL(fileURLWithPath: "bootstrap-private/ca.der")),
            let cert = SecCertificateCreateWithData(nil, data as CFData),
            SecTrustSetAnchorCertificates(trust, [cert] as CFArray) == errSecSuccess,
            SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
            SecTrustSetNetworkFetchAllowed(trust, false) == errSecSuccess,
            SecTrustEvaluateWithError(trust, nil)
        else { completionHandler(.cancelAuthenticationChallenge, nil); return }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
}
let app = NSApplication.shared
let review = Bootstrap190()
app.delegate = review
app.setActivationPolicy(.regular)
app.run()
