"""Scan the entire stream before publishing any tail, including chunk boundaries."""

import hashlib
import re
from threading import Lock

from ..ai import redaction

LIMIT = 2 * 1024 * 1024
ENVIRONMENT = re.compile(
    r"(?i)ENOSPC|ENOMEM|EAI_AGAIN|ENOTFOUND|ECONN(?:REFUSED|RESET)|no space left|"
    r"permission denied|not found: command|command not found|could not resolve|"
    r"network is unreachable|out of memory|connection (?:refused|timed out)|"
    r"failed to (?:download|fetch)|unable to (?:download|resolve)|no such file or directory"
)
PRIVATE = re.compile(
    r"(?i)(?:^|[\s=\"'(])(?:[a-z]:[\\/]|/(?:private|tmp|home|root|users|var|etc|opt)/)"
    r"|(?:orchestrail_|clean_|quarantine_|gitlab_|[a-z]+_proxy)\w*\s*="
    r"|(?:\x00|\x1b)|[a-z]+://[^/\s]+@"
)


def sensitive(text):
    if any(secret in text for secret in redaction.secrets()):
        return True
    # Limit the cost of the general credential regex on very long words. Retain
    # prefixes and suffixes around separators (and all literal secret matches).
    compact = re.sub(r"([a-zA-Z])\1{256,}", lambda m: m[1] * 16, text)
    if re.search(r"[\w-]{512}", compact):
        return True
    return bool(
        PRIVATE.search(compact)
        or redaction.SENSITIVE.search(compact)
        or redaction.contains_credentials(compact)
        or redaction.clean(compact) != compact
    )


class Output:
    def __init__(self):
        self.lock = Lock()
        self.tail = bytearray()
        self.digest = hashlib.sha256()
        self.total = 0
        self.quarantined = self.environment = False
        self.overlap = max([4096, *(len(s.encode()) for s in redaction.secrets())])

    def consume(self, stream):
        try:
            while chunk := stream.read1(65536):
                self.append(chunk)
        except Exception:
            self.quarantined = True
        finally:
            stream.close()

    def append(self, chunk):
        with self.lock:
            self.total += len(chunk)
            self.digest.update(chunk)
            window = (self.tail[-self.overlap :] + chunk).decode("utf-8", "replace")
            self.quarantined |= sensitive(window) or bool(re.search(r"\s{2048}", window))
            self.environment |= bool(ENVIRONMENT.search(window))
            self.tail.extend(chunk)
            del self.tail[:-LIMIT]

    def snapshot(self):
        with self.lock:
            if self.quarantined:
                return True, ("Restricted capture " + self.digest.hexdigest()).encode()
            text = self.tail.decode("utf-8", "replace")
            if self.total > LIMIT:
                text = "[已截断前部]\n" + text[64:]
            encoded = text.encode()
            if len(encoded) > LIMIT:
                return True, ("Restricted capture " + self.digest.hexdigest()).encode()
            return False, encoded
