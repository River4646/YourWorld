#!/bin/sh
set -eu

echo "YourWorld: checking and applying packaged database migrations."
python -m alembic upgrade head
echo "YourWorld: starting local rescue application."
exec python -m uvicorn backend.main:app --host 0.0.0.0 --port 8000
