"use strict";
const statusLine = document.querySelector("#status");
const actions = document.querySelector("#actions");
const facts = document.querySelector("#facts");
const title = "mn01 合成订单试点 188";
const scope = {goal:"订单接口与页面一致展示已支付状态", acceptance_criteria:[
  {id:"A1", title:"合成订单已支付", expected:"接口和页面均展示 paid"}
]};
const repos = ["order-api","shop-web"];
const show = object => { facts.textContent = JSON.stringify(object,null,2); };
const refresh = () => location.replace("/");
async function request(path, data) {
  const result = await fetch("/v2/"+path, data === undefined ? {cache:"no-store"} : {
    method:"POST", headers:{"Content-Type":"application/json","Idempotency-Key":crypto.randomUUID()},
    body:JSON.stringify(data)
  });
  const response = await result.json();
  if (!result.ok) throw new Error(result.status+" "+(response.error?.code || "请求失败"));
  return response;
}
function failed(error) {
  statusLine.textContent = "操作未确认，请刷新查看状态。请勿重复提交。";
  actions.replaceChildren();
  button("刷新状态",refresh);
  facts.textContent = error.message;
}
function button(text, fn) {
  const b = document.createElement("button");
  b.textContent = text;
  b.onclick = async () => {
    actions.querySelectorAll("button").forEach(x=>x.disabled=true);
    try { await fn(); } catch(e) { failed(e); }
  };
  actions.append(b);
}
async function main() {
  let me;
  try { me = await request("me"); }
  catch(e) {
    if (!e.message.startsWith("401")) throw e;
    statusLine.textContent = location.search ? "登录未完成，请重新登记或登录。" : "请由负责人本人使用本机身份登记并登录。";
    const link = document.createElement("a");
    link.href="/v2/auth/oidc/start"; link.textContent="本人登记与登录"; actions.append(link);
    show(scope); return;
  }
  if(me.user.id!=="wang" || !me.capabilities.real_delivery_pilot_projects.includes("mall-core")) throw new Error("试点身份不匹配");
  statusLine.textContent = "已登录 wang · 试点开发者";
  const list = (await request("tasks?project_id=mall-core&q="+encodeURIComponent(title))).tasks.filter(t=>t.title===title);
  if(list.length>1) throw new Error("存在多个同名任务，已停止。");
  if(!list.length) {
    show(scope);
    button("创建合成任务",async()=>{await request("tasks",{project_id:"mall-core",title,...scope});refresh();});
    return;
  }
  const path = "tasks/"+list[0].id;
  const data = await request(path);
  const t=data.task, version={expected_state_version:t.state_version};
  statusLine.textContent += "　"+t.id+"　"+t.stage_label;
  button("刷新状态", refresh);
  show({任务:t.id,阶段:t.stage_label,版本:t.state_version,待办:data.open_decisions.map(d=>d.title)});
  if(t.stage_label==="DRAFT") {
    show(scope);
    button("提交 REAL 试点演练",async()=>{await request(path+"/revisions",{...version,...scope,mode:"SUBMIT_INITIAL",delivery_mode:"REAL"});refresh();});
    return;
  }
  if(data.current_revision.delivery_mode!=="REAL") throw new Error("交付方式不符");
  const d=data.open_decisions[0];
  const resolve=(action,payload)=>request("decisions/"+d.id+"/resolve",{...version,expected_todo_version:d.todo_version,action,payload});
  if(d?.decision_type==="PLAN_CONFIRM") {
    const p=data.plan_versions.at(-1);
    show(p);
    if([...p.confirmed_repos].sort().join()!==repos.join())throw new Error("计划仓库不符");
    const {confirmed_repos,repo_baselines,testcase_digest,plan_version_id}=p;
    button("确认此版计划",async()=>{await resolve("CONFIRM",{confirmed_repos,repo_baselines,testcase_digest,plan_version_id});refresh();});
    return;
  }
  const run=await request(path+"/execution");
  if(run.phase==="WRITE_GRANT_MISSING") {
    show({仅授权本版工作区改码:repos,仅联调:"mall-gateway"});
    button("授权本版双仓改码",async()=>{await request(path+"/repo-write-grants",{...version,repo_keys:repos,reason:"本人授权试点双仓合成演练"});refresh();});
  } else if(run.phase==="PREFLIGHT") {
    button("核对受测版本和交付预检",async()=>{
      const p=await request(path+"/delivery-preflight",{});
      show(p);
      if(!p.ready || !d || d.id!==p.decision_id || p.binding_hash!==d.binding_hash || d.decision_type!=="DELIVERY_CONFIRM_REAL" ||
        p.repositories.map(r=>r.repo_key).sort().join()!==repos.join()) return;
      const {preflight_id,binding_hash}=p;
      button("本人确认本次真实交付",async()=>{await resolve("CONFIRM_REAL_DELIVERY",{preflight_id,binding_hash});refresh();});
    });
  } else if(run.phase==="DELIVERING" && t.delivery_status==="APPROVED_PENDING_EXEC") {
    show({审批到期:t.approval_expires_at,绑定:t.delivery_binding_hash,交付:data.delivery_repositories});
    button("执行已批准的非强推和建 MR",async()=>{
      const result=await request(path+"/deliveries/execute",{...version,decision_id:t.delivery_decision_id,preflight_id:t.delivery_preflight_id,binding_hash:t.delivery_binding_hash});
      show(result); actions.replaceChildren(); button("刷新状态",refresh);
    });
  } else {
    show({阶段:run.phase,任务:t.id,交付:data.delivery_repositories,待办:data.open_decisions.map(d=>d.title)});
  }
}
main().catch(failed);
