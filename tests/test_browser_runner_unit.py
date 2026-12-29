"""No desktop connection. Execute the actual ES module against a local TaskSpace fixture."""

import json
from pathlib import Path
import subprocess

import pytest

from orchestrail_v2.browser import ego_lite as ego, port, scripts, evidence
from orchestrail_v2.browser.stub import fixture_png
from orchestrail_v2.node.registry import PLAY, EGO, STUB

URL = "http://127.0.0.1:49152"
STEP = port.Step(URL, "a" * 32, 2, "A1")


def test_runner_selection():
    assert type(port.runner(PLAY)).__name__ == "PlaywrightRunner"
    assert isinstance(port.runner(EGO), ego.EgoLiteRunner)
    assert type(port.runner(STUB, offline=True)).__name__ == "DeterministicRunner"
    for name in ("unknown", STUB):
        with pytest.raises(port.BrowserBlock) as exc:
            port.runner(name)
        assert exc.value.code == "BROWSER_RUNNER_NOT_ALLOWED"


@pytest.mark.parametrize(
    "url",
    ["http://localhost:1000", "http://127.0.0.1:1234/other", "https://remote.invalid"],
)
def test_no_arbitrary_destinations(url):
    with pytest.raises(ValueError):
        port.Step(url, STEP.run_id, 1, "A1")


def test_no_ambient_profile(monkeypatch):
    monkeypatch.delenv("ORCHESTRAIL_EGO_TEST_PROFILE_FILE", raising=False)
    monkeypatch.setattr(
        subprocess, "run", lambda *a, **kw: pytest.fail("invoked desktop CLI")
    )
    assert not ego.available()
    with pytest.raises(port.BrowserBlock) as exc:
        ego.EgoLiteRunner().run(STEP)
    assert exc.value.reason == "SANDBOX_BLOCKED"


def test_private_account_and_exclusive_profile(monkeypatch, tmp_path):
    from types import SimpleNamespace

    root = tmp_path / "profiles"
    root.mkdir(mode=0o700)
    binary = root / "ego-browser"
    binary.touch(mode=0o700)
    config = root / "test-only"
    config.touch(mode=0o600)
    proof = dict(
        account="ot-ego-test",
        cli=str(binary),
        dedicated_instance=True,
        fresh_profile=True,
        purpose="ISOLATED_EPHEMERAL",
        profile_id="test-instance",
    )
    config.write_text(json.dumps(proof))
    monkeypatch.setenv("ORCHESTRAIL_EGO_TEST_PROFILE_FILE", str(config))
    account = SimpleNamespace(pw_name="daily", pw_dir=str(tmp_path))
    monkeypatch.setattr(ego.pwd, "getpwuid", lambda uid: account)
    with pytest.raises(port.BrowserBlock):
        ego.installation()
    account.pw_name = proof["account"]
    inst = ego.installation()
    assert inst.profile == proof["profile_id"]
    with ego.reserve(inst, STEP):
        with pytest.raises(port.BrowserBlock) as exc:
            with ego.reserve(inst, STEP):
                pytest.fail("lock lost")
        assert exc.value.code == ego.LOCKED
    with pytest.raises(port.BrowserBlock):
        with ego.reserve(inst, port.Step(URL, "b" * 32, 1, "A1")):
            pytest.fail("dirty profile reused")
    for bad in (
        dict(fresh_profile=False),
        dict(profile_id="default"),
        dict(dedicated_instance=False),
    ):
        config.write_text(json.dumps(dict(proof, **bad)))
        with pytest.raises(port.BrowserBlock):
            ego.installation()


def test_png_boundary():
    assert not evidence.unsafe_image(fixture_png(True))
    for item in (
        fixture_png(False) + b"glpat-test-marker",
        b"sk-test-private",
        b"cookie=id",
        b"13800138000",
        b"order_id=123456789",
        b"\x89PNG\r\n\x1a\n",
    ):
        assert evidence.unsafe_image(item)


@pytest.mark.parametrize(
    "text", ["请登录", "验证码", "Manual step", "CAPTCHA", "two-factor authentication"]
)
def test_native_handoff_stops(text, tmp_path):
    result = simulate(tmp_path, text)
    assert result == ["create", "goto", "evaluate", "handOff"]


