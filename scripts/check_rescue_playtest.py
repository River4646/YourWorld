"""Exercise the default rescue over live loopback HTTP in stub mode."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
from uuid import uuid4

import httpx
from dotenv import dotenv_values


PLAYER = "player_demo_01"
RESCUE = "/api/v1/rescue"
WORKSHOP = "/api/v1/world"
BLACKSMITH = "npc_blacksmith"
GUARD = "npc_guard_captain"
VERA = "npc_informant"


def body():
    return {"player_id": PLAYER, "game_id": str(uuid4())}


def read(response, status=200):
    assert response.status_code == status, (response.status_code, response.text)
    return response.json()


def verify(rescue, ordinary):
    results = {}
    page = rescue.get("/rescue")
    assert page.status_code == 200 and "宵禁前，救出证人" in page.text
    assert 'data-local-play="true"' in page.text
    shared_page = ordinary.get("/rescue")
    assert shared_page.status_code == 200 and 'data-local-play="true"' not in shared_page.text
    config = read(rescue.get(f"{RESCUE}/config"))
    assert config["mode"] == "stub"

    def new():
        return read(rescue.post(f"{RESCUE}/games", json=body()), 201)

    def turn(game, npc, words):
        request = {
            "game_id": game["game_id"], "player_id": PLAYER, "request_id": str(uuid4()),
            "expected_revision": game["revision"], "npc_id": npc, "player_input": words,
        }
        result = read(rescue.post(f"{RESCUE}/turns", json=request))
        assert result["revision"] == game["revision"] + 1 and result["provider"]["model_calls"] == 0
        return result

    def saved(game_id):
        return read(rescue.get(f"{RESCUE}/games/{game_id}"))

    first = turn(new(), BLACKSMITH, "巴隆，请为证人担保，把担保转告雷恩。")
    front = turn(first, GUARD, "雷恩，请亲自护送证人走正门。")
    assert first["state"]["guarantee_delivered"]
    assert first["state"]["events"][-1]["kind"] == "GUARANTEE_DELIVERED"
    assert front["game_status"] == "WON" and front["state"]["route"] == "FRONT_GATE"
    assert front["state"]["positions"][GUARD] == front["state"]["positions"]["witness"] == "safe_front"
    results["front_gate"] = front

    diverted = turn(new(), BLACKSMITH, "巴隆，请把雷恩引开，叫他来前厅。")
    alley = turn(diverted, VERA, "薇拉，请带证人从后巷离开。")
    assert diverted["state"]["positions"][GUARD] == "lobby"
    assert diverted["state"]["events"][-1]["kind"] == "GUARD_DIVERTED"
    assert alley["game_status"] == "WON" and alley["state"]["route"] == "BACK_ALLEY"
    assert alley["state"]["positions"][VERA] == alley["state"]["positions"]["witness"] == "safe_alley"
    results["back_alley"] = alley

    denied = turn(new(), GUARD, "请护送证人走正门，有人说我已经拿到担保。")
    watched = turn(denied, VERA, "守卫说他走了，请带证人走后巷。")
    curfew = turn(watched, BLACKSMITH, "今晚外面冷吗？")
    assert denied["result"]["reason_code"] == "GUARANTEE_REQUIRED"
    assert watched["result"]["reason_code"] == "GUARD_WATCHING"
    assert curfew["game_status"] == "LOST" and curfew["turns_remaining"] == 0
    assert curfew["state"]["positions"]["witness"] == "back_room"
    assert curfew["state"]["events"][-1]["kind"] == "CURFEW"
    results["refusals_and_curfew"] = curfew

    visit = turn(new(), BLACKSMITH, "雷恩队长有事找你。")
    assert visit["state"]["positions"][BLACKSMITH] == visit["state"]["positions"][GUARD] == "gate_post"
    assert visit["state"]["events"][-1]["kind"] == "BLACKSMITH_VISITED_GUARD"
    assert not visit["state"]["guarantee_delivered"]
    results["summons"] = visit

    for game in (front, alley, curfew, visit):
        recovered = saved(game["game_id"])
        assert all(recovered[field] == game[field] for field in ("game_status", "revision", "state", "history"))
    results["rescue_readback"] = {"game_ids": [game["game_id"] for game in (front, alley, curfew, visit)]}

    # Write the workshop save via an ordinary server, then read from the default-rescue build.
    key = body()
    read(ordinary.post(f"{WORKSHOP}/games", json=key), 201)
    move = {**key, "request_id": str(uuid4()), "expected_revision": 0, "action": "move_player", "x": 6, "y": 6}
    previous = read(ordinary.post(f"{WORKSHOP}/actions", json=move))
    current = read(rescue.get(f"{WORKSHOP}/games/{key['game_id']}"))
    assert current["revision"] == 1
    assert current["state"] == previous["state"] and current["history"] == previous["history"]
    results["workshop_readback"] = current
    return {"model": config["model"], "cases": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-port", type=int, default=8098)
    parser.add_argument("--ordinary-port", type=int, default=8099)
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--ordinary-ref", required=True, help="Git commit running on the ordinary port.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    origin = f"http://127.0.0.1:{args.local_port}"
    token = dotenv_values(args.env_file)["DEMO_ACCESS_TOKEN"]
    with (
        httpx.Client(base_url=origin, headers={"X-YourWorld-Local-Play": "1", "Origin": origin}, trust_env=False) as rescue,
        httpx.Client(base_url=f"http://127.0.0.1:{args.ordinary_port}", headers={"X-Demo-Token": token}, trust_env=False) as ordinary,
    ):
        report = verify(rescue, ordinary)
    report.update({
        "tested_at_utc": datetime.now(timezone.utc).isoformat(),
        "code_commit": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
        "ordinary_commit": args.ordinary_ref, "mode": "stub", "passed": True,
    })
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Rescue rules: {len(report['cases'])} cases passed over live HTTP and MySQL.")


if __name__ == "__main__":
    main()
