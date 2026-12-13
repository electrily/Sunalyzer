#!/usr/bin/env bash
# Runs Sunalyzer from source without Docker (macOS / Linux).
# Works from any folder. Starts the grabber and the web server, shows the
# grabber log, and stops both on Ctrl-C.
#
# First time only:  python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt
#                   mkdir -p data && cp templates/config.yml data/config.yml  (then edit it)
set -u
cd "$(dirname "$0")/.." || exit 1

if [ ! -x .venv/bin/python ]; then
    echo "No .venv found in $(pwd). Create it first:"
    echo "  python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt"
    exit 1
fi
if [ ! -f data/config.yml ]; then
    echo "No data/config.yml found. Copy templates/config.yml there and edit it."
    exit 1
fi

PY=.venv/bin/python
echo "Checking the device with the probe tool..."
if ! $PY backend/tools/probe_device.py; then
    echo
    echo "The device could not be read; not starting Sunalyzer."
    echo "On macOS, 'No route to host' usually means this terminal app lacks"
    echo "Local Network permission (System Settings > Privacy & Security)."
    exit 1
fi

PORT=$($PY -c "import yaml; print(yaml.safe_load(open('data/config.yml'))['server']['port'])")
touch data/grabber.log
$PY backend/grabber.py & GRABBER=$!
$PY backend/server.py & SERVER=$!
trap 'echo; echo "Stopping..."; kill $GRABBER $SERVER 2>/dev/null; wait; exit 0' INT TERM

echo
echo "Sunalyzer is running: http://localhost:$PORT  (Ctrl-C to stop)"
echo "Grabber log (data/grabber.log):"
tail -n 0 -f data/grabber.log & TAIL=$!
trap 'echo; echo "Stopping..."; kill $GRABBER $SERVER $TAIL 2>/dev/null; wait; exit 0' INT TERM

# Exit if either process dies.
while kill -0 $GRABBER 2>/dev/null && kill -0 $SERVER 2>/dev/null; do
    sleep 2
done
echo "A Sunalyzer process stopped unexpectedly; see data/grabber.log and data/server.log."
kill $GRABBER $SERVER $TAIL 2>/dev/null
exit 1
