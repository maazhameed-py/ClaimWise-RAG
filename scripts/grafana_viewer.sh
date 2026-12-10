#!/usr/bin/env bash
# Create (or reset) the read-only Grafana viewer for the marker. Run on the server from the repo root.
#   ./scripts/grafana_viewer.sh <password>      # user is "viewer"; needs GRAFANA_ADMIN_PASSWORD in .env
set -euo pipefail

password=${1:?usage: grafana_viewer.sh <viewer-password>}
admin_password=$(sed -n 's/^GRAFANA_ADMIN_PASSWORD=//p' .env | tr -d "'\"")
api=http://localhost:8080/grafana/api

user_id=$(curl -s -u "admin:$admin_password" "$api/users/lookup?loginOrEmail=viewer" | sed -n 's/.*"id":\([0-9]*\).*/\1/p')
if [ -z "$user_id" ]; then
  curl -sf -u "admin:$admin_password" -H 'Content-Type: application/json' "$api/admin/users" \
    -d "{\"name\":\"Viewer\",\"login\":\"viewer\",\"email\":\"viewer@claimwise.local\",\"password\":\"$password\"}" >/dev/null
else
  curl -sf -u "admin:$admin_password" -X PUT -H 'Content-Type: application/json' \
    "$api/admin/users/$user_id/password" -d "{\"password\":\"$password\"}" >/dev/null
fi
echo "Grafana user 'viewer' is ready (Viewer role: can open dashboards, cannot edit)."
