#!/bin/sh
# Prepares the server once: makes the passwords and the backup folder.  Usage: sudo sh deploy/setup.sh labels.example.org
set -eu
cd "$(dirname "$0")"
[ $# -eq 1 ] || { echo "Give the address people will use, for example:  sudo sh deploy/setup.sh labels.example.org"; exit 1; }
case "$1" in *[!a-z0-9.-]*|*..*|.*|-*) echo "The address may only have small letters, digits, dots and dashes, without https://"; exit 1;; esac
[ "$(id -u)" = 0 ] || { echo "Run this with sudo. The backup folder has to belong to the app."; exit 1; }
[ ! -e .env ] || { echo "deploy/.env is already there, so nothing was changed. The database keeps the password that is in it."; exit 1; }
random() { od -An -N "$1" -tx1 /dev/urandom | tr -d ' \n'; }
code="$(random 10)"
umask 077
cat > .env <<END
DOMAIN=$1
POSTGRES_PASSWORD=$(random 24)
APM_SETUP_CODE=$code
# 0 leaves out Smart select and Transcribe, for a server with less than 4 GB of memory
SMART=1
END
install -d -o 10001 -g 10001 -m 700 backups
echo "Ready. Start the app with:"
echo "  docker compose -f deploy/compose.yaml up -d --build"
echo "Then open https://$1 and make the owner account with this setup code: $code"
