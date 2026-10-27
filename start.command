#!/bin/bash
# Double-click to start Hire Standards. Leave this window open while you use it.
cd "$(dirname "$0")"
if curl -s -o /dev/null http://localhost:8000/api/state; then
  echo "Already running."
else
  python3 server.py &
  sleep 1
fi
open "http://localhost:8000"
wait
