import Cocoa
import WebKit

final class Review190: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 880, height: 560),
                          styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
    let browser: WKWebView = {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        return WKWebView(frame: .zero, configuration: config)
    }()
    func applicationDidFinishLaunching(_ notification: Notification) {
        window.title = "事项 190 · 仅限独立安全员"
        browser.navigationDelegate = self
        window.contentView = browser
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        browser.load(URLRequest(url: URL(string: "https://127.0.0.1:19446/")!))
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, url.scheme == "https", url.host == "127.0.0.1",
            url.port == 19446, url.user == nil, url.password == nil,
            action.request.httpMethod == "GET", action.targetFrame?.isMainFrame == true,
            ["/", "/v2/auth/oidc/start", "/v2/review"].contains(url.path), url.query == nil
        else { decisionHandler(.cancel); return }
        decisionHandler(.allow)
    }
    func webView(_ webView: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let protection = challenge.protectionSpace
        guard protection.authenticationMethod == NSURLAuthenticationMethodServerTrust,
            protection.host == "127.0.0.1", protection.port == 19446,
            let trust = protection.serverTrust,
            let data = try? Data(contentsOf: URL(fileURLWithPath: "portal-190-private/ca.der")),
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
let review = Review190()
app.delegate = review
app.setActivationPolicy(.regular)
app.run()
