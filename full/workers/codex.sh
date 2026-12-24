#!/bin/sh
# needs: codex installed and signed in by the owner
# not run: install and sign-in are the owner's
HOME="$MATE_WORK"
export HOME
exec codex "$@"
