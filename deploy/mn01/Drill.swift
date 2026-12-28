// Compiled only for the one-shot 190 client. The normal pilot page is never loaded.
import Cocoa
import WebKit

extension Owner {
    func draft(_ browser: WKWebView) {
        guard browser.url?.absoluteString == "https://127.0.0.1:19444/v2/health" else { return }
        let alert = NSAlert()
        alert.messageText = "事项 190 · 仅创建独立草稿"
        alert.informativeText = "wang · mall-core · mn01 G3 190-2471\n订单接口与页面一致展示 paid。不会提交运行、授权写入、交付或验收。"
        alert.addButton(withTitle: "取消")
        alert.addButton(withTitle: "本人创建草稿")
        guard alert.runModal() == .alertSecondButtonReturn else { NSApp.terminate(nil); return }
        browser.callAsyncJavaScript("""
        if (location.href!=='https://127.0.0.1:19444/v2/health') return null;
        const me=await fetch('/v2/me',{redirect:'error',cache:'no-store'});
        if(!me.ok) return null;
        const x=await me.json();
        if(x.user.id!=='wang'||!x.capabilities.real_delivery_pilot_projects.includes('mall-core')) return null;
        const r=await fetch('/v2/tasks',{method:'POST',redirect:'error',
          headers:{'Content-Type':'application/json','Idempotency-Key':'mn01-g3-190-2471-draft-v1'},
          body:JSON.stringify({project_id:'mall-core',title:'mn01 G3 190-2471',goal:'订单接口与页面一致展示 paid',
          acceptance_criteria:[{id:'A1',title:'合成订单已支付',expected:'接口和页面均展示 paid'}]})});
        if(r.status!==201) return null;
        const d=await r.json();
        if(d.status!=='DRAFT'||!/^[0-9a-f]{32}$/.test(d.task_id)||d.task_id==='3b6fe38d4721446c9ca52461bca26929') return null;
        return d.task_id;
        """, arguments: [:], in: nil, in: .defaultClient) { result in
            let outcome = NSAlert()
            outcome.messageText = "已停止，请勿重复提交"
            if case .success(let value) = result, let id = value as? String {
                outcome.messageText = "新草稿已创建，请仅回传任务号"
                outcome.informativeText = id
            }
            outcome.runModal()
            NSApp.terminate(nil)
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        if webView.url?.absoluteString == "https://127.0.0.1:19444/" {
            webView.load(URLRequest(url: URL(string: "https://127.0.0.1:19444/v2/health")!))
            return
        }
        draft(webView)
    }
}
