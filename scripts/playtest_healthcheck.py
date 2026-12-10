"""Authenticated readiness without printing configuration or credentials."""
import json
import os
import sys
import urllib.request


def main():
    try:
        mode = os.environ["MODEL_MODE"]
        routes = {"world": "rules" if mode == "stub" else mode, "rescue": mode}
        for route, expected_mode in routes.items():
            request = urllib.request.Request(
                f"http://127.0.0.1:8000/api/v1/{route}/config",
                headers={"X-Demo-Token": os.environ["DEMO_ACCESS_TOKEN"]},
            )
            with urllib.request.urlopen(request, timeout=3) as response:
                if json.load(response).get("mode") != expected_mode:
                    return 1
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    sys.exit(main())
