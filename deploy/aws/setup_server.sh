#!/usr/bin/env bash
# One-time setup of a fresh Ubuntu 24.04 EC2 server for ShopMate (step 6.5).
#
# Run on the server, from the cloned repository:
#     sudo bash deploy/aws/setup_server.sh
# Safe to run again: every step checks first whether it is already done.

set -euo pipefail

if [ "$(id -u)" -ne 0 ]; then
    echo "Run it with sudo: sudo bash deploy/aws/setup_server.sh" >&2
    exit 1
fi

# 1. Docker, its build tool and the "docker compose" command, from Ubuntu's own packages.
if ! command -v docker >/dev/null; then
    apt-get update
    apt-get install -y docker.io docker-buildx docker-compose-v2
fi
systemctl enable --now docker

# 2. 2 GB of swap: emergency memory on disk. The server has 2 GB of RAM; PyTorch, the
#    embedding model and Streamlit use most of it, and building the image needs more.
if ! swapon --show | grep -q /swapfile; then
    fallocate -l 2G /swapfile
    chmod 600 /swapfile
    mkswap /swapfile
    swapon /swapfile
    echo "/swapfile none swap sw 0 0" >> /etc/fstab
fi

# 3. The secrets file: a folder and a file that only root can open. Filled by hand
#    afterwards (deploy/aws/README.md, step 4); never in git, never in the image.
install -d -m 700 /etc/shopmate
if [ ! -f /etc/shopmate/app.env ]; then
    install -m 600 /dev/null /etc/shopmate/app.env
fi

# 4. Security updates install by themselves (on by default in Ubuntu's cloud images;
#    installing the package makes sure).
apt-get install -y unattended-upgrades

echo
echo "Server ready: $(docker --version), $(docker compose version)"
echo "Swap: $(swapon --show --noheadings | awk '{print $3}')"
echo "Next: fill /etc/shopmate/app.env (sudo nano /etc/shopmate/app.env), then run:"
echo "    bash deploy/aws/update.sh"
