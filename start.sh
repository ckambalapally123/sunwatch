#!/usr/bin/env bash
# Edit the two lines below, then run:  ./start.sh
# ---------------------------------------------------------------
export PVS_HOST="192.168.1.50"      # <-- your PVS gateway's IP address
export PVS_SERIAL_LAST5="A1234"     # <-- last 5 characters of the PVS serial number
# ---------------------------------------------------------------
export POLL_SECONDS=30
export PORT=5050

cd "$(dirname "$0")"
python3 app.py
