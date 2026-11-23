#!/bin/bash
# Stop the Dreemar CMS + gateway started by start_all.command
cd "$(dirname "$0")" || exit 1
for f in gateway.pid cms.pid; do
  if [ -f "$f" ]; then
    PID=$(cat "$f")
    if kill "$PID" >/dev/null 2>&1; then
      echo "[ OK ] stopped PID $PID ($f)"
    else
      echo "[ -- ] PID $PID not running ($f)"
    fi
    rm -f "$f"
  fi
done
# Fallback: kill by port
for port in 5001 5000 8080; do
  PID=$(lsof -ti tcp:"$port" 2>/dev/null)
  [ -n "$PID" ] && kill $PID 2>/dev/null && echo "[ OK ] freed port $port (PID $PID)"
done
echo "Done. Press any key to close."; read -n 1
