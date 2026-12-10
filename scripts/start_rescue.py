"""Run YourWorld on the local loopback without editing or printing environment secrets."""
import argparse
import os
from pathlib import Path
import sys

from dotenv import dotenv_values
import uvicorn

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("stub", "maas"), required=True)
    parser.add_argument("--port", type=int, default=8092)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    parser.add_argument("--local-play", action="store_true", help="Play /rescue and /world without the demo token via the exact local URL.")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise SystemExit("Choose a local port between 1024 and 65535.")
    if not args.env_file.is_file():
        raise SystemExit("The selected local environment file does not exist.")
    os.environ.update({key: value for key, value in dotenv_values(args.env_file).items() if value is not None})
    os.environ.update(APP_MODE="local", MODEL_MODE=args.mode)
    if args.mode == "maas" and not os.environ.get("MAAS_API_KEY", "").strip():
        raise SystemExit("MaaS key is not configured locally; no server or model request started.")
    sys.path.insert(0, str(ROOT))
    from backend.config import settings
    from backend.main import app

    if args.local_play:
        if settings().app_profile != "demo":
            parser.error("--local-play requires APP_PROFILE=demo.")
        app.state.local_play_port = args.port
    url = f"http://127.0.0.1:{args.port}"
    access = "local play" if args.local_play else "demo token required"
    print(f"YourWorld: {url}/rescue ({args.mode}, {access})", flush=True)
    print(f"Workshop: {url}/world", flush=True)
    uvicorn.run(app, host="127.0.0.1", port=args.port, proxy_headers=False)


if __name__ == "__main__":
    raise SystemExit(main())
