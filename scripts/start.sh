#!/usr/bin/env bash
# Starts ShopMate inside the Docker container (the Dockerfile's CMD).
# For local development, see "Run locally" in README.md.
#
# Two programs run side by side in one container:
#   FastAPI   on 127.0.0.1:8000   internal: reachable only from inside the container, so
#                                 the API (and its /docs page) is never public
#   Streamlit on 0.0.0.0:7860     the container's only public port (on AWS, Caddy in
#                                 front of it adds HTTPS: deploy/aws)
# The UI talks to the API over HTTP, exactly like on the laptop.
#
# The programs are started directly from the virtual environment, not with `uv run`:
# uv run would check and sync the environment at every start (slower, needs write access).

set -eu

# Only the AWS Compose service opts in. Its sole ingress is Caddy, which
# replaces forwarding headers. Never publish this container port directly.
if [ "${SHOPMATE_UI:-streamlit}" = react ]; then
    exec uvicorn shopmate.api.app:production --factory --host 0.0.0.0 --port 7860 \
        --no-access-log --proxy-headers --forwarded-allow-ips='*'
fi

API_URL="http://127.0.0.1:8000"

# 1. Start the API in the background ("&"), so this script can go on.
uvicorn shopmate.api.app:app --host 127.0.0.1 --port 8000 &
api_pid=$!

# 2. Wait until the API answers /health. It loads the embedding model before it starts
#    answering, which takes a few seconds. Until the UI is up, nothing answers on 7860,
#    instead of our login page failing with "Can't reach the API".
api_ready=false
for _ in $(seq 1 60); do
    if ! kill -0 "$api_pid" 2>/dev/null; then
        echo "The API stopped while starting (its error is printed above)." >&2
        exit 1
    fi
    if python -c "import urllib.request; urllib.request.urlopen('$API_URL/health', timeout=2)" 2>/dev/null; then
        api_ready=true
        break
    fi
    sleep 2
done
if [ "$api_ready" = false ]; then
    echo "The API did not answer /health within 2 minutes." >&2
    exit 1
fi

# 3. Start the UI, also in the background, pointed at the internal API.
SHOPMATE_API_URL="$API_URL" streamlit run ui/app.py --server.address 0.0.0.0 --server.port 7860 &
ui_pid=$!

# 4. When the container is told to stop (docker stop, or a deploy), it gets a
#    SIGTERM. Pass it on to both programs, so the API shuts down cleanly and sends its last
#    traces to Langfuse. Without this trap the signal would be ignored (the container's
#    first process ignores signals it has no handler for) and both would be killed after 10 s.
stop_both() {
    kill -TERM "$api_pid" "$ui_pid" 2>/dev/null || true
}
trap stop_both TERM INT

# 5. Wait until EITHER program stops (a crash, or the stop signal above), then stop the
#    other one too. The container then ends instead of staying half-working (a UI with no
#    API behind it): Docker restarts it (restart: unless-stopped) and the logs show why.
status=0
wait -n || status=$?
stop_both
wait || true
exit "$status"
