"""Run the rescue app locally without editing or printing environment secrets."""
import argparse
import os
from pathlib import Path
import subprocess
import sys

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("stub", "maas"), required=True)
    parser.add_argument("--port", type=int, default=8092)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise SystemExit("Choose a local port between 1024 and 65535.")
    if not args.env_file.is_file():
        raise SystemExit("The selected local environment file does not exist.")
    child_env = dict(os.environ)
    child_env.update({key: value for key, value in dotenv_values(args.env_file).items() if value is not None})
    child_env.update(APP_MODE="local", MODEL_MODE=args.mode)
    if args.mode == "maas" and not child_env.get("MAAS_API_KEY", "").strip():
        raise SystemExit("MaaS key is not configured locally; no server or model request started.")
    print(f"YourWorld rescue: http://127.0.0.1:{args.port}/rescue ; mode={args.mode}", flush=True)
    print("MaaS mode applies to rescue only; the legacy badge endpoint never falls back to stub.", flush=True)
    return subprocess.call([sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", str(args.port)], cwd=ROOT, env=child_env)


if __name__ == "__main__":
    raise SystemExit(main())
