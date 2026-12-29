#!/bin/sh
# Launch by double-click on the mn01 desktop. Do not pipe or record this terminal.
set -eu
umask 077
case "${SSH_CONNECTION-}${SSH_TTY-}${SSH_CLIENT-}" in
    "") ;;
    *) echo '请在 mn01 桌面本机打开。'; exit 1 ;;
esac
cd "$HOME/Orchestrail196"
exec ./bin/python3.12 -IB ./deploy/mn01/access/engineer197.py
