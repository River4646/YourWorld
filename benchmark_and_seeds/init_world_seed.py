"""Load a registered fixture on a quiescent local benchmark world."""
import argparse
import hmac
import json
import os
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy.engine import make_url

from backend.config import settings
from backend.db_rds import Session
from backend.seed_world import FIXTURES, fixture


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--world-id", required=True, type=lambda value: str(UUID(value)))
    parser.add_argument("--fixture-id", required=True, choices=FIXTURES)
    args = parser.parse_args()
    config = settings()
    supplied = os.environ.get("FIXTURE_ADMIN_TOKEN", "")
    if config.app_mode != "local" or config.app_profile != "benchmark" or make_url(config.database_url.get_secret_value()).host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Fixtures require local+benchmark and a loopback database.")
    if not supplied or not hmac.compare_digest(supplied.encode("utf-8"), config.admin_token.get_secret_value().encode("utf-8")):
        raise SystemExit("Provide the administrator token via FIXTURE_ADMIN_TOKEN environment variable.")
    try:
        with Session.begin() as session:
            result = fixture(session, args.world_id, args.fixture_id)
    except Exception as exc:
        raise SystemExit("Fixture failed: " + type(exc).__name__) from None
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
