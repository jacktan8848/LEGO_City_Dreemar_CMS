#!/usr/bin/env bash
# ================================================================
#  Dreemar CMS — 交付包一键自检 (macOS / Linux)
#
#  用法：
#      cd gateway && ./verify.sh
#
#  退出码 0 = 环境就绪，可以启动 ./start_all.command
# ================================================================
set -u
cd "$(dirname "$0")"

echo
echo "================================================================"
echo "  Dreemar CMS - Delivery Package Self-Check"
echo "================================================================"

if [ -x ".venv/bin/python" ]; then
    PY=".venv/bin/python"
    echo "  Using: .venv/bin/python"
else
    PY="python3"
    echo "  No .venv found, using system python3."
    echo "  Create it with:  python3 -m venv .venv"
    echo "                    .venv/bin/pip install -r cms/requirements.txt"
    echo "                    pip install paho-mqtt"
    echo
fi

"$PY" verify.py
RC=$?

echo
if [ "$RC" -eq 0 ]; then
    echo "  RESULT: PASS - ready to start."
    echo "  Run:  ./start_all.command"
else
    echo "  RESULT: FAIL - fix the FAIL items above, then run this again."
fi
echo

exit $RC
