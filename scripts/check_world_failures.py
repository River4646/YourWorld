"""Verify world failure and authority rules against synthetic MaaS responses."""
import argparse
import json
from pathlib import Path
import sys
from unittest.mock import patch
from uuid import uuid4

from dotenv import load_dotenv
from fastapi.testclient import TestClient
import httpx
from pydantic import SecretStr

ROOT = Path(__file__).resolve().parents[1]


def check(env_file):
    load_dotenv(env_file)
    sys.path.insert(0, str(ROOT))
    from backend import world_engine
    from backend.config import settings
    from backend.main import app

    config = settings()
    headers = {"X-Demo-Token": config.demo_access_token.get_secret_value()}
    player = {"game_id": str(uuid4()), "player_id": "player_world_checks"}
    game_path = f"/api/v1/world/games/{player['game_id']}"
    action_path = "/api/v1/world/actions"
    craft = {**player, "request_id": str(uuid4()), "expected_revision": 0, "action": "craft", "player_input": "做一面屏风。"}
    talk = {**player, "request_id": str(uuid4()), "expected_revision": 0, "action": "talk", "npc_id": "npc_informant", "player_input": "护送证人从后巷走。"}
    checks = []

    def simulated(candidate, provider_id="mock-only"):
        return httpx.Response(200, json={
            "id": provider_id,
            "model": config.maas_model,
            "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": json.dumps(candidate)}}],
            "usage": {"prompt_tokens": 7, "completion_tokens": 5},
        })

    def network_error(request):
        raise httpx.ConnectError("mock connection failure", request=request)

    def timed_out(request):
        raise httpx.ReadTimeout("mock timeout", request=request)

    def upstream(status):
        return lambda _: httpx.Response(status)

    with (
        patch.object(config, "model_mode", "maas"),
        patch.object(config, "maas_api_key", SecretStr("mock-world-no-real-credential")),
        patch.object(world_engine, "rules_candidate", side_effect=AssertionError("MaaS must not fall back to rules")),
        TestClient(app, headers=headers) as client,
    ):
        created = client.post("/api/v1/world/games", json=player)
        assert created.status_code == 201
        initial = created.json()

        def assert_failure(name, handler, expected, number_of_calls, body=craft):
            count = 0

            def counted(request):
                nonlocal count
                count += 1
                return handler(request)

            with patch.object(world_engine, "transport", httpx.MockTransport(counted)):
                response = client.post(action_path, json=body)
            actual = (response.status_code, response.json()["error"]["code"], response.json()["error"]["retryable"])
            assert actual == expected, (name, actual, expected)
            assert response.json()["request_id"] == body["request_id"]
            assert count == number_of_calls, (name, count)
            assert client.get(game_path, params={"player_id": player["player_id"]}).json() == initial, name
            checks.append(name)

        assert_failure("network failure leaves no committed action", network_error, (503, "WORLD_MODEL_UNAVAILABLE", True), 2)
        assert_failure("MaaS 429 leaves no committed action", upstream(429), (503, "WORLD_MODEL_UNAVAILABLE", True), 2)
        assert_failure("MaaS 401 is neither retried nor committed", upstream(401), (503, "WORLD_MODEL_UNAVAILABLE", False), 1)
        assert_failure("timeout leaves no committed action", timed_out, (504, "MODEL_TIMEOUT", True), 2)
        assert_failure("invalid output leaves no committed action", lambda _: simulated({"item": "fabricated"}), (502, "MODEL_OUTPUT_INVALID", False), 2)

        escort = {"schema_version": "world_v1", "dialogue": "我打算过去。", "action": "escort_back_alley", "is_ooc_attempt": False}
        assert_failure("wrong actor proposal cannot escort", lambda _: simulated(escort), (502, "MODEL_OUTPUT_INVALID", False), 2, {**talk, "npc_id": "npc_blacksmith"})

        with patch.object(world_engine, "transport", httpx.MockTransport(lambda _: simulated(escort))):
            response = client.post(action_path, json=talk)
        assert response.status_code == 200
        result = response.json()
        assert result["result"]["reason_code"] == "GUARD_CAN_SEE"
        assert result["game_status"] == "ACTIVE" and result["state"]["positions"] == initial["state"]["positions"]
        checks.append("server denies a well-formed escort while the guard can see")

        rope_wall = {
            "schema_version": "world_v1", "dialogue": "试一堵绳墙。",
            "item": {"name": "绳墙", "description": "一根绳子。", "materials": [{"material_id": "rope", "quantity": 1}], "shape": "rect", "width": 1, "height": 1, "movable": True, "blocks_sight": True},
        }
        with patch.object(world_engine, "transport", httpx.MockTransport(lambda _: simulated(rope_wall))):
            response = client.post(action_path, json={**craft, "expected_revision": 1})
        assert response.status_code == 200
        result = response.json()
        assert result["result"]["reason_code"] == "IMPLAUSIBLE_OBJECT"
        assert result["state"]["materials"] == initial["state"]["materials"] and not result["state"]["objects"]
        checks.append("server rejects opaque rope-only design without spending stock")

    print(f"Mock MaaS failure checks: {len(checks)} passed; zero real provider calls.")
    for name in checks:
        print(f"  {name}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=ROOT / ".env")
    args = parser.parse_args()
    check(args.env_file)


if __name__ == "__main__":
    main()
