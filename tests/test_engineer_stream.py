import json

import pytest

from orchestrail_v2.ai.drivers import engineer


def event(kind, **values):
    return {
        "type": kind,
        "sessionID": "synthetic-session",
        "part": {
            "type": kind.replace("_", "-"),
            "sessionID": "synthetic-session",
            "messageID": "synthetic-message",
            **values,
        },
    }


def wire(*rows, pretty=False):
    return (
        ("\n" if not pretty else "\n\n")
        .join(
            json.dumps(row, ensure_ascii=False, indent=2 if pretty else None)
            for row in rows
        )
        .encode()
    )


def rows(text='{"plan_summary":"ok"}'):
    return (
        event("step_start"),
        event("text", text=text),
        event(
            "step_finish",
            reason="stop",
            tokens=dict(input=5, output=3, cache=dict(read=0, write=0), reasoning=0),
        ),
    )


def test_decode_chunks_accepts_pretty_values_ansi_and_edge_prompts():
    data = b"notice\n\x1b[32m" + wire(*rows(), pretty=True) + b"\x1b[0m\ncomplete\n"
    diagnostics = {}
    result = engineer.decode_chunks(
        (data[index : index + 3] for index in range(0, len(data), 3)),
        diagnostics=diagnostics,
    )
    assert result["output"] == {"plan_summary": "ok"}
    assert {
        k: diagnostics[k]
        for k in (
            "ansi_sequences",
            "values",
            "prefix_non_json",
            "suffix_non_json",
            "non_json_class",
            "failure",
        )
    } == {
        "ansi_sequences": 2,
        "values": 3,
        "prefix_non_json": True,
        "suffix_non_json": True,
        "non_json_class": "PROMPT",
        "failure": "NONE",
    }


def test_decode_stream_accepts_fifty_ndjson_events():
    chunks = ["part-%02d" % index for index in range(48)]
    output_text = json.dumps({"parts": chunks}, separators=(",", ":"))
    widths = [len(output_text) // 48] * 48
    for index in range(len(output_text) % 48):
        widths[index] += 1
    text_chunks = []
    cursor = 0
    for width in widths:
        text_chunks.append(output_text[cursor : cursor + width])
        cursor += width
    rows_50 = [event("step_start")]
    rows_50.extend(event("text", text=chunk) for chunk in text_chunks)
    rows_50.append(
        event(
            "step_finish",
            reason="stop",
            tokens=dict(input=50, output=3, cache=dict(read=0, write=0), reasoning=0),
        )
    )
    diagnostics = {}
    result = engineer.decode_stream(wire(*rows_50), diagnostics=diagnostics)
    assert result["output"] == {"parts": chunks}
    assert diagnostics["values"] == 50
    assert diagnostics["failure"] == "NONE"


@pytest.mark.parametrize(
    ("prefix", "failure"),
    [
        ("Usage: engineer --help\n", "HELP"),
        ("Please log in\n", "AUTH"),
        ("Error: provider unavailable\n", "ERROR"),
        ("plain text only\n", "PROMPT"),
    ],
)
def test_decode_stream_rejects_help_auth_error_and_plain_text(prefix, failure):
    diagnostics = {}
    with pytest.raises(ValueError):
        engineer.decode_stream(
            (prefix + "SECRET_DO_NOT_PERSIST").encode(), diagnostics=diagnostics
        )
    assert diagnostics["failure"] == failure
    assert "SECRET_DO_NOT_PERSIST" not in repr(diagnostics)


def test_decode_stream_rejects_truncated_conflict_and_plan_object():
    diagnostics = {}
    with pytest.raises(ValueError):
        engineer.decode_stream(b'{"type":"step_start"', diagnostics=diagnostics)
    assert diagnostics["failure"] == "JSON"

    conflict = wire(event("step_start"), event("step_start"), event("step_finish"))
    diagnostics = {}
    with pytest.raises(ValueError):
        engineer.decode_stream(conflict, diagnostics=diagnostics)
    assert diagnostics["failure"] == "EVENT_SEQUENCE"

    diagnostics = {}
    with pytest.raises(ValueError):
        engineer.decode_stream(
            b'{"plan_summary":"not an event"}', diagnostics=diagnostics
        )
    assert diagnostics["failure"] == "EVENTS"


def test_decode_stream_rejects_ansi_truncation_and_unframed_json():
    diagnostics = {}
    with pytest.raises(ValueError):
        engineer.decode_stream(b"\x1b[31", diagnostics=diagnostics)
    assert diagnostics["failure"] == "ENCODING"

    diagnostics = {}
    with pytest.raises(ValueError):
        engineer.decode_stream(b'notice {"type":"text"}', diagnostics=diagnostics)
    assert diagnostics["failure"] == "NON_JSON"


def test_three_events_with_49_escaped_newlines_are_three_physical_lines():
    # JSON escapes in the text event are not delimiters on the wire.
    text = "{\n" + "  \n" * 47 + '  "plan_summary": "ok"\n}'
    data = wire(*rows(text)) + b"\n"
    assert text.count("\n") == data.count(b"\\n") == 49
    assert len(data.splitlines()) == 3
    assert all(isinstance(json.loads(line), dict) for line in data.splitlines())
    # The prior ad hoc receiver split on the two bytes 92 and 110, advancing
    # by only one byte. Reproduce its counter without using any real output.
    segments = data.split(bytes((92, 110)))
    assert len(segments) == 50
    for index, segment in enumerate(segments):
        with pytest.raises(ValueError):
            json.loads((b"n" if index else b"") + segment)
    stats = {}
    decoded = engineer.decode_chunks((bytes([b]) for b in data), diagnostics=stats)
    assert stats["values"] == 3 and decoded["output"] == {"plan_summary": "ok"}
    assert engineer.decode(data) == decoded


def test_three_pretty_events_across_fifty_physical_lines():
    data = wire(*rows(), pretty=True)
    data = data.replace(b"{", b"{\n" + b"\n" * (49 - len(data.splitlines())), 1)
    assert len(data.splitlines()) == 50
    assert engineer.decode(data) == engineer.decode(wire(*rows()))
