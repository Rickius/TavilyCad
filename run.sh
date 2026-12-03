#!/usr/bin/env bash
# One command to set up and start TavilyCAD (macOS/Linux). Needs uv and, for the first run, Node.js.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Add your API keys and model IDs, then run ./run.sh again."
  exit 1
fi
uv sync
if [ ! -f web/dist/index.html ]; then
  (cd web && npm install && npm run build)
fi
exec uv run tavilycad
