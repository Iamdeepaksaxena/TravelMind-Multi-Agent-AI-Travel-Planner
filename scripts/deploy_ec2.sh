#!/usr/bin/env bash
# Runs ON the EC2 server (Jenkins sends it over SSH): pull the latest code, rebuild the image,
# swap the container and wait until /api/health answers. The API keys live in ~/travelmind.env
# on the server (chmod 600), never in git.
set -euo pipefail

APP_DIR="$HOME/travelmind"
ENV_FILE="$HOME/travelmind.env"
REPO="https://github.com/Iamdeepaksaxena/TravelMind-Multi-Agent-AI-Travel-Planner.git"
NAME=travelmind

[ -f "$ENV_FILE" ] || { echo "Missing $ENV_FILE (copy your .env there first)"; exit 1; }

if [ -d "$APP_DIR/.git" ]; then
  git -C "$APP_DIR" fetch --quiet origin main
  git -C "$APP_DIR" reset --hard origin/main
else
  git clone --quiet --branch main "$REPO" "$APP_DIR"
fi

docker build -t "$NAME:latest" "$APP_DIR"
docker rm -f "$NAME" 2>/dev/null || true
docker run -d --name "$NAME" --restart unless-stopped --env-file "$ENV_FILE" -p 80:8000 "$NAME:latest"

for i in $(seq 1 20); do
  if curl --fail --silent http://localhost/api/health; then
    echo " <- TravelMind is live"
    docker image prune -f >/dev/null
    exit 0
  fi
  echo "waiting for the app ($i/20)..."
  sleep 5
done
echo "App did not become healthy"
docker logs --tail 40 "$NAME"
exit 1
