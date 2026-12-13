#!/usr/bin/env bash
# One command to set up and run Sunalyzer from source (macOS / Linux), from
# any folder:
#
#   local_testing/run-local.sh                 set up if needed, then run
#   local_testing/run-local.sh --reconfigure   answer the setup questions again
#   local_testing/run-local.sh --no-discovery  skip the network search
#
# Steps: create .venv and install requirements (first run or when
# requirements.txt changes) -> create data/config.yml with a few questions
# (first run) or update the data logger's IP if it moved -> check the
# inverter with the probe tool -> start the grabber (backend) and web server
# (frontend) and follow the grabber log. Ctrl-C stops everything.
set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$(pwd)

# --- 1. Python environment ---------------------------------------------------
if [ ! -x .venv/bin/python ]; then
    PYTHON=$(command -v python3.12 || command -v python3 || true)
    if [ -z "$PYTHON" ]; then
        echo "Python 3 not found. On macOS: brew install python@3.12"
        exit 1
    fi
    echo "Creating Python environment in .venv with $PYTHON ..."
    "$PYTHON" -m venv .venv || exit 1
fi
PY="$ROOT/.venv/bin/python"
if [ ! -f .venv/.requirements-installed ] || [ requirements.txt -nt .venv/.requirements-installed ]; then
    echo "Installing Python requirements ..."
    "$PY" -m pip install -q --disable-pip-version-check -r requirements.txt || exit 1
    touch .venv/.requirements-installed
fi

# --- 2. Refuse to run twice --------------------------------------------------
if pgrep -f "backend/(grabber|server)\.py" >/dev/null; then
    echo "Sunalyzer already seems to be running (grabber or server):"
    pgrep -fl "backend/(grabber|server).py"
    echo "Stop it first (Ctrl-C in its terminal), then run this again."
    exit 1
fi

# --- 3. Configuration and data logger discovery ------------------------------
"$PY" backend/tools/setup_local.py "$@" || exit 1

# --- 4. Check the inverter before starting -----------------------------------
echo
echo "Checking the inverter ..."
if ! "$PY" backend/tools/probe_device.py; then
    echo
    echo "The inverter could not be read; not starting Sunalyzer."
    echo "On macOS, 'No route to host' usually means this terminal app lacks"
    echo "Local Network permission (System Settings > Privacy & Security)."
    exit 1
fi

# --- 5. Start backend, frontend and log tail ---------------------------------
PORT=$("$PY" -c "import yaml; print(yaml.safe_load(open('data/config.yml'))['server']['port'])")
echo
echo "Sunalyzer is running: http://localhost:$PORT   (Ctrl-C to stop)"
echo "Grabber log (data/grabber.log) follows; one reading is logged per minute."
echo "Web server log: data/server.log"
echo

# The grabber starts a fresh log on every start. Remove the old one first so
# tail -F waits for the new file and shows it from its first line.
rm -f data/grabber.log
tail -n +1 -F data/grabber.log 2>/dev/null & TAIL=$!
"$PY" "$ROOT/backend/grabber.py" & GRABBER=$!
"$PY" "$ROOT/backend/server.py" & SERVER=$!
stop() {
    echo
    echo "Stopping Sunalyzer ..."
    kill $GRABBER $SERVER 2>/dev/null
    wait $GRABBER $SERVER 2>/dev/null
    sleep 0.5          # let tail print the grabber's shutdown lines
    kill $TAIL 2>/dev/null
    exit "${1:-0}"
}
trap 'stop 0' INT TERM

# Stop everything if either process dies.
while kill -0 $GRABBER 2>/dev/null && kill -0 $SERVER 2>/dev/null; do
    sleep 2
done
echo "A Sunalyzer process stopped unexpectedly; see data/grabber.log and data/server.log."
stop 1
