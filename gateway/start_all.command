#!/bin/bash
# ======================================================================
#  Dreemar CMS + Gateway — macOS launcher
#  Double-click this file to bring up the whole stack:
#    - tlr_gateway.py   -> http://localhost:8080   (Unity integration)
#    - cms/app.py       -> http://localhost:5001   (control room)
#  then opens the CMS in Google Chrome.
#
#  Port 5001 is used because macOS AirPlay Receiver owns 5000.
#  First run sets up a Python virtual-env and installs dependencies
#  (needs internet the first time only). Close this Terminal window to
#  stop the CMS; run stop_all.command (or the printed kill lines) to
#  stop the gateway.
# ======================================================================

cd "$(dirname "$0")" || exit 1

CMS_PORT=5001
GATEWAY_PORT=8080
export CMS_PORT

echo "======================================================================"
echo "  Dreemar CMS + Gateway launcher"
echo "  Folder: $(pwd)"
echo "  CMS port: $CMS_PORT   Gateway port: $GATEWAY_PORT"
echo "======================================================================"

# --- 0. Free the ports (kill any previous instance) ------------------
for port in "$CMS_PORT" "$GATEWAY_PORT"; do
  PID=$(lsof -ti tcp:"$port" 2>/dev/null)
  if [ -n "$PID" ]; then
    echo "[ .. ] Freeing port $port (killing PID $PID)"
    kill $PID 2>/dev/null
    sleep 1
  fi
done

# --- 1. Python check -------------------------------------------------
if ! command -v python3 >/dev/null 2>&1; then
  echo "[FAIL] python3 not found. Install Python 3 first (e.g. from python.org)."
  echo "Press any key to close."; read -n 1; exit 1
fi
echo "[ OK ] $(python3 --version)"

# --- 2. Virtual-env + dependencies -----------------------------------
if [ ! -d .venv ]; then
  echo "[ .. ] Creating virtual-env (.venv) ..."
  python3 -m venv .venv || { echo "[FAIL] could not create venv"; read -n 1; exit 1; }
fi
# shellcheck disable=SC1091
source .venv/bin/activate

echo "[ .. ] Installing / verifying dependencies ..."
python -m pip install --quiet --upgrade pip
if ! python -m pip install --quiet -r cms/requirements.txt paho-mqtt; then
  echo "[FAIL] dependency install failed (are you online?). Fix, then re-run."
  echo "Press any key to close."; read -n 1; exit 1
fi
echo "[ OK ] Dependencies ready."

# --- 3. Start the gateway (background, survives this window) ----------
echo "[ .. ] Starting gateway on :$GATEWAY_PORT ..."
nohup python tlr_gateway.py > gateway.log 2>&1 &
GATEWAY_PID=$!
echo "$GATEWAY_PID" > gateway.pid
echo "[ OK ] Gateway PID $GATEWAY_PID  (log: gateway.log)"

# --- 4. Start the CMS (background, survives this window) --------------
echo "[ .. ] Starting CMS on :$CMS_PORT ..."
nohup python cms/app.py > cms/cms.log 2>&1 &
CMS_PID=$!
echo "$CMS_PID" > cms.pid
echo "[ OK ] CMS PID $CMS_PID  (log: cms/cms.log)"

# --- 5. Wait for the CMS port to answer, then open Chrome ------------
echo "[ .. ] Waiting for the CMS to come up ..."
for i in $(seq 1 30); do
  if nc -z localhost "$CMS_PORT" >/dev/null 2>&1; then break; fi
  sleep 1
done

echo "----------------------------------------------------------------------"
if nc -z localhost "$CMS_PORT" >/dev/null 2>&1; then
  echo "[ OK ] CMS is up      -> http://localhost:$CMS_PORT  (login: admin / dreemar2026)"
else
  echo "[WARN] CMS not answering on :$CMS_PORT yet — check cms/cms.log"
fi
if nc -z localhost "$GATEWAY_PORT" >/dev/null 2>&1; then
  echo "[ OK ] Gateway is up  -> http://localhost:$GATEWAY_PORT/status"
else
  echo "[WARN] Gateway not answering on :$GATEWAY_PORT — check gateway.log"
fi
echo "----------------------------------------------------------------------"

open -a "Google Chrome" "http://localhost:$CMS_PORT"

echo
echo "To stop:  kill \$(cat gateway.pid) \$(cat cms.pid)   (or run stop_all.command)"
echo "Leave this window open. Press any key to close it (servers keep running)."
read -n 1
