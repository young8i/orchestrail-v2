#!/bin/sh
set -eu
umask 077
ulimit -c 0
cd "$(dirname "$0")/../../.."
test "$(id -un)" = mn01
test "$(stat -f '%Su' /dev/console)" = mn01
test -t 0
exec ./release/.venv/bin/python -I -B -c '
import getpass, os, resource, sys, warnings
from pathlib import Path
warnings.simplefilter("error", getpass.GetPassWarning)
if not sys.stdin.isatty() or resource.getrlimit(resource.RLIMIT_CORE)[0]:
    sys.exit(1)
base = Path("pilot-9e8760afe0c2/gitlab")
assert base.resolve()==Path.cwd()/base
dest = base/"observe-190"
dest.mkdir(mode=0o700)
created=[]
try:
    for name in ("ORDER_API", "SHOP_WEB"):
        value=getpass.getpass(name+" read_api (hidden): ")
        if not value.isascii() or not value.isprintable() or " " in value or len(value)<16:
            raise ValueError()
        path=dest/("ORCHESTRAIL_GITLAB_OBSERVER_"+name)
        with path.open("x") as f:
            created.append(path)
            f.write(value)
        del value
except BaseException:
    for path in created:
        path.unlink()
    dest.rmdir()
    sys.exit("Stopped")
print("STAGED 2 / NOT ACTIVE")
'
