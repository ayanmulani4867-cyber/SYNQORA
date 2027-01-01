#!/bin/sh
# Combined single-container launcher for platforms without a separate free worker service (e.g. Render Free).
# Starts the background worker (unless START_WORKER=false) alongside Gunicorn and forwards SIGTERM/SIGINT cleanly.
set -eu

WORKER_SUB_PID=""
GUNICORN_PID=""
STOPPING=0

cleanup() {
    STOPPING=1
    if [ -n "$GUNICORN_PID" ] && kill -0 "$GUNICORN_PID" 2>/dev/null; then
        kill -TERM "$GUNICORN_PID" 2>/dev/null || true
    fi
    if [ -n "$WORKER_SUB_PID" ] && kill -0 "$WORKER_SUB_PID" 2>/dev/null; then
        kill -TERM "$WORKER_SUB_PID" 2>/dev/null || true
    fi
    wait 2>/dev/null || true
    exit 0
}

trap cleanup TERM INT

if [ "${START_WORKER:-true}" = "true" ]; then
    echo "[start_combined] Starting SYNQORA background worker..."
    (
        CHILD_PID=""
        W_STOP=0
        stop_worker() {
            W_STOP=1
            if [ -n "$CHILD_PID" ] && kill -0 "$CHILD_PID" 2>/dev/null; then
                kill -TERM "$CHILD_PID" 2>/dev/null || true
                wait "$CHILD_PID" 2>/dev/null || true
            fi
            exit 0
        }
        trap stop_worker TERM INT
        while [ "$W_STOP" -eq 0 ]; do
            python -m backend.worker &
            CHILD_PID=$!
            wait "$CHILD_PID" || true
            CHILD_PID=""
            if [ "$W_STOP" -eq 1 ]; then
                exit 0
            fi
            echo "[start_combined] Worker exited; restarting in 5s..."
            sleep 5
        done
    ) &
    WORKER_SUB_PID=$!
fi

echo "[start_combined] Starting SYNQORA Gunicorn on port ${PORT:-5000} (workers=${GUNICORN_WORKERS:-1})..."
gunicorn -c deploy/gunicorn.conf.py "backend.app:create_app()" &
GUNICORN_PID=$!

# Exit if Gunicorn stops so the platform restarts the container cleanly.
wait "$GUNICORN_PID"
STATUS=$?
if [ "$STOPPING" -eq 0 ]; then
    cleanup || true
fi
exit "$STATUS"
