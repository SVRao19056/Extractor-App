#!/usr/bin/env sh
# usage: scripts/dev.sh <init|check|setup|reset|bse ...>
exec python3 "$(dirname "$0")/devtool.py" "$@"
