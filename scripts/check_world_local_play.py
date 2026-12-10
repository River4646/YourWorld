"""Exercise two local launchers over HTTP without printing access credentials."""
import argparse
from pathlib import Path
from uuid import uuid4

from dotenv import dotenv_values
import httpx

PREFIX = "/api/v1/world"
MARKER = 'data-local-play="true"'
HEADER = "X-YourWorld-Local-Play"


def verify(local, shared, secrets):
    origin = str(local.base_url).rstrip("/")
    local_headers = {HEADER: "1"}
    post_headers = {**local_headers, "Origin": origin}
    token_headers = {"X-Demo-Token": secrets["DEMO_ACCESS_TOKEN"]}
    checks = []

    def check(label, condition):
        assert condition, label
        checks.append(label)

    page = local.get("/world")
    check("exact local URL serves opt-in page marker", page.status_code == 200 and MARKER in page.text)
    check("the opt-in page cannot be cached", page.headers.get("cache-control") == "no-store")
    for path, content in (("/world", page), ("/world.js", local.get("/world.js"))):
        check(
            f"{path} serves no configured credential",
            content.status_code == 200 and not any(
                value and value in content.text
                for key, value in secrets.items()
                if key in ("DEMO_ACCESS_TOKEN", "ADMIN_TOKEN", "MAAS_API_KEY")
            ),
        )

    config = local.get(f"{PREFIX}/config", headers=local_headers)
    check("exact local request can read world configuration", config.status_code == 200 and config.json()["mode"] == "rules")
    check("opt-in still requires explicit local request header", local.get(f"{PREFIX}/config").status_code == 401)
    check("explicit demo token remains available", local.get(f"{PREFIX}/config", headers=token_headers).status_code == 200)
    game_key = {"game_id": str(uuid4()), "player_id": "player_demo_01"}
    path = f"{PREFIX}/games"
    cases = {
        "no Origin": local_headers,
        "different origin": {**post_headers, "Origin": "https://example.invalid"},
        "same address from a different port": {**post_headers, "Origin": f"{origin}0"},
        "null origin": {**post_headers, "Origin": "null"},
        "wrong Host": {**post_headers, "Host": f"localhost:{local.base_url.port}"},
        "wrong Host port": {**post_headers, "Host": f"127.0.0.1:{shared.base_url.port}"},
        "forwarded from a proxy": {**post_headers, "Forwarded": "for=127.0.0.1"},
        "forwarded loopback claim": {**post_headers, "X-Forwarded-For": "127.0.0.1"},
        "invalid marker": {**post_headers, HEADER: "0"},
    }
    for name, headers in cases.items():
        check(f"create rejected with {name}", local.post(path, headers=headers, json=game_key).status_code == 401)
    duplicates = [*post_headers.items(), ("Origin", "https://example.invalid")]
    check("duplicate Origin rejected", local.post(path, headers=duplicates, json=game_key).status_code == 401)
    duplicates = [*post_headers.items(), (HEADER, "1")]
    check("duplicate local marker rejected", local.post(path, headers=duplicates, json=game_key).status_code == 401)
    cross_origin = {"Origin": "https://example.invalid", "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": HEADER}
    preflight = local.options(path, headers=cross_origin)
    check("third-party preflight has no CORS permission", preflight.status_code == 405 and "access-control-allow-origin" not in preflight.headers)
    for headers in (
        {"Host": f"localhost:{local.base_url.port}"},
        {"X-Forwarded-For": "127.0.0.1"},
        {"Origin": "https://example.invalid"},
    ):
        page = local.get("/world", headers=headers)
        check("page with alternate Host, proxy, or foreign Origin stays ordinary", page.status_code == 200 and MARKER not in page.text)

    created = local.post(path, headers=post_headers, json=game_key)
    check("same-origin POST creates a fresh game", created.status_code == 201 and created.json()["revision"] == 0)
    action = {**game_key, "request_id": str(uuid4()), "expected_revision": 0, "action": "move_player", "x": 6, "y": 6}
    changed = local.post(f"{PREFIX}/actions", headers=post_headers, json=action)
    check("same-origin POST commits an action", changed.status_code == 200 and changed.json()["state"]["player"] == {"x": 6, "y": 6})
    recovered = local.get(f"{path}/{game_key['game_id']}", headers=local_headers)
    check("local play can read the committed save", recovered.status_code == 200 and recovered.json()["revision"] == 1)
    replay = local.post(f"{PREFIX}/actions", headers=post_headers, json=action)
    check("local play retains idempotent replay", replay.status_code == 200 and replay.headers.get("idempotency-replayed") == "true" and replay.json() == changed.json())

    check("ordinary run serves no local marker", MARKER not in shared.get("/world").text)
    check("ordinary run rejects the local header", shared.get(f"{PREFIX}/config", headers=local_headers).status_code == 401)
    check("ordinary run still takes the demo token", shared.get(f"{PREFIX}/config", headers=token_headers).status_code == 200)
    check("explicit local play supports the default rescue page", MARKER in local.get("/rescue").text)
    check("rescue accepts exact local access", local.get("/api/v1/rescue/config", headers=local_headers).status_code == 200)
    check("ordinary rescue serves no local marker", MARKER not in shared.get("/rescue").text)
    check("ordinary rescue rejects the local header", shared.get("/api/v1/rescue/config", headers=local_headers).status_code == 401)
    check("ordinary rescue accepts the demo token", shared.get("/api/v1/rescue/config", headers=token_headers).status_code == 200)
    check("tavern still requires demo token", local.post("/api/v1/worlds", headers=post_headers, json={"world_id": str(uuid4()), "player_id": "player_demo_01", "seed_version": "demo_v1"}).status_code == 401)
    reset = {"world_id": str(uuid4()), "player_id": "player_demo_01", "request_id": str(uuid4()), "expected_epoch": 1}
    check("admin still requires its own token even with a valid demo token", local.post("/api/v1/reset", headers={**post_headers, **token_headers}, json=reset).status_code == 403)
    print(f"World local play: {len(checks)} checks passed on two live loopback servers.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-port", type=int, default=8098)
    parser.add_argument("--shared-port", type=int, default=8099)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    args = parser.parse_args()
    secrets = dotenv_values(args.env_file)
    if not secrets.get("DEMO_ACCESS_TOKEN"):
        parser.error("A demo token is required to check ordinary access.")
    with (
        httpx.Client(base_url=f"http://127.0.0.1:{args.local_port}", trust_env=False) as local,
        httpx.Client(base_url=f"http://127.0.0.1:{args.shared_port}", trust_env=False) as shared,
    ):
        verify(local, shared, secrets)


if __name__ == "__main__":
    main()
