#!/bin/sh
set -eu
umask 077
ulimit -c 0
cd "$(dirname "$0")/../.."
test "$(id -un)" = mn01
test "$(stat -f '%Su' /dev/console)" = mn01
private="$PWD/../pilot-9e8760afe0c2/owner-188/private"
test -f "$private/owner.se"
test -f "$private/owner.pub"
exec ./Draft190 "$private" >/dev/null 2>&1
