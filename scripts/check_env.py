"""Check local runtime, dependency imports, and optionally MySQL/Redis access."""

from __future__ import annotations

import argparse
import importlib
import importlib.metadata
import json
from pathlib import Path
import sys


PACKAGES = {
    "fastapi": "fastapi",
    "uvicorn": "uvicorn",
    "SQLAlchemy": "sqlalchemy",
    "PyMySQL": "pymysql",
    "redis": "redis",
    "httpx": "httpx",
    "pydantic": "pydantic",
    "pydantic-settings": "pydantic_settings",
    "alembic": "alembic",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--services", action="store_true", help="Require working MySQL and Redis")
    args = parser.parse_args()
    result: dict = {
        "python": {"version": sys.version.split()[0], "ok": sys.version_info[:2] == (3, 12)},
        "dependencies": {},
    }
    ok = result["python"]["ok"]
    for package, module in PACKAGES.items():
        try:
            importlib.import_module(module)
            result["dependencies"][package] = {"ok": True, "version": importlib.metadata.version(package)}
        except Exception as error:
            result["dependencies"][package] = {"ok": False, "error_type": type(error).__name__}
            ok = False

    if args.services and ok:
        from dotenv import dotenv_values
        from redis import Redis
        from sqlalchemy import create_engine, text

        config = dotenv_values(Path(__file__).resolve().parents[1] / ".env")
        result["services"] = {}
        engine = None
        try:
            engine = create_engine(config["DATABASE_URL"], connect_args={"connect_timeout": 5})
            with engine.connect() as connection:
                assert connection.execute(text("SELECT 1")).scalar_one() == 1
                version = str(connection.execute(text("SELECT VERSION()")).scalar_one())
            mysql_ok = version.startswith("8.0.")
            result["services"]["mysql"] = {"ok": mysql_ok, "version": version}
            ok = ok and mysql_ok
        except Exception as error:
            result["services"]["mysql"] = {"ok": False, "error_type": type(error).__name__}
            ok = False
        finally:
            if engine is not None:
                engine.dispose()

        client = None
        try:
            client = Redis.from_url(config["REDIS_URL"], socket_connect_timeout=5, socket_timeout=5)
            assert client.ping() is True
            version = client.info("server")["redis_version"]
            result["services"]["redis"] = {"ok": True, "version": version}
        except Exception as error:
            result["services"]["redis"] = {"ok": False, "error_type": type(error).__name__}
            ok = False
        finally:
            if client is not None:
                client.close()

    result["ok"] = ok
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
