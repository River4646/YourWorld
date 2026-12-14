"""Authenticated readiness without printing configuration or credentials."""
import json
import os
import sys
import urllib.request


def main():
    try:
        mode = os.environ["MODEL_MODE"]
        request = urllib.request.Request(
            "http://127.0.0.1:8000/api/v1/rescue/config",
            headers={"X-Demo-Token": os.environ["DEMO_ACCESS_TOKEN"]},
        )
        with urllib.request.urlopen(request, timeout=3) as response:
            return 0 if json.load(response).get("mode") == mode else 1
    except Exception:
        return 1


if __name__ == "__main__":
    sys.exit(main())
