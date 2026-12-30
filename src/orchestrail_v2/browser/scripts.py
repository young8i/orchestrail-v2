"""ES modules for the native TaskSpace API. No shell environment or user input."""

import json


def exercise(params):
    return (
        "const p = "
        + json.dumps(params)
        + ";\n"
        + r"""
const entry = (await listTaskSpaces()).find(t => t.name === p.name);
if (!entry && (p.resume || p.continuation) && p.managed) throw Error('OT:LOST');
if ((entry && !p.reconnect) || (!entry && p.resume) ||
    (entry && (entry.ownership === 'user' ||
      (entry.profileId !== undefined && entry.profileId !== p.profileId)))) {
    throw Error('OT:LOCKED');
}
if (entry && entry.ownership === 'agentDelegatedToUser' && !p.resume) {
    throw Error('OT:HANDOFF');
}
// A name can be reused after a space is closed. Verify the private creation
// receipt before requesting control, even when the profile is unchanged.
const fs = await import("node:fs/promises");
if (entry && (!entry.id || String(entry.id) !== await fs.readFile(p.identityPath, 'utf8')))
    throw Error('OT:LOCKED');
const task = !entry
    ? await createTaskSpace(p.name, { profileId: p.profileId })
    : p.resume ? await takeOverTaskSpace(p.name) : await useTaskSpace(p.name);
if (task.ownership === 'agentDelegatedToUser') throw Error('OT:HANDOFF');
if (!task.spaceId || (entry && String(task.spaceId) !== String(entry.id)))
    throw Error('OT:LOCKED');
if (!entry) await fs.writeFile(p.identityPath, String(task.spaceId), { flag: 'wx', mode: 0o600 });
const tabs = await task.tabs();
const own = tabs.find(t => t.label === 'p1');
if (!own || !own.openedBy || own.openedBy === 'unknown') throw Error('OT:UNSAFE');
const page = task.page('p1');
if (page.openedBy === 'unknown') throw Error('OT:UNSAFE');
if (p.managed) {
    // Refuse to navigate unless the isolated context can enforce the network boundary.
    if (!page.context) throw Error('OT:UNSAFE');
    const ctx = page.context();
    if (!ctx.route || !ctx.routeWebSocket) throw Error('OT:UNSAFE');
    const origin = new URL(p.url).origin;
    await ctx.route('**/*', route => {
        const req = route.request(), url = new URL(req.url());
        if (req.method() !== 'GET' || url.origin !== origin || url.username || url.password ||
            url.search || url.hash || (req.isNavigationRequest() && req.url() !== p.url))
            return route.abort();
        return route.continue({headers:{accept:'*/*'}});
    });
    await ctx.routeWebSocket('**/*', ws => ws.close());
}
if (!entry || p.continuation) await page.goto(p.url);
if ((await page.url()) !== p.url) throw Error('OT:UNSAFE');
const state = await page.evaluate(config => {
    if (document.querySelector('input[type=password],input[autocomplete=one-time-code],input[name*=captcha i],[data-manual-step]') ||
        /登录|验证码|人工验证|手动确认|双重验证|captcha|sign[ -]?in|log[ -]?in|verify your identity|manual step|two.factor|one.time code/i.test(document.body.innerText))
        return 'manual';
    if (config?.managed)
        return document.body.innerText.includes(config.expected) ? 'pass' : 'mismatch';
    return document.querySelector('output')?.textContent === 'paid' ? 'paid' : 'mismatch';
}, p.managed ? {managed:true,expected:p.expected} : undefined);
if (state === 'manual') {
    await task.handOff();
    console.log('OT:HANDOFF');
} else {
    // The screenshot contains only the allowlisted assertion, never form values.
    await page.evaluate(value => {
        const title = document.createElement('h1');
        const output = document.createElement('output');
        title.textContent = value === 'paid' ? 'Order' : 'Preview';
        output.textContent = value === 'paid' ? 'paid' : value === 'pass' ? 'pass' : 'mismatch';
        const body = document.createElement('body');
        body.append(title, output);
        document.documentElement.replaceChildren(body);
    }, state);
    await page.screenshot({ path: p.path });
    console.log('OT:RESULT:' + state);
}
"""
    )


def finish(params):
    return (
        "const p = "
        + json.dumps({k: params[k] for k in ("name", "profileId", "identityPath")})
        + ";\n"
        + r"""
const entry = (await listTaskSpaces()).find(t => t.name === p.name);
if (!entry || entry.ownership === 'user' ||
    (entry.profileId !== undefined && entry.profileId !== p.profileId)) throw Error('OT:UNSAFE');
if (entry.ownership === 'agentDelegatedToUser') throw Error('OT:HANDOFF');
const fs = await import("node:fs/promises");
if (!entry.id || String(entry.id) !== await fs.readFile(p.identityPath, 'utf8'))
    throw Error('OT:LOCKED');
const task = await useTaskSpace(p.name);
if (String(task.spaceId) !== String(entry.id)) throw Error('OT:LOCKED');
if (task.ownership === 'agentDelegatedToUser') throw Error('OT:HANDOFF');
await task.finish({ keep: [] });
console.log('OT:FINISHED');
"""
    )
