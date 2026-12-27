#!/usr/bin/env bash
# SteamOS / Linux launcher.
exec python3 "$(dirname -- "$(readlink -f -- "${BASH_SOURCE[0]}")")/ngcfarm_update.py" --pause "$@"
