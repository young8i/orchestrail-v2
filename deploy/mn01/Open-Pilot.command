#!/bin/sh
set -eu
umask 077
ulimit -c 0
cd "$(dirname "$0")"
test "$(id -un)" = mn01
test "$(stat -f '%Su' /dev/console)" = mn01
exec ./Owner "$PWD/private" >/dev/null 2>&1
