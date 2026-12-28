from dataclasses import replace
from types import SimpleNamespace
import httpx
import pytest
from g3_receipt import ReceiptGuard, FIRST
from orchestrail_v2.delivery.port import RepoDeliveryRequest


def test_one_receipt():
    task, run, revision, delivery = [c * 32 for c in "abcd"]
    req = RepoDeliveryRequest(
        delivery,
        task,
        revision,
        "shop-web",
        "/unused",
        "https://127.0.0.1:19443/mall-core/shop-web.git",
        "mall-core/shop-web",
        "orchestrail/" + run + "-1",
        "g3-190-2471-receipt",
        "e" * 40,
        "fixture",
        "fixture",
    )
    calls = []

    def accepted(request, kind, previous):
        calls.append(kind)
        return SimpleNamespace(
            real_remote_writes=1, remote_head_sha=request.tested_commit_sha, mr_ref="!2"
        )

    def bind(identifier):
        return ReceiptGuard(
            accepted,
            task=identifier,
            run=run,
            revision=revision,
            delivery=delivery,
            approved={"shop-web": "e" * 40, "order-api": "f" * 40},
        )

    for forbidden in FIRST:
        with pytest.raises(ValueError):
            bind(forbidden)
    gate = bind(task)
    for change in [
        dict(target_branch="main"),
        dict(source_branch="main"),
        dict(delivery_id="f" * 32),
        dict(tested_commit_sha="0" * 40),
    ]:
        with pytest.raises(ValueError):
            gate(replace(req, **change), "MR", None)
    with pytest.raises(ValueError):
        gate(req, "MR", "!1")
    assert not calls
    gate(req, "PUSH", None)
    with pytest.raises(httpx.ReadTimeout):
        gate(req, "MR", None)
    with pytest.raises(ValueError):
        gate(req, "MR", None)
    assert calls == ["PUSH", "MR"] and gate.lost == 1 and gate.frozen
