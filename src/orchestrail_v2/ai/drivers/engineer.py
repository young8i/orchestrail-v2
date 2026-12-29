"""Engineer 1.9.6 candidate wire contract. Offline fixtures only until attested."""

import json
from pathlib import Path

MODEL = "engineer/text-model"


def invocation(payload):
    if payload["model"] != MODEL:
        raise ValueError
    return (
        (
            str(Path.home() / ".engineer/bin/engineer"),
            "run",
            "-m",
            MODEL,
            "--format",
            "json",
        ),
        json.dumps(payload, ensure_ascii=False, allow_nan=False).encode() + b"\n",
    )


def decode(data: bytes):
    from .live import unique

    def reject(_):
        raise ValueError

    def parse(raw):
        return json.loads(raw, object_pairs_hook=unique, parse_constant=reject)

    if len(data) > 524288:
        raise ValueError
    events = [parse(line) for line in data.decode().split("\n") if line]
    if not 3 <= len(events) <= 128 or not all(isinstance(e, dict) for e in events):
        raise ValueError
    sid = events[0].get("sessionID")
    if (
        not isinstance(sid, str)
        or not sid
        or any(e.get("sessionID") != sid for e in events)
    ):
        raise ValueError
    if events[0].get("type") != "step_start" or events[-1].get("type") != "step_finish":
        raise ValueError
    chunks = []
    for e in events[1:-1]:
        part = e.get("part")
        if (
            e.get("type") != "text"
            or not isinstance(part, dict)
            or part.get("type") != "text"
        ):
            raise ValueError
        if not isinstance(part.get("text"), str):
            raise ValueError
        chunks.append(part["text"])
    end = events[-1].get("part")
    if not isinstance(end, dict) or end.get("reason") != "stop":
        raise ValueError
    tokens = end.get("tokens")
    if not isinstance(tokens, dict) or set(tokens) != {"input", "output"}:
        raise ValueError
    if (
        any(type(n) is not int or n <= 0 for n in tokens.values())
        or tokens["output"] > 4096
    ):
        raise ValueError
    output = parse("".join(chunks))
    if not isinstance(output, dict):
        raise ValueError
    return dict(
        output=output,
        usage=dict(
            prompt_tokens=tokens["input"],
            completion_tokens=tokens["output"],
            total_tokens=sum(tokens.values()),
        ),
    )
