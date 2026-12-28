import Cocoa
import WebKit
import LocalAuthentication
import CryptoKit

// Dedicated nonpersistent browser. No system trust or keychain changes.
final class Owner: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    let root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 980, height: 720),
                          styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
    let view: WKWebView = {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        #if DRILL190
        config.defaultWebpagePreferences.allowsContentJavaScript = false
        #endif
        return WKWebView(frame: .zero, configuration: config)
    }()

    func applicationDidFinishLaunching(_ notification: Notification) {
        window.title = "Orchestrail · mn01 · mall-core / wang"
        window.contentView = view
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        view.navigationDelegate = self
        #if DRILL190
        window.title = "事项 190 · 仅新建草稿"
        view.load(URLRequest(url: URL(string: "https://127.0.0.1:19444/v2/auth/oidc/start")!))
        #else
        view.load(URLRequest(url: URL(string: "https://127.0.0.1:19444/")!))
        #endif
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func webView(_ webView: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              space.host == "127.0.0.1", [19444,19445].contains(space.port),
              let trust = space.serverTrust,
              let data = try? Data(contentsOf: root.appendingPathComponent("ca.der")),
              let ca = SecCertificateCreateWithData(nil, data as CFData),
              SecTrustSetAnchorCertificates(trust, [ca] as CFArray) == errSecSuccess,
              SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
              SecTrustSetNetworkFetchAllowed(trust, false) == errSecSuccess,
              SecTrustEvaluateWithError(trust, nil)
        else { completionHandler(.cancelAuthenticationChallenge, nil); return }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }

    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, url.scheme == "https", url.host == "127.0.0.1",
              url.user == nil, url.password == nil, [19444,19445].contains(url.port ?? 0),
              action.targetFrame?.isMainFrame == true else { decisionHandler(.cancel); return }
        #if DRILL190
        if url.port == 19444 {
            if url.path == "/" {
                decisionHandler(.cancel)
                if url.query == nil {
                    webView.load(URLRequest(url: URL(string: "https://127.0.0.1:19444/v2/health")!))
                } else { NSApp.terminate(nil) }
                return
            }
            guard action.request.httpMethod == "GET",
                  ["/v2/auth/oidc/start", "/v2/auth/oidc/callback", "/v2/health"].contains(url.path)
            else { decisionHandler(.cancel); return }
        }
        #endif
        if url.port == 19445 && url.path.hasPrefix("/presence/") && action.request.httpMethod == "GET" {
            decisionHandler(.cancel)
            let origin = action.sourceFrame.securityOrigin
            let challenge = url.lastPathComponent
            guard origin.protocol == "https", origin.host == "127.0.0.1", origin.port == 19445,
                  action.navigationType == .linkActivated, url.query == nil,
                  challenge.range(of: "^[A-Za-z0-9_-]{43}$", options: .regularExpression) != nil else { return }
            let context = LAContext()
            context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: "登记并登录 mn01 试点 wang，仅限 mall-core") {
                success, _ in
                guard success else { return }
                DispatchQueue.main.async {
                    let wrapped = self.root.appendingPathComponent("owner.se")
                    let publicFile = self.root.appendingPathComponent("owner.pub")
                    do {
                        let key: SecureEnclave.P256.Signing.PrivateKey
                        if FileManager.default.fileExists(atPath: wrapped.path) {
                            key = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: Data(contentsOf: wrapped), authenticationContext: context)
                        } else {
                            let acl = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly, [.privateKeyUsage, .userPresence], nil)!
                            key = try SecureEnclave.P256.Signing.PrivateKey(accessControl: acl, authenticationContext: context)
                        }
                        let signature = try key.signature(for: Data(challenge.utf8)).derRepresentation
                        if !FileManager.default.fileExists(atPath: wrapped.path) {
                            try key.dataRepresentation.write(to: wrapped, options: .withoutOverwriting)
                        }
                        if !FileManager.default.fileExists(atPath: publicFile.path) {
                            try key.publicKey.x963Representation.write(to: publicFile, options: .withoutOverwriting)
                        }
                    var request = URLRequest(url: url)
                    request.httpMethod = "POST"
                    request.setValue(signature.base64EncodedString(), forHTTPHeaderField: "X-Mn01-Presence")
                    self.view.load(request)
                    } catch {
                        let alert = NSAlert()
                        alert.messageText = "本机安全隔区签名未完成，请重新登录。"
                        alert.runModal()
                    }
                }
            }
            return
        }
        decisionHandler(.allow)
    }
}
let app = NSApplication.shared
let owner = Owner()
app.setActivationPolicy(.regular)
app.delegate = owner
app.run()
