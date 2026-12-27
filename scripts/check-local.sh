#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
port=$(sed -n 's/^PORT=//p' .env)
token=$(sed -n 's/^LOCAL_TOKEN=//p' .env)
[[ "$port" =~ ^[0-9]+$ && "$token" =~ ^[a-zA-Z0-9_-]{32,}$ ]] || exit 1
base="http://127.0.0.1:$port"
curl --fail --silent --show-error "$base/health"
printf 'Authorization: Bearer %s\n' "$token" | curl --fail-with-body --silent --show-error \
  --header @- --header 'Content-Type: application/json' \
  --data "{\"day\":\"$(date +%F)\",\"interests\":[\"Cocina\",\"Dibujo\",\"Música\"],\"recent\":[]}" \
  "$base/v1/challenges/daily"
