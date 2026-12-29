"""Screenshots are rendered from fixed strings, never arbitrary DOM pixels.

Also reject PNG metadata (including compressed text), malformed/trailing
chunks, and textual credential indicators before choosing a storage identity.
"""

import struct
import zlib

from ..ai.redaction import contains_credentials, SENSITIVE

PNG = b"\x89PNG\r\n\x1a\n"


def sensitive(raw):
    text = raw.decode("utf-8", errors="replace")
    return bool(SENSITIVE.search(text) or contains_credentials(text))


def unsafe_image(raw):
    if len(raw) > 8_000_000:
        return True
    if not raw.startswith(PNG):
        # Legacy text-only evidence observations still require the whole scan.
        return sensitive(raw) or not raw.isascii() or not raw.isalpha()
    if sensitive(raw):
        return True
    pos, chunks = len(PNG), []
    while pos + 12 <= len(raw):
        size, name = struct.unpack_from(">I4s", raw, pos)
        end = pos + size + 12
        if (
            name
            not in {
                b"IHDR",
                b"PLTE",
                b"IDAT",
                b"IEND",
                b"sRGB",
                b"pHYs",
                b"gAMA",
                b"cHRM",
                b"tRNS",
            }
            or end > len(raw)
            or zlib.crc32(raw[pos + 4 : end - 4])
            != struct.unpack_from(">I", raw, end - 4)[0]
        ):
            return True
        chunks.append(name)
        pos = end
        if name == b"IEND":
            break
    return not (
        chunks
        and chunks[0] == b"IHDR"
        and chunks[-1] == b"IEND"
        and b"IDAT" in chunks
        and pos == len(raw)
    )
