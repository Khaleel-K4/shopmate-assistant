#!/usr/bin/env bash
# Deploy the latest code on the AWS server (step 6.5). Every deploy is this one command,
# run on the server as the normal user (NOT with sudo; it asks for sudo where needed):
#     bash deploy/aws/update.sh
#
# 1. git pull: the commit GitHub has on main (the server's deploy key can only read).
# 2. Build the new image while the old container keeps serving, then swap containers.
# 3. Show what is running, and which commit is live.

set -euo pipefail

cd "$(dirname "$0")" # deploy/aws, where compose.yml is

# As the normal user: the deploy key lives in this user's ~/.ssh, not root's.
commit_before=$(git -C ../.. rev-parse HEAD)
git -C ../.. pull --ff-only

# --env-file: the secrets file fills in ${APP_DOMAIN} in compose.yml (the app container
# reads the same file through env_file:). Only root can read it, hence sudo.
sudo docker compose --env-file /etc/shopmate/app.env up -d --build

# Caddy reads the Caddyfile through a file mount, and Compose doesn't restart a container
# when only a mounted file's content changed. So restart Caddy when this pull changed it
# (a second or two without HTTPS; the certificates are kept in their volume).
if ! git -C ../.. diff --quiet "$commit_before" HEAD -- deploy/aws/Caddyfile; then
    echo "The Caddyfile changed: restarting Caddy."
    sudo docker compose --env-file /etc/shopmate/app.env restart caddy
fi

# Old images pile up with every deploy, and the disk is small (20 GB).
sudo docker image prune -f

sudo docker compose --env-file /etc/shopmate/app.env ps
echo
echo "Live commit: $(git -C ../.. log -1 --format='%h %s')"
echo "The app needs about a minute to load the embedding model before it answers."
