"""Offline fixture runner. Produces a deterministic fixture image, never a live claim."""

import json
import struct
import zlib

import httpx

from .port import Step, Observation


def fixture_png(passed):
    def chunk(name, data):
        return (
            struct.pack(">I", len(data))
            + name
            + data
            + struct.pack(">I", zlib.crc32(name + data))
        )

    color = b"\x08\x84\x59" if passed else b"\xba\x24\x42"
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 48, 24, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + color * 48) * 24))
        + chunk(b"IEND", b"")
    )


class DeterministicRunner:
    def run(self, step: Step) -> Observation:
        with httpx.Client(base_url=step.url, trust_env=False) as client:
            html = client.get("/").raise_for_status().content
            raw = client.get("/api/order").raise_for_status().content
        passed = (
            json.loads(raw) == {"status": "paid"} and b"<output>paid</output>" in html
        )
        return Observation(passed, raw + b"\n" + html, fixture_png(passed), "offline")
