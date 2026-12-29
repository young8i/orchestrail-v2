import Cocoa
import CryptoKit
import LocalAuthentication

umask(0o077)
let root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Orchestrail196/private")
func file(_ name: String) -> URL { root.appendingPathComponent(name) }
func alert(_ message: String, _ detail: String, confirm: Bool = false) -> Bool {
    let panel = NSAlert()
    panel.messageText = message
    panel.informativeText = detail
    panel.addButton(withTitle: confirm ? "取消" : "关闭")
    if confirm { panel.addButton(withTitle:"核对一致，验证本人") }
    return panel.runModal() == .alertSecondButtonReturn
}

NSApplication.shared.setActivationPolicy(.accessory)
NSApp.activate(ignoringOtherApps: true)
guard let request = try? Data(contentsOf:file("request")), request.count == 43,
      let stamp = try? file("request").resourceValues(forKeys:[.contentModificationDateKey]).contentModificationDate,
      -stamp.timeIntervalSinceNow < 180 else {
    _ = alert("没有有效请求", "请先在受信浏览器中发起登录。")
    exit(1)
}
let code = SHA256.hash(data:request).prefix(6).map { String(format:"%02X",$0) }.joined()
guard alert("仅限本人登录 · \(code)", "请核对自己电脑的地址 https://10.68.30.30:28443/ 与核对码。仅限 mall-core 双仓演示开发者。本机首次确认会登记专用安全隔区公钥，不会批准交付。", confirm:true) else { exit(0) }
let context = LAContext()
context.evaluatePolicy(.deviceOwnerAuthentication, localizedReason:"确认本人刚刚发起的 Orchestrail 登录") { ok, _ in
    DispatchQueue.main.async {
        guard ok else { exit(1) }
        do {
            let key: SecureEnclave.P256.Signing.PrivateKey
            let wrapped = file("device.se")
            let pub = file("device.pub")
            if FileManager.default.fileExists(atPath:wrapped.path) {
                key = try SecureEnclave.P256.Signing.PrivateKey(dataRepresentation:Data(contentsOf:wrapped), authenticationContext:context)
            } else {
                guard !FileManager.default.fileExists(atPath:pub.path),
                      let acl = SecAccessControlCreateWithFlags(nil,kSecAttrAccessibleWhenUnlockedThisDeviceOnly,[.privateKeyUsage,.userPresence],nil) else { throw CocoaError(.fileReadNoPermission) }
                key = try SecureEnclave.P256.Signing.PrivateKey(accessControl:acl, authenticationContext:context)
                try key.dataRepresentation.write(to:wrapped, options:.withoutOverwriting)
            }
            let signature = try key.signature(for:request).derRepresentation
            if !FileManager.default.fileExists(atPath:pub.path) {
                try key.publicKey.x963Representation.write(to:pub, options:.withoutOverwriting)
            }
            guard try Data(contentsOf:pub) == key.publicKey.x963Representation,
                  try Data(contentsOf:file("request")) == request, -stamp.timeIntervalSinceNow < 180 else { throw CocoaError(.fileReadNoPermission) }
            try signature.write(to:file("approval"), options:.withoutOverwriting)
            _ = alert("本人确认已完成", "请返回原浏览器点击继续登录。")
            exit(0)
        } catch {
            _ = alert("未完成确认", "请检查本机安全隔区和请求有效期。")
            exit(1)
        }
    }
}
NSApp.run()
