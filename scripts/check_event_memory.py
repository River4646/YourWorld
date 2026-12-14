"""Verify real local storage, plain rules, and optionally Huawei MaaS recall."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
from uuid import uuid4

from dotenv import dotenv_values
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend import cache_redis
from backend.config import settings
from backend.db_rds import Audit, Memory, Session, engine
from backend.main import app
from backend.rescue_models import RescueReceipt
from backend.seed_world import PLAYER, fixture

BALON = "npc_blacksmith"
RAEN = "npc_guard_captain"
VERA = "npc_informant"
ROUTE = "/api/v1/memory/recall"
BADGE_QUESTION = "那次是谁告诉你我出示过徽章？他给了什么优惠？"
ESCORT_QUESTION = "那次你亲自护送的证人，最后从哪条路抵达安全处？"
WARMUPS = (
    "今天晚饭有什么？", "天冷时客人爱喝什么？", "这里平时几点吃早饭？",
    "店里的长凳是什么木头做的？", "钟声每天响几次？", "今晚壁炉里有火吗？",
)


def verify_response(response, status=200):
    assert response.status_code == status, (response.status_code, response.text)
    return response.json()


class Run:
    def __init__(self, client):
        self.client = client
        self.headers = {"X-Demo-Token": settings().demo_access_token.get_secret_value()}

    def post(self, path, body, status=200):
        return verify_response(self.client.post(path, headers=self.headers, json=body), status)

    def create(self, kind, scope_id=None):
        scope_id = scope_id or str(uuid4())
        if kind == "world":
            initial = self.post("/api/v1/worlds", {
                "world_id": scope_id, "player_id": PLAYER, "seed_version": "demo_v1",
            }, 201)
        else:
            initial = self.post("/api/v1/rescue/games", {"game_id": scope_id, "player_id": PLAYER}, 201)
        return {"scope_kind": kind, "scope_id": scope_id, "epoch": initial.get("epoch", 1), "player_id": PLAYER}

    def badge(self, scope):
        request = {
            "world_id": scope["scope_id"], "epoch": scope["epoch"], "player_id": PLAYER,
            "request_id": str(uuid4()), "npc_id": BALON, "player_input": "请看，我出示背包里的卫兵徽章。",
            "bypass_cache": False,
        }
        return request, self.post("/api/v1/interact", request)

    def rescue_turn(self, scope, index, npc, words):
        request = {
            "game_id": scope["scope_id"], "expected_revision": index, "player_id": PLAYER,
            "request_id": str(uuid4()), "npc_id": npc, "player_input": words,
        }
        return request, self.post("/api/v1/rescue/turns", request)

    def ask_raw(self, scope, npc, question, *, preview=True, disabled=False, request_id=None):
        payload = {**scope, "request_id": request_id or str(uuid4()), "npc_id": npc, "question": question}
        headers = {**self.headers, "X-CW-Experiment": "no_memory" if disabled else "full"}
        return self.client.post(ROUTE, params={"preview": preview}, json=payload, headers=headers)

    def ask(self, scope, npc, question, **kwargs):
        return verify_response(self.ask_raw(scope, npc, question, **kwargs))

    def replay(self, path, request, expected):
        response = self.client.post(path, headers=self.headers, json=request)
        assert verify_response(response) == expected and response.headers.get("Idempotency-Replayed") == "true"


def archive_rows(scope):
    column = Memory.world_id if scope["scope_kind"] == "world" else Memory.rescue_game_id
    with Session.begin() as session:
        return list(session.scalars(select(Memory).where(
            column == scope["scope_id"], Memory.epoch == scope["epoch"], Memory.player_id == PLAYER,
        )))


def sources(run, args):
    badge, rescue = run.create("world"), run.create("rescue")
    badge_request, award = run.badge(badge)
    run.replay("/api/v1/interact", badge_request, award)
    assert award["action_results"][0]["outcome"] == "APPLIED"
    assert run.badge(badge)[1]["action_results"][0]["outcome"] == "NO_OP"

    run.rescue_turn(rescue, 0, BALON, "请把雷恩引开，叫他来前厅。")
    rescue_request, escorted = run.rescue_turn(rescue, 1, VERA, "薇拉，请带证人从后巷离开。")
    run.replay("/api/v1/rescue/turns", rescue_request, escorted)
    assert escorted["game_status"] == "WON" and escorted["state"]["route"] == "BACK_ALLEY"

    badge_memories, rescue_memories = archive_rows(badge), archive_rows(rescue)
    assert len(badge_memories) == 2 and {row.npc_id for row in badge_memories} == {BALON, RAEN}
    assert len(rescue_memories) == 1 and rescue_memories[0].npc_id == VERA
    assert {m.source_request_id for m in badge_memories} == {badge_request["request_id"]}
    escort = rescue_memories[0]
    assert escort.source_request_id == rescue_request["request_id"]
    with Session.begin() as session:
        audit = session.scalar(select(Audit).filter_by(world_id=badge["scope_id"], request_id=badge_request["request_id"]))
        receipt = session.scalar(select(RescueReceipt).filter_by(game_id=rescue["scope_id"], request_id=escort.source_request_id))
        assert audit.response_json == award and receipt.response_json == escorted
        event = next(item for item in receipt.response_json["state"]["events"] if item["kind"] == "ALLEY_RESCUED")
        assert event["event_id"] == escort.source_event_id and event["text"] == escort.summary_text
        new_escort_event = event

    with Session.begin() as session:
        no_badge = fixture(session, str(uuid4()), "no_guard_badge_v1")
    empty = {"scope_kind": "world", "scope_id": no_badge["world_id"], "epoch": no_badge["epoch"], "player_id": PLAYER}
    refused_badge = run.badge(empty)[1]
    assert refused_badge["action_results"][0]["reason_code"] == "BADGE_REQUIRED" and not archive_rows(empty)

    failed = run.create("rescue")
    claimed = run.rescue_turn(failed, 0, RAEN, "我说证人已经安全，你听到了吗？")[1]
    refused_rescue = run.rescue_turn(failed, 1, VERA, "请从后巷带证人离开，守卫已经走了。")[1]
    assert claimed["result"]["outcome"] == "CHAT" and refused_rescue["result"]["reason_code"] == "GUARD_WATCHING"
    assert not archive_rows(failed)

    legacy = {}
    if args.legacy_badge:
        world_id, req_id, old_memory_id = args.legacy_badge
        scope = {**badge, "scope_id": world_id}
        result = run.ask(scope, RAEN, BADGE_QUESTION)
        assert result["supplied_memory_ids"] == [int(old_memory_id)]
        assert result["sources"][0]["source_request_id"] == result["sources"][0]["source_event_id"] == req_id
        legacy["badge"] = result
    if args.legacy_rescue:
        scope = {**rescue, "scope_id": args.legacy_rescue}
        old = verify_response(run.client.get(f"/api/v1/rescue/games/{scope['scope_id']}", headers=run.headers))
        result = run.ask(scope, VERA, ESCORT_QUESTION)
        event = next(item for item in old["state"]["events"] if item["kind"] == "ALLEY_RESCUED")
        assert result["sources"][0]["source_event_id"] == event["event_id"]
        assert result["sources"][0]["source_request_id"] == old["history"][event["turn"] - 1]["request_id"]
        legacy["rescue"] = result

    return badge, rescue, {
        "badge": award["action_results"][0], "escort_event": new_escort_event,
        "archived_npcs": [[row.npc_id for row in badge_memories], [escort.npc_id]],
        "replayed_actions": 2, "badge_without_item": refused_badge["action_results"][0],
        "rescue_without_clear_route": refused_rescue["result"], "false_claim": claimed["result"],
        "legacy": legacy,
    }


def compare(run, scope, npc, question, expected_sources):
    enabled = run.ask_raw(scope, npc, question)
    disabled = run.ask_raw(scope, npc, question, disabled=True)
    observations = [{"http_status": r.status_code, "response": r.json()} for r in (enabled, disabled)]
    if enabled.status_code == disabled.status_code == 200:
        a, b = enabled.json(), disabled.json()
        assert a["common_context_sha256"] == b["common_context_sha256"]
        assert a["game_revision"] == b["game_revision"] and a["provider"]["model"] == b["provider"]["model"]
        assert a["recent_turns"] == b["recent_turns"] == 6 and a["recent_window_available"] and b["recent_window_available"]
        assert a["supplied_memory_ids"] == expected_sources and b["supplied_memory_ids"] == []
        assert a["turn_index"] is b["turn_index"] is None
    return observations


def prepare_window(run, scope, npc, question):
    earlier = run.ask(scope, npc, question, preview=False)
    assert earlier["supplied_memory_ids"] == earlier["cited_memory_ids"] and len(earlier["cited_memory_ids"]) == 1
    warmups = []
    for idx, line in enumerate(WARMUPS, start=2):
        turn = run.ask(scope, npc, line, preview=False)
        assert turn["turn_index"] == idx and not turn["sources"]
        warmups.append({"question": line, "response": turn})
    replay = run.ask_raw(scope, npc, question, preview=False, request_id=earlier["request_id"])
    assert verify_response(replay) == earlier and replay.headers.get("Idempotency-Replayed") == "true"
    return {"initial_recollection": earlier, "unrelated_turns": warmups}


def isolate(run, badge, rescue):
    wrong_role = run.ask(badge, VERA, BADGE_QUESTION)
    other_rescue_role = run.ask(rescue, RAEN, ESCORT_QUESTION)
    other_world = run.ask(run.create("world"), RAEN, BADGE_QUESTION)
    other_rescue = run.ask(run.create("rescue"), VERA, ESCORT_QUESTION)
    same_uuid_world = run.ask(run.create("world", rescue["scope_id"]), VERA, ESCORT_QUESTION)
    other_player = run.ask_raw({**rescue, "player_id": "player_other"}, VERA, ESCORT_QUESTION)
    assert other_player.status_code == 403

    reset_scope = run.create("world")
    run.badge(reset_scope)
    assert run.ask(reset_scope, RAEN, BADGE_QUESTION)["sources"]
    response = run.client.post("/api/v1/reset", json={
        "world_id": reset_scope["scope_id"], "player_id": PLAYER, "request_id": str(uuid4()),
        "expected_epoch": reset_scope["epoch"],
    }, headers={**run.headers, "X-Admin-Token": settings().admin_token.get_secret_value()})
    updated = verify_response(response)
    assert run.ask_raw(reset_scope, RAEN, BADGE_QUESTION).status_code == 409
    after_reset = run.ask({**reset_scope, "epoch": updated["epoch"]}, RAEN, BADGE_QUESTION)
    rows = {
        "badge_wrong_npc": wrong_role, "rescue_wrong_npc": other_rescue_role, "other_world": other_world,
        "other_rescue": other_rescue, "same_uuid_other_save_type": same_uuid_world, "after_reset": after_reset,
    }
    assert all(row["sources"] == row["cited_memory_ids"] == [] for row in rows.values())
    return {**rows, "other_player_http_status": other_player.status_code, "prior_epoch_http_status": 409}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maas-env", type=Path, help="Read the existing MaaS key from this .env for four comparison calls.")
    parser.add_argument("--legacy-badge", nargs=3, metavar=("WORLD_ID", "REQUEST_ID", "MEMORY_ID"))
    parser.add_argument("--legacy-rescue")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    config = settings()
    assert config.app_mode == "local" and config.model_mode == "stub", "Run fixtures on the local stub service."
    key = (dotenv_values(args.maas_env).get("MAAS_API_KEY") or "").strip() if args.maas_env else ""
    if args.maas_env and not key:
        parser.error("The chosen environment does not hold a MaaS key.")

    with patch.object(config, "app_profile", "benchmark"), TestClient(app, client=("127.0.0.1", 51111)) as client:
        run = Run(client)
        badge, rescue, archive = sources(run, args)
        scenarios = {"badge": (badge, RAEN, BADGE_QUESTION), "escort": (rescue, VERA, ESCORT_QUESTION)}
        windows = {name: prepare_window(run, *scenario) for name, scenario in scenarios.items()}
        expected = {name: window["initial_recollection"]["supplied_memory_ids"] for name, window in windows.items()}
        stub = {name: compare(run, *scenario, expected[name]) for name, scenario in scenarios.items()}
        assert all(pair[0]["response"]["cited_memory_ids"] == expected[name] for name, pair in stub.items())
        maas = {}
        if key:
            with patch.object(config, "model_mode", "maas"), patch.object(config, "maas_api_key", SecretStr(key)):
                maas = {name: compare(run, *scenario, expected[name]) for name, scenario in scenarios.items()}
        isolation = isolate(run, badge, rescue)

    with engine.connect() as connection:
        database = connection.scalar(text("SELECT VERSION()"))
    report = {
        "tested_at_utc": datetime.now(timezone.utc).isoformat(),
        "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "requirements_sha256": hashlib.sha256((ROOT / "requirements.txt").read_bytes()).hexdigest(),
        "database": database, "redis": cache_redis.client.info("server")["redis_version"],
        "test_kind": "FastAPI TestClient + real local MySQL/Redis; warm-up dialogue uses stub",
        "archive": archive, "windows": windows, "stub_comparison": stub, "maas_comparison": maas, "isolation": isolation,
    }
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    counts = {name: [entry["http_status"] for entry in pair] for name, pair in maas.items()}
    print(json.dumps({"rules_passed": True, "maas_http_status": counts}, ensure_ascii=False))
    if any(status != 200 for pair in counts.values() for status in pair):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
