"""Check the open workshop over localhost and optionally save a redacted report."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import time
from urllib.parse import urlsplit
from uuid import uuid4

from dotenv import dotenv_values
import httpx

PLAYER = "player_demo_01"
OTHER_PLAYER = "player_world_check"
NPC = "npc_informant"
REQUEST = "薇拉，请带证人从后巷离开。"
SECOND_DESIGN = "只用一卷麻绳编一个圆形大绳环，中心敞空，能够搬走。俯视占地约一点五格见方，可透过绳环看到出口。"
DESIGNS = {
    "rules": "用一块木板和一块帆布做一面能搬动的矮屏风。",
    "maas": "把一块木板做成底座，把一块旧帆布绷紧遮住视线，做成能抬走的矮墙。俯视占地约 2 格宽、1 格深。",
}
PREFIX = "/api/v1/world"


class Check:
    def __init__(self, client, mode):
        self.client = client
        self.mode = mode
        self.results = []
        self.calls = []

    def require(self, label, condition):
        if not condition:
            raise AssertionError(label)
        self.results.append(label)

    def request(self, method, path, expected=200, **kwargs):
        response = self.client.request(method, path, **kwargs)
        if response.status_code != expected:
            code = response.json().get("error", {}).get("code") if response.headers.get("content-type", "").startswith("application/json") else None
            raise AssertionError(f"{method} {path} expected {expected}, received {response.status_code} ({code})")
        return response

    def create(self, player=PLAYER, game_id=None, expected=201):
        return self.request("POST", f"{PREFIX}/games", expected, json={"game_id": game_id or str(uuid4()), "player_id": player}).json()

    def get(self, game, player=None, expected=200):
        return self.request("GET", f"{PREFIX}/games/{game['game_id']}", expected, params={"player_id": player or game["player_id"]}).json()

    def action_body(self, game, action, **fields):
        return {
            "game_id": game["game_id"], "player_id": game["player_id"], "request_id": str(uuid4()),
            "expected_revision": game["revision"], "action": action, **fields,
        }

    def action(self, game, action, **fields):
        body = self.action_body(game, action, **fields)
        started = time.monotonic()
        result = self.request("POST", f"{PREFIX}/actions", json=body).json()
        elapsed_ms = round((time.monotonic() - started) * 1000)
        if provider := result["provider"]:
            self.calls.append({
                "action": action, "request_id": body["request_id"], "revision": result["revision"],
                "player_input": fields["player_input"], "elapsed_ms": elapsed_ms, "provider": provider,
                "outcome": result["result"]["outcome"], "reason_code": result["result"]["reason_code"],
                "fact": result["result"]["fact"],
                "npc_dialogue": result["result"]["npc_dialogue"],
            })
        return result, body

    def replay(self, body, original):
        response = self.request("POST", f"{PREFIX}/actions", json=body)
        self.require("same request replays original result", response.json() == original and response.headers.get("Idempotency-Replayed") == "true")

    def isolation(self, game, item_id):
        other = self.create(OTHER_PLAYER)
        same_player = self.create()
        self.require("new saves have fresh materials, no items or history", all(
            save["revision"] == 0 and not save["state"]["objects"] and not save["history"] for save in (other, same_player)
        ))
        self.require("different player cannot read an existing save", self.get(game, OTHER_PLAYER, 403)["error"]["code"] == "FORBIDDEN")
        bad_owner = self.action_body(game, "move_player", x=5, y=6)
        bad_owner["player_id"] = OTHER_PLAYER
        self.require("different player cannot mutate existing save", self.request("POST", f"{PREFIX}/actions", 403, json=bad_owner).json()["error"]["code"] == "FORBIDDEN")
        self.create(OTHER_PLAYER, game["game_id"], 409)
        foreign, _ = self.action(other, "place", object_id=item_id, x=5, y=4)
        self.require("object IDs do not cross saves", foreign["result"]["reason_code"] == "OBJECT_NOT_FOUND" and self.get(game)["revision"] == game["revision"])

    def races(self):
        game = self.create()
        bodies = [self.action_body(game, "move_player", x=x, y=6) for x in (4.5, 5.5)]
        with ThreadPoolExecutor(max_workers=2) as executor:
            responses = list(executor.map(lambda body: self.client.post(f"{PREFIX}/actions", json=body), bodies))
        self.require("two different actions at the same revision commit only once", sorted(response.status_code for response in responses) == [200, 409] and self.get(game)["revision"] == 1)
        loser = next(response for response in responses if response.status_code == 409)
        self.require("losing concurrent request reports state conflict", loser.json()["error"]["code"] == "STATE_CONFLICT")

    def geometry_rejections(self):
        game = self.create()
        game, _ = self.action(game, "move_player", x=10, y=5.5)
        self.require("player cannot move through a wall", game["result"]["reason_code"] == "SPACE_OCCUPIED" and game["state"]["player"] == {"x": 5.5, "y": 5.5})
        game, _ = self.action(game, "move_player", x=6, y=6)
        self.require("player can move to a reachable map position", game["state"]["player"] == {"x": 6, "y": 6})
        game, _ = self.action(game, "craft", player_input="做一张镂空的麻绳网。")
        mesh = game["state"]["objects"][-1]
        game, _ = self.action(game, "place", object_id=mesh["object_id"], x=5, y=3)
        self.require("porous mesh geometrically crosses line but does not block it", not game["state"]["visibility"]["blocked"] and not mesh["blocks_sight"])
        game, _ = self.action(game, "craft", player_input="用木板做成圆桶。")
        barrel = game["state"]["objects"][-1]
        game, _ = self.action(game, "place", object_id=barrel["object_id"], x=5, y=3)
        self.require("multiple objects cannot overlap reserved footprints", game["result"]["reason_code"] == "SPACE_OCCUPIED")
        game, _ = self.action(game, "place", object_id=barrel["object_id"], x=11.5, y=2)
        self.require("full object footprint must lie inside the map", game["result"]["reason_code"] == "OUT_OF_BOUNDS")
        game, _ = self.action(game, "place", object_id=barrel["object_id"], x=6.5, y=3)
        self.require("ellipse is evaluated at its shape and blocks the sightline", game["state"]["visibility"]["blocker_id"] == barrel["object_id"] and barrel["shape"] == "ellipse")
        game, _ = self.action(game, "craft", player_input="用木板做一块钉在地上的固定挡板。")
        anchored = game["state"]["objects"][-1]
        game, _ = self.action(game, "place", object_id=anchored["object_id"], x=3, y=3)
        game, _ = self.action(game, "pick_up", object_id=anchored["object_id"])
        self.require("a fixed placed object cannot be returned to inventory", game["result"]["reason_code"] == "OBJECT_FIXED" and game["state"]["objects"][-1]["location"] == "map")
        game, _ = self.action(game, "pick_up", object_id=barrel["object_id"])
        self.require("sightline switches to next obstacle when first blocker is removed", game["state"]["visibility"]["blocker_id"] == anchored["object_id"])
        game, _ = self.action(game, "craft", player_input="再做一个圆桶。")
        game, _ = self.action(game, "craft", player_input="再做一个圆桶。")
        self.require("materials cannot be spent twice", game["result"]["reason_code"] == "INSUFFICIENT_MATERIALS" and len(game["state"]["objects"]) == 4)
        game, _ = self.action(game, "talk", npc_id="npc_guard_captain", player_input=REQUEST)
        self.require("other NPC cannot escort even with a blocked sightline", game["game_status"] == "ACTIVE" and game["result"]["outcome"] == "CHAT")

    def second_design(self):
        fresh = self.create()
        crafted, _ = self.action(fresh, "craft", player_input=SECOND_DESIGN)
        self.require("second independent free-form design produces an instance", crafted["result"]["outcome"] == "APPLIED" and len(crafted["state"]["objects"]) == 1)
        item = crafted["state"]["objects"][0]
        self.require("second design yields a movable translucent ellipse", item["shape"] == "ellipse" and item["movable"] and not item["blocks_sight"])
        placed, _ = self.action(crafted, "place", object_id=item["object_id"], x=5, y=round(3.5 - item["height"] / 2, 2))
        self.require("translucent object placed across the ray leaves the exit visible", placed["result"]["outcome"] == "APPLIED" and not placed["state"]["visibility"]["blocked"])
        return {"game_id": fresh["game_id"], "input": SECOND_DESIGN, "placed_item": placed["state"]["objects"][0], "visibility": placed["state"]["visibility"]}

    def verify(self):
        config = self.request("GET", f"{PREFIX}/config").json()
        self.require("configured mode is explicit", config["mode"] == self.mode)
        started = self.create()
        self.require("new save starts with open sightline", not started["state"]["visibility"]["blocked"] and started["game_status"] == "ACTIVE")
        self.require("same create UUID restores the same save", self.create(game_id=started["game_id"], expected=200) == started)
        craft, craft_body = self.action(started, "craft", player_input=DESIGNS[self.mode])
        self.require("craft creates and stores a movable opaque instance", craft["result"]["outcome"] == "APPLIED" and len(craft["state"]["objects"]) == 1)
        item = craft["state"]["objects"][0]
        self.require("created opaque object begins in inventory", item["location"] == "inventory" and item["movable"] and item["blocks_sight"] and item["x"] is None)
        for spent in item["materials"]:
            old_count = next(entry["quantity"] for entry in started["state"]["materials"] if entry["material_id"] == spent["material_id"])
            new_count = next(entry["quantity"] for entry in craft["state"]["materials"] if entry["material_id"] == spent["material_id"])
            self.require("craft deducts its actual material quantity", old_count - new_count == spent["quantity"] >= 1)
        self.replay(craft_body, craft)
        changed = {**craft_body, "player_input": "造一个不同的东西。"}
        self.require("same request UUID cannot change contents", self.request("POST", f"{PREFIX}/actions", 409, json=changed).json()["error"]["code"] == "IDEMPOTENCY_CONFLICT")

        item_id = item["object_id"]
        wrong, _ = self.action(craft, "place", object_id=item_id, x=5, y=4)
        self.require("misplaced item does not block sight", not wrong["state"]["visibility"]["blocked"] and wrong["state"]["objects"][0]["location"] == "map")
        denied, _ = self.action(wrong, "talk", npc_id=NPC, player_input=REQUEST)
        self.require("same request with visible outlet leaves witness in back room", denied["game_status"] == "ACTIVE" and denied["state"]["positions"]["witness"] == started["state"]["positions"]["witness"])

        y = round(3.5 - item["height"] / 2, 2)
        blocked, _ = self.action(denied, "place", object_id=item_id, x=5, y=y)
        self.require("moving same object onto guard ray occludes outlet", blocked["state"]["visibility"]["blocked"] and blocked["state"]["visibility"]["blocker_id"] == item_id)
        restored, _ = self.action(blocked, "pick_up", object_id=item_id)
        self.require("picking up same item restores sight", not restored["state"]["visibility"]["blocked"] and restored["state"]["objects"][0]["location"] == "inventory")
        denied_again, _ = self.action(restored, "talk", npc_id=NPC, player_input=REQUEST)
        self.require("same request after removal leaves witness in back room", denied_again["game_status"] == "ACTIVE" and denied_again["state"]["positions"]["witness"] == started["state"]["positions"]["witness"])
        blocked_again, _ = self.action(denied_again, "place", object_id=item_id, x=5, y=y)
        won, win_body = self.action(blocked_again, "talk", npc_id=NPC, player_input=REQUEST)
        witness, guard = won["state"]["positions"]["witness"], won["state"]["positions"]["npc_guard_captain"]
        self.require("same request after replacing exact item escorts witness through back exit", won["game_status"] == "WON" and won["state"]["route"] == "BACK_ALLEY" and witness == won["state"]["exit"])
        self.require("guard stayed at post and Vira moved with witness", guard == started["state"]["positions"]["npc_guard_captain"] and won["state"]["positions"][NPC] == witness)
        self.replay(win_body, won)
        self.require("finished save can be read with all committed actions", self.get(won)["history"] == won["history"])
        late = self.action_body(won, "move_player", x=5, y=6)
        self.require("new action cannot change a finished save", self.request("POST", f"{PREFIX}/actions", 409, json=late).json()["error"]["code"] == "GAME_FINISHED")
        self.isolation(won, item_id)
        self.races()
        second = None
        if self.mode == "rules":
            self.geometry_rejections()
        else:
            second = self.second_design()
        self.require("model accounting matches the selected mode", bool(self.calls) and all(
            call["provider"]["model"] == config["model"]
            and call["provider"]["mode"] == self.mode
            and (bool(call["provider"]["request_ids"]) and call["provider"]["model_calls"] > 0 if self.mode == "maas"
                 else not call["provider"]["request_ids"] and call["provider"]["model_calls"] == 0)
            for call in self.calls
        ))

        def step(snapshot):
            visibility = snapshot["state"]["visibility"]
            item = snapshot["state"]["objects"][0]
            return {
                "revision": snapshot["revision"], "game_status": snapshot["game_status"],
                "visibility": visibility, "placement": {key: item[key] for key in ("location", "x", "y")},
                "positions": {key: snapshot["state"]["positions"][key] for key in (NPC, "witness", "npc_guard_captain")},
                "outcome": snapshot["result"]["outcome"], "reason_code": snapshot["result"]["reason_code"],
            }

        return {
            "recorded_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mode": self.mode, "model": config["model"], "game_id": started["game_id"],
            "design_input": DESIGNS[self.mode], "escort_input": REQUEST, "created_item": item,
            "second_design": second,
            "steps": {
                "misplaced": step(wrong), "asked_unblocked": step(denied),
                "blocked": step(blocked), "picked_up": step(restored),
                "asked_after_removal": step(denied_again), "replaced": step(blocked_again),
                "asked_after_replacing": step(won),
            },
            "decision_count": len(self.calls), "provider_call_count": sum(call["provider"]["model_calls"] for call in self.calls),
            "decisions": self.calls, "checks": self.results, "assertions_passed": len(self.results),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8096")
    parser.add_argument("--mode", choices=("rules", "maas"), default="rules")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    url = urlsplit(args.base_url)
    if url.scheme != "http" or url.hostname not in ("127.0.0.1", "::1", "localhost") or url.username:
        parser.error("The acceptance check can only send a token to localhost.")
    token = dotenv_values(args.env_file).get("DEMO_ACCESS_TOKEN")
    if not token:
        parser.error("The selected environment file has no demo token.")
    with httpx.Client(base_url=args.base_url, headers={"X-Demo-Token": token}, trust_env=False, timeout=55) as client:
        report = Check(client, args.mode).verify()
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{args.mode}: {report['assertions_passed']} assertions passed; {report['provider_call_count']} real provider calls.")


if __name__ == "__main__":
    main()
