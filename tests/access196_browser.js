let step = "SESSION"
try {
  const pause = ms => new Promise(ok => setTimeout(ok,ms))
  const must = ok => {if (!ok) throw Error()}
  async function request(path,body,expected=200) {
    const options = body ? {method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},body:JSON.stringify(body)} : {}
    const r = await fetch('/v2/'+path,options)
    if (r.status !== expected) {step += '_'+r.status; throw Error()}
    return r.json()
  }
  async function wait(path,ready) {
    for(let i=0;i<75;i++){
      let x=await request(path)
      if(ready(x)) return x
      await pause(500)
    }
    throw Error()
  }
  const me=await request('me')
  must(me.user.id==='fixture196' && me.roles.join()==='DEVELOPER' && !document.cookie)
  step='UI'
  for(let i=0;i<50&&!document.body.innerText.includes('工作台');i++) await pause(100)
  must(document.body.innerText.includes('工作台') && !document.querySelector('[data-testid="oidc-login-link"]'))
  step='WRITE'
  const draft=await request('tasks',{project_id:'mall-core',title:'Synthetic',goal:'paid'},201)
  const task='tasks/'+draft.task_id
  step='LIST'
  must((await request('tasks')).tasks.some(t=>t.id===draft.task_id))
  step='SUBMIT'
  await request(task+'/revisions',{mode:'SUBMIT_INITIAL',delivery_mode:'SIMULATION',expected_state_version:1,
              goal:'paid',acceptance_criteria:[{id:'A1',title:'paid',expected:'paid'}]},202)
  step='SSE'
  const stream=await fetch('/v2/'+task+'/events?follow=true')
  must(stream.ok && stream.headers.get('content-type').includes('text/event-stream'))
  const reader=stream.body.getReader()
  let text=''
  for(let j=0;j<8&&!text.includes('timeline_event');j++) text+=new TextDecoder().decode((await reader.read()).value)
  must(text.includes(': connected') && text.includes('timeline_event'))
  await reader.cancel()
  step='REPLAY'
  const replay=await fetch('/v2/'+task+'/events?follow=false',{headers:{'Last-Event-ID':'1'}})
  const log=await replay.text()
  must(replay.ok && log.includes('id: 2\n') && !log.includes('id: 1\n'))
  step='PLAN'
  const detail=await wait(task,x=>x.open_decisions.length>0)
  const plan=detail.plan_versions.at(-1), d=detail.open_decisions[0]
  step='CONFIRM'
  const {confirmed_repos,repo_baselines,testcase_digest,plan_version_id}=plan
  await request('decisions/'+d.id+'/resolve',{expected_state_version:detail.task.state_version,
    expected_todo_version:d.todo_version,action:'CONFIRM',payload:{confirmed_repos,repo_baselines,testcase_digest,plan_version_id}},202)
  step='GRANT'
  const exec=await wait(task+'/execution',x=>x.phase==='WRITE_GRANT_MISSING')
  await request(task+'/repo-write-grants',{expected_state_version:exec.state_version,repo_keys:['order-api','shop-web'],reason:'fixture'})
  step='REVIEW'
  const end=await wait(task+'/execution',x=>x.phase==='PREFLIGHT')
  must(end.ai_budget.cost_estimated && Number(end.ai_budget.spent_usd)>0)
  step='PREVIEW'
  const report=await request(task+'/test-reports')
  must(report.rounds.at(-1).outcome_category==='PASS' && report.fix_rounds_used===0)
  const preview=report.preview_lease.preview_path
  const page=await fetch(preview)
  must(page.ok && page.headers.get('content-security-policy').includes("sandbox") && (await page.text()).includes('paid'))
  must((await (await fetch(preview+'api/order')).json()).status==='paid')
  step='NATIVE_BLOCK'
  const blocked=await request('tasks',{project_id:'mall-core',title:'Authorization check',goal:'fixture'},201)
  const path='tasks/'+blocked.task_id
  await request(path+'/revisions',{mode:'SUBMIT_INITIAL',delivery_mode:'SIMULATION',expected_state_version:1,
              goal:'fixture',acceptance_criteria:[{id:'A1',title:'paid',expected:'paid'}]},202)
  await wait(path+'/execution',x=>x.phase==='AI_RETRYABLE_BLOCKED')
  step='LOGOUT'
  await request('auth/logout',{})
  must((await fetch(preview)).status===401 && (await fetch('/v2/tasks')).status===401)
  return 'PASSED'
} catch { return step }
