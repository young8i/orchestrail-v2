"""Read-only 196 preflight. Use the same private injection and probes as launchd."""

import logging
import os
from pathlib import Path
import resource
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import engineer197 as launcher  # noqa: E402
import service  # noqa: E402


def configure():
    launcher.require(Path.cwd() == service.ROOT == launcher.APP)
    service.configure("api")


def main():
    launcher.require(sys.argv[1:] == ["--json"])
    configure()
    from orchestrail_v2.infra.preflight import main as preflight

    return preflight()


if __name__ == "__main__":
    os.umask(0o077)
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    logging.disable(logging.CRITICAL)
    try:
        raise SystemExit(main())
    except Exception:
        print("preflight refused", file=sys.stderr)
        raise SystemExit(2)
