import Cocoa
import CryptoKit
import LocalAuthentication
import WebKit

// Administrator distributes one immutable profile and the two public anchors.
// The supervised enrolment operation never opens a network connection.
final class Loop190: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    #if OWNER190
    let portal = 19447, issuer = 19449, role = "owner", title = "建单人"
    #else
    let portal = 19446, issuer = 19448, role = "review", title = "独立安全员"
    #endif
    let directory = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL.deletingLastPathComponent()
    let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 940, height: 700),
                          styleMask: [.titled, .closable, .resizable], backing: .buffered, defer: false)
    let browser: WKWebView = {
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        #if !OWNER190
        config.defaultWebpagePreferences.allowsContentJavaScript = false
        #endif
        return WKWebView(frame: .zero, configuration: config)
    }()
    var pending: URL?
    var device: URL {
        FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".ot190-" + role, isDirectory: true)
    }
    func allowedUser() -> Bool {
        guard let raw = try? String(contentsOf: directory.appendingPathComponent(role + ".uid"), encoding: .utf8),
              let uid = UInt32(raw), uid == getuid(), uid >= 501,
              let info = try? FileManager.default.attributesOfItem(atPath: "/dev/console"),
              (info[.ownerAccountID] as? NSNumber)?.uint32Value == uid,
              SecureEnclave.isAvailable else { return false }
        if role == "review" {
            guard let owner = try? String(contentsOf: directory.appendingPathComponent("owner.uid"), encoding: .utf8),
                  let other = UInt32(owner), other >= 501, other != uid, NSUserName() != "mn01"
            else { return false }
        }
        return true
    }
    func applicationDidFinishLaunching(_ note: Notification) {
        guard allowedUser() else { NSApp.terminate(nil); return }
        NSApp.activate(ignoringOtherApps: true)
        if CommandLine.arguments.dropFirst() == ["register"] {
            authenticate(nil)
            return
        }
        guard CommandLine.arguments.count == 1 else { NSApp.terminate(nil); return }
        window.title = "事项 190 · " + title
        window.contentView = browser
        browser.navigationDelegate = self
        window.center()
        window.makeKeyAndOrderFront(nil)
        browser.load(URLRequest(url: URL(string: "https://127.0.0.1:\(portal)/")!))
    }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }

    func authenticate(_ url: URL?) {
        let context = LAContext()
        let reason = (url == nil ? "本机登记新设备，不登录" : "验证本人并登录，不批准业务操作") + " · " + title
        context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason: reason) { ok, _ in
            DispatchQueue.main.async {
                defer { if url == nil { NSApp.terminate(nil) } }
                guard ok, self.allowedUser() else { return }
                let wrapped = self.device.appendingPathComponent("device.se")
                do {
                    guard let url = url else {
                        guard let acl = SecAccessControlCreateWithFlags(nil, kSecAttrAccessibleWhenUnlockedThisDeviceOnly,
                            [.privateKeyUsage, .userPresence], nil) else { return }
                        let key = try SecureEnclave.P256.Signing.PrivateKey(accessControl: acl, authenticationContext: context)
                        try FileManager.default.createDirectory(at: self.device, withIntermediateDirectories: false,
                                                               attributes: [.posixPermissions: 0o700])
                        try key.dataRepresentation.write(to: wrapped, options: .withoutOverwriting)
                        let point = key.publicKey.x963Representation
                        try point.write(to: self.device.appendingPathComponent("device.pub"), options: .withoutOverwriting)
                        let alert = NSAlert()
                        alert.messageText = "仅完成本机登记，等待有权人当面核对公钥指纹"
                        alert.informativeText = SHA256.hash(data: point).map { String(format: "%02x", $0) }.joined()
                        alert.runModal()
                        return
                    }
                    let key = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation: Data(contentsOf: wrapped),
                                                                         authenticationContext: context)
                    let proof = try key.signature(for: Data(url.lastPathComponent.utf8)).derRepresentation
                    var request = URLRequest(url: url)
                    request.httpMethod = "POST"
                    request.setValue(proof.base64EncodedString(), forHTTPHeaderField: "X-Mn01-Presence")
                    self.pending = url
                    self.browser.load(request)
                } catch {
                    let alert = NSAlert()
                    alert.messageText = "操作未完成，请停止并核对登记。"
                    alert.runModal()
                }
            }
        }
    }
    func webView(_ view: WKWebView, didReceive challenge: URLAuthenticationChallenge,
                 completionHandler: @escaping (URLSession.AuthChallengeDisposition, URLCredential?) -> Void) {
        let space = challenge.protectionSpace
        let name = role + (space.port == issuer ? "-issuer.der" : "-portal.der")
        guard space.authenticationMethod == NSURLAuthenticationMethodServerTrust,
              space.host == "127.0.0.1", [portal,issuer].contains(space.port),
              let trust = space.serverTrust,
              let data = try? Data(contentsOf: directory.appendingPathComponent(name)),
              let ca = SecCertificateCreateWithData(nil, data as CFData),
              SecTrustSetAnchorCertificates(trust, [ca] as CFArray) == errSecSuccess,
              SecTrustSetAnchorCertificatesOnly(trust, true) == errSecSuccess,
              SecTrustSetNetworkFetchAllowed(trust, false) == errSecSuccess,
              SecTrustEvaluateWithError(trust, nil)
        else { completionHandler(.cancelAuthenticationChallenge, nil); return }
        completionHandler(.useCredential, URLCredential(trust: trust))
    }
    func webView(_ view: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = action.request.url, url.scheme == "https", url.host == "127.0.0.1",
              url.user == nil, url.password == nil, url.fragment == nil,
              action.targetFrame?.isMainFrame == true, allowedUser(),
              let parts = URLComponents(url: url, resolvingAgainstBaseURL: false),
              parts.percentEncodedPath == url.path
        else { decisionHandler(.cancel); return }
        let get = action.request.httpMethod == "GET"
        if url.port == portal && get {
            let simple = url.path == "/" || url.path == "/v2/auth/oidc/start" || (role == "review" && url.path == "/v2/review")
            let fields = parts.queryItems ?? []
            let callback = url.path == "/v2/auth/oidc/callback" && fields.count == 2 &&
                Set(fields.map { $0.name }) == Set(["state","code"]) &&
                fields.allSatisfy { $0.value?.range(of: "^[A-Za-z0-9_-]{43}$", options: .regularExpression) != nil }
            decisionHandler((simple && url.query == nil) || callback ? .allow : .cancel)
            return
        }
        guard url.port == issuer else { decisionHandler(.cancel); return }
        if url.path == "/authorize" && get {
            let origin = action.sourceFrame.securityOrigin
            decisionHandler(origin.protocol == "https" && origin.host == "127.0.0.1" && origin.port == portal ? .allow : .cancel)
            return
        }
        if action.request.httpMethod == "POST" && pending == url {
            pending = nil
            decisionHandler(.allow)
            return
        }
        decisionHandler(.cancel)
        let origin = action.sourceFrame.securityOrigin
        guard get, url.query == nil, origin.protocol == "https", origin.host == "127.0.0.1",
              origin.port == issuer, action.navigationType == .linkActivated,
              url.path.range(of: "^/presence/[A-Za-z0-9_-]{43}$", options: .regularExpression) != nil else { return }
        authenticate(url)
    }
}
umask(0o077)
let app = NSApplication.shared
let client = Loop190()
app.setActivationPolicy(.regular)
app.delegate = client
app.run()
