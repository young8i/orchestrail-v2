from .drivers.engineer import MODEL
import httpx
from .drivers.live import gateway, cli, Failure
from .port import config, PlannerProfile, CoderProfile, ReviewerProfile, MODES


def probe():
    profiles = [config(p) for p in (PlannerProfile, CoderProfile, ReviewerProfile)]
    modes = {k for k, _ in profiles}
    if not modes <= set(MODES):
        return False
    if not all(m for _, m in profiles):
        raise KeyError
    if ("cli_agent", MODEL) in profiles:
        return False  # No attested read-only auth and tool isolation.
    if "openai_compat" in modes:
        with httpx.Client(**gateway(), timeout=5) as client:
            response = client.get("models")
            response.raise_for_status()
            ids = {m["id"] for m in response.json()["data"]}
            if any(m not in ids for k, m in profiles if k == "openai_compat"):
                return False
    if "cli_agent" in modes:
        try:
            return bool(cli(None, 5, lambda: True).strip())
        except Failure:
            return False
    return True