def simulate(
    tmp_path,
    text="",
    *,
    resume=False,
    user=False,
    end=False,
    delegated=False,
    collision=False,
    replaced=False,
):
    import tempfile

    identity = Path(tempfile.mkdtemp(dir=tmp_path)) / "profile-space"
    if resume or delegated or end:
        identity.write_text("17" if not replaced else "18")
    params = dict(
        name=STEP.name,
        identityPath=str(identity),
        url=URL + "/",
        path=str(tmp_path / "copy.png"),
        resume=resume,
        reconnect=resume or delegated,
        profileId="test1",
    )
    state = dict(
        body=text,
        user=user,
        delegated=delegated,
        present=resume or end or delegated or collision,
    )
    script = scripts.finish(params) if end else scripts.exercise(params)
    fake = (
        "const fixture="
        + json.dumps(state)
        + ";\n"
        + r"""
const calls=[];
const page={
    openedBy:'agent',
    goto:async url=>calls.push(url.startsWith('data:')?'sanitized':'goto'),
    url:async()=>p.url,
    evaluate: async (fn,arg)=>{
        if(arg !== undefined) { calls.push('sanitized'); return; }
        calls.push('evaluate'); return fn();
    },
    screenshot:async()=>calls.push('screenshot')
};
const task={
    spaceId:17, ownership:'agent',
    page:label=>page,
    tabs:async()=>[{label:'p1',openedBy:fixture.user?'unknown':'agent'}],
    handOff:async()=>calls.push('handOff'),
    finish:async opts=>{if(opts.keep.length) throw Error();calls.push('finish')}
};
globalThis.document={body:{innerText:fixture.body},querySelector:q=>q==='output'?{textContent:'paid'}:null};
const listTaskSpaces=async()=>fixture.present?[{id:17,name:p.name,profileId:p.profileId,
    ownership:fixture.delegated?'agentDelegatedToUser':'agent'}]:[];
const createTaskSpace=async (name, opts)=>{
    if(opts.profileId!=='test1')throw Error();calls.push('create');return task;
};
const takeOverTaskSpace=async name=>{calls.push('takeOver');return task};
const useTaskSpace=async name=>{calls.push('use');return task};
try {
"""
    )
    params_line, script = script.split("\n", 1)
    code = (
        params_line
        + "\n"
        + fake
        + script
        + """
} catch(e) { calls.push(e.message); }
console.log(JSON.stringify(calls));
"""
    )
    result = subprocess.run(
        ["node", "--input-type=module"],
        input=code,
        env={},
        text=True,
        executable=__import__("shutil").which("node"),
        capture_output=True,
        check=True,
    )
    return json.loads(result.stdout.splitlines()[-1])


def test_native_resume_finish_and_user_page(tmp_path):
    assert simulate(tmp_path, resume=True) == [
        "takeOver",
        "evaluate",
        "sanitized",
        "screenshot",
    ]
    assert simulate(tmp_path, end=True) == ["use", "finish"]
    assert simulate(tmp_path, delegated=True) == ["OT:HANDOFF"]
    assert simulate(tmp_path, user=True) == ["create", "OT:UNSAFE"]
    assert simulate(tmp_path, collision=True) == ["OT:LOCKED"]
    assert simulate(tmp_path, resume=True, replaced=True) == ["OT:LOCKED"]
    assert simulate(tmp_path, end=True, replaced=True) == ["OT:LOCKED"]


@pytest.mark.parametrize(
    "value,code",
    [
        ("Failed to start ego lite", "EGO_LITE_UNAVAILABLE"),
        ("Failed to connect", "EGO_LITE_UNAVAILABLE"),
        ("sandbox denied", "EGO_LITE_UNAVAILABLE"),
        ("profile in use", ego.LOCKED),
        ("agentDelegatedToUser", ego.TAKEOVER),
        ("user_control", ego.TAKEOVER),
    ],
)
def test_cli_fault_translation(value, code, tmp_path, monkeypatch):
    inst = ego.Installation(Path("/isolated/ego-browser"), tmp_path, tmp_path, 19)

    def fake(args, **kw):
        assert set(kw["env"]) == {"HOME", "PATH"}
        return subprocess.CompletedProcess(args, 1, "", value + " sk-test-probe")

    monkeypatch.setattr(subprocess, "run", fake)
    with pytest.raises(port.BrowserBlock) as exc:
        inst.invoke("nodejs", "script")
    assert exc.value.code == code and "sk-test" not in str(exc.value)
