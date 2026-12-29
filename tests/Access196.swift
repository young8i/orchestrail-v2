// Isolated, nonpersistent real WebKit acceptance client. Never targets the LAN endpoint.
import Cocoa
import WebKit
import CryptoKit

let base = URL(string:"https://127.0.0.1:28543/")!
let root = URL(fileURLWithPath:FileManager.default.currentDirectoryPath)
func finish(_ status:String,_ code:Int32) -> Never {
    print(status)
    fflush(stdout)
    exit(code)
}
final class Client:NSObject, WKNavigationDelegate {
    let view: WKWebView
    var phase=0

    override init() {
        let c=WKWebViewConfiguration()
        c.websiteDataStore = .nonPersistent()
        view=WKWebView(frame:NSRect(x:0,y:0,width:1280,height:960),configuration:c)
        super.init()
        view.navigationDelegate=self
        view.load(URLRequest(url:base))
    }

    func webView(_ webView:WKWebView,didReceive challenge:URLAuthenticationChallenge,
                 completionHandler:@escaping(URLSession.AuthChallengeDisposition,URLCredential?)->Void) {
        let p=challenge.protectionSpace
        guard p.authenticationMethod==NSURLAuthenticationMethodServerTrust,p.host=="127.0.0.1",p.port==28543,
              let trust=p.serverTrust,let data=try? Data(contentsOf:root.appendingPathComponent("test.der")),
              let ca=SecCertificateCreateWithData(nil,data as CFData),
              SecTrustSetAnchorCertificates(trust,[ca] as CFArray)==errSecSuccess,
              SecTrustSetAnchorCertificatesOnly(trust,true)==errSecSuccess,
              SecTrustSetNetworkFetchAllowed(trust,false)==errSecSuccess,SecTrustEvaluateWithError(trust,nil)
        else {completionHandler(.cancelAuthenticationChallenge,nil); finish("TLS_FAILED",1)}
        completionHandler(.useCredential,URLCredential(trust:trust))
    }

    func webView(_ webView:WKWebView,decidePolicyFor action:WKNavigationAction,
                 decisionHandler:@escaping (WKNavigationActionPolicy)->Void) {
        guard let u=action.request.url,u.scheme=="https",u.host=="127.0.0.1",u.port==28543
        else {decisionHandler(.cancel);finish("ORIGIN_FAILED",1)}
        decisionHandler(.allow)
    }

    func webView(_ webView:WKWebView,didFailProvisionalNavigation navigation:WKNavigation!,withError error:Error) {
        finish("NAV_FAILED",1)
    }

    func webView(_ webView:WKWebView,didFinish navigation:WKNavigation!) {
        if phase==0 {
            phase=1
            webView.evaluateJavaScript("""
                let n=0;const wait=setInterval(()=>{const link=document.querySelector('[data-testid="oidc-login-link"]');
                if(link){clearInterval(wait);link.click();}else if(++n>80){clearInterval(wait)}},100)
                """)
        } else if phase==1 {
            guard webView.url?.path=="/device/authorize" else {finish("START_FAILED",1)}
            phase=2
            let dir=root.appendingPathComponent("private")
            do {
                let data=try Data(contentsOf:dir.appendingPathComponent("request"))
                let number=SHA256.hash(data:data).prefix(6).map {String(format:"%02X",$0)}.joined()
                webView.evaluateJavaScript("document.querySelector('strong')?.textContent") { value,_ in
                    guard (value as? String)==number else {finish("COMPARE_FAILED",1)}
                    let key=P256.Signing.PrivateKey()
                    do {
                        try key.publicKey.x963Representation.write(to:dir.appendingPathComponent("device.pub"),options:.withoutOverwriting)
                        try key.signature(for:data).derRepresentation.write(to:dir.appendingPathComponent("approval"),options:.withoutOverwriting)
                        webView.evaluateJavaScript("document.querySelector('form button').click()")
                    } catch {finish("SYNTHETIC_KEY_FAILED",1)}
                }
            } catch {finish("NO_REQUEST",1)}
        } else if phase==2 {
            guard webView.url?.path=="/",webView.url?.query==nil else {finish("CALLBACK_FAILED",1)}
            phase=3
            guard let js=try? String(contentsOf:root.appendingPathComponent("browser.js"),encoding:.utf8)
            else {finish("MISSING_TEST",1)}
            webView.callAsyncJavaScript(js,arguments:[:],in:nil,in:.page) { result in
                switch result {
                case .success(let value):
                    guard let status=value as? String, status.range(of:"^[A-Z0-9_]{1,40}$",options:.regularExpression) != nil else {finish("BAD_TEST_RESULT",1)}
                    finish(status,status=="PASSED" ? 0 : 1)
                case .failure: finish("BROWSER_CHECK_FAILED",1)
                }
            }
        }
    }
}
guard root.path.hasPrefix("/private/tmp/ot196-synthetic-") else { finish("TEST_ROOT_REQUIRED",1) }
NSApplication.shared.setActivationPolicy(.prohibited)
let client=Client()
DispatchQueue.main.asyncAfter(deadline:.now()+110) {finish("TIMEOUT_\(client.phase)",1)}
NSApp.run()
