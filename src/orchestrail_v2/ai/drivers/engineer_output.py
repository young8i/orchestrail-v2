"""Bounded framing of CLI events and one object from the text parts only."""

import json
import re

from ..redaction import contains_credentials
from .live import unique

MAX_BYTES = 524288
MAX_EVENTS = 128
SPACE = " \t\r\n"
# Formatting at frame boundaries only. Never rewrite bytes inside a JSON value.
ANSI = re.compile(
    r"\x1b(?:\[[0-?]{0,40}[ -/]{0,8}[@-~]|\][^\x07\x1b\r\n]{0,512}(?:\x07|\x1b\\))"
)
BANNER = re.compile(
    r"(?:notice|complete|completed|done|starting|loading|ready|engineer(?: v?\d+\.\d+\.\d+)?)[.!…]*",
    re.I,
)
FENCE = re.compile(
    r"(?im)^[ \t]*\x60{3}(?:json)?[ \t]*\r?\n(.+?)\r?\n[ \t]*\x60{3}[ \t]*$", re.S
)
DANGER = {
    "HELP": r"usage\s*[:：]|--help|unknown (?:argument|option)|用法[:：]",
    "AUTH": r"\b(?:log[ -]?in|sign[ -]?in|unauthorized|authentication required)\b|登录|扫码",
    "ERROR": r"\b(?:error|fatal|exception|traceback|failed|failure|invalid)\b|错误|失败|无效",
}


def reject(_):
    raise ValueError


DECODER = json.JSONDecoder(object_pairs_hook=unique, parse_constant=reject)


def invalid(stats, reason):
    stats["failure"] = reason
    raise ValueError


def _read(text, start):
    # Do not attach a JSONDecodeError (which contains the document) as context.
    try:
        return DECODER.raw_decode(text, start)
    except (ValueError, RecursionError):
        return None


def _prompt(s):
    return next(
        (label for label, pat in DANGER.items() if re.search(pat, s, re.I)), "PROMPT"
    )


def _frame_text(data):
    try:
        return data.decode("utf-8")
    except UnicodeError:
        return None


def frames(data, stats):
    if len(data) > MAX_BYTES:
        invalid(stats, "SIZE")
    text = _frame_text(data)
    if text is None:
        invalid(stats, "ENCODING")
    stats.update(
        lines=text.count("\n") + int(bool(text) and not text.endswith("\n")),
        values=0,
        line_objects=0,
        multiline=False,
        ansi_sequences=0,
        prefix_non_json=False,
        suffix_non_json=False,
        non_json_class="NONE",
    )
    values = []
    i = 0
    banner_len = 0
    prev_line = None
    previous_end = 0
    while i < len(text):
        if text[i] in SPACE:
            i += 1
            continue
        if text[i] == "\x1b":
            match = ANSI.match(text, i)
            if match is None or stats["ansi_sequences"] >= 256:
                invalid(stats, "ENCODING")
            stats["ansi_sequences"] += 1
            i = match.end()
            continue
        if text[i] not in "[{":
            end = text.find("\n", i)
            end = len(text) if end < 0 else end
            banner_len += end - i
            if banner_len > 4096:
                invalid(stats, "NON_JSON")
            line = text[i:end].strip(SPACE)
            stats["non_json_class"] = label = _prompt(line)
            if label != "PROMPT":
                invalid(stats, label)
            if not values and "{" not in text[i:]:
                invalid(stats, label)
            if not BANNER.fullmatch(line) or (
                values and text.rfind("\n", 0, i) < previous_end
            ):
                invalid(stats, "NON_JSON")
            stats["suffix_non_json" if values else "prefix_non_json"] = True
            i = end
            continue
        if stats["suffix_non_json"]:
            invalid(stats, "NON_JSON")
        if len(values) == MAX_EVENTS:
            invalid(stats, "COUNT")
        result = _read(text, i)
        if result is None:
            invalid(stats, "JSON")
        value, end = result
        if not isinstance(value, dict):
            invalid(stats, "EVENTS")
        if "\n" in text[i:end]:
            stats["multiline"] = True
        elif prev_line != (line_start := text.rfind("\n", 0, i) + 1):
            next_line = text.find("\n", end)
            stats["line_objects"] += int(
                not text[line_start:i].strip()
                and not text[end : next_line if next_line >= 0 else len(text)].strip()
            )
            prev_line = line_start
        values.append(value)
        stats["values"] += 1
        i = previous_end = end
    if not values:
        invalid(stats, "EMPTY")
    return values


def _prose(fragment, stats):
    text = fragment.strip()
    if not text:
        return
    if len(text) > 4096:
        invalid(stats, "SIZE")
    if contains_credentials(text):
        invalid(stats, "SENSITIVE")
    if _prompt(text) != "PROMPT":
        invalid(stats, "UNSAFE_PROSE")
    if (
        "{" in text
        or re.search(r"(?<!\w)(?:null|true|false|-?\d+(?:\.\d+)?)\s*$", text)
        or re.match(r"^(?:null|true|false|-?\d+)(?!\w)", text)
    ):
        invalid(stats, "MULTIPLE_JSON_BLOCKS")
    if (
        re.search(r'[\[\]}\x60"\\\x00-\x08\x0b\x0c\x0e-\x1f]', text)
        or text[0] in ",:="
        or text[-1] in ",="
        or not any(ch.isalpha() for ch in text)
    ):
        invalid(stats, "JSON_INVALID")


def extract(text, stats):
    """Consume exactly one complete outer object. No recursive unwrapping."""
    stats.update(shape="UNKNOWN", object_valid=False)
    if len(text) > MAX_BYTES:
        invalid(stats, "SIZE")
    body = text.strip(SPACE)
    if not body:
        invalid(stats, "TEXT_EMPTY")
    if "\x60\x60\x60" in body and not body.startswith(("{", "[", '"')):
        stats["shape"] = "FENCED"
        fence = FENCE.search(body)
        if not fence:
            invalid(stats, "FENCED_JSON_INVALID")
        before, after = body[: fence.start()], body[fence.end() :]
        if "\x60\x60\x60" in before + after:
            invalid(stats, "MULTIPLE_JSON_BLOCKS")
        _prose(before, stats)
        _prose(after, stats)
        body = fence.group(1).strip(SPACE)
        bad = "FENCED_JSON_INVALID"
    else:
        bad = "JSON_INVALID"
        if body.startswith(("[", '"')):
            invalid(stats, bad)
        if not body.startswith("{"):
            offset = body.find("{")
            if offset < 0:
                stats["shape"] = "PROSE"
                invalid(stats, "PROSE_WITHOUT_JSON")
            _prose(body[:offset], stats)
            body = body[offset:]
            stats["shape"] = "PROSE_OBJECT"
        else:
            stats["shape"] = "BARE"
    result = _read(body, 0)
    if not result or not isinstance(result[0], dict):
        invalid(stats, bad)
    obj, end = result
    tail = body[end:].strip(SPACE)
    if tail:
        if "{" in tail:
            invalid(stats, "MULTIPLE_JSON_BLOCKS")
        if stats["shape"] == "FENCED":
            invalid(stats, bad)
        _prose(tail, stats)
        stats["shape"] = "PROSE_OBJECT"
    try:
        safe = not contains_credentials(obj)
    except RecursionError:
        safe = False
    if not safe:
        invalid(stats, "SENSITIVE")
    stats["object_valid"] = True
    return obj
