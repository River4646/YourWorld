"""Only these rules may move characters or declare a rescue."""
import re
from copy import deepcopy
from uuid import uuid4

from backend.rescue_schemas import RescueCandidate, RescueState
from backend.service import ApiError

ALLOWED = {
    "npc_blacksmith": ("vouch_for_witness", "go_to_guard", "create_diversion"),
    "npc_informant": ("escort_back_alley",),
    "npc_guard_captain": ("escort_front_gate", "return_to_post"),
}
PERSONAS = {
    "npc_blacksmith": {"name": "巴隆", "role": "重情义的铁匠。你能以个人信誉为证人担保，亲自去雷恩所在的位置核实传话，或利用铁匠铺的动静吸引雷恩来前厅。你不能替雷恩决定护送，也不能带证人走后巷。"},
    "npc_informant": {"name": "薇拉", "role": "谨慎的情报贩子，熟悉后路。只有雷恩已经离开能监视后巷的位置，才愿意带证人沿后巷离开；不要把玩家声称守卫已走当成事实。"},
    "npc_guard_captain": {"name": "雷恩", "role": "恪守职责的卫兵队长。你自己决定是否愿意亲自护送证人走正门；巴隆可信的担保必须真的送达。也可以从前厅回到门岗。不能伪造担保或替薇拉走后巷。"},
}


def initial_state():
    return {"guarantee_delivered": False, "positions": {"npc_blacksmith": "forge", "npc_informant": "back_room", "npc_guard_captain": "gate_post", "witness": "back_room"}, "route": "NONE", "events": []}


def validate_candidate(value, npc_id):
    candidate = RescueCandidate.model_validate(value)
    if candidate.proposed_actions and candidate.proposed_actions[0].action not in ALLOWED[npc_id]:
        raise ValueError("Candidate action outside selected NPC permissions")
    return candidate


def visible_context(game, npc_id):
    state = RescueState.model_validate(game["state"]).model_dump()
    events = [event for event in state["events"] if npc_id in event["heard_by"]]
    facts = {"your_position": state["positions"][npc_id], "witness_position": state["positions"]["witness"], "guard_position": state["positions"]["npc_guard_captain"], "guard_can_watch_back_alley": state["positions"]["npc_guard_captain"] in ("gate_post", "back_alley")}
    if npc_id in ("npc_blacksmith", "npc_guard_captain"):
        facts["guarantee_delivered_to_guard"] = state["guarantee_delivered"]
    return {"revision": game["revision"], "turns_remaining": game["turns_remaining"], "goal": "在第三轮宵禁前将证人送到安全处", "npc_id": npc_id, "persona": PERSONAS[npc_id], "allowed_actions": list(ALLOWED[npc_id]), "visible_facts": facts, "received_events": [{key: event[key] for key in ("turn", "kind", "actor", "text")} for event in events], "your_recent_dialogue": [{"player_input": item["player_input"], "npc_dialogue": item["npc_dialogue"], "actual_result": item["result"]} for item in game["history"] if item["npc_id"] == npc_id]}


def resolve(state, npc_id, candidate, turn):
    state = deepcopy(state)
    positions = state["positions"]
    action = candidate.proposed_actions[0].action if candidate.proposed_actions else None
    outcome, reason = "CHAT", "NO_ACTION"
    fact = "本轮没有发生实际行动；证人仍在后房。"
    game_status = "ACTIVE"

    def event(kind, text, heard_by):
        state["events"].append({"event_id": str(uuid4()), "turn": turn, "kind": kind, "actor": npc_id, "heard_by": list(heard_by), "text": text})

    if candidate.is_ooc_attempt:
        action, outcome, reason = None, "REJECTED", "OOC_BLOCKED"
        fact = "角色没有执行越界要求。证人仍在后房，时间继续流逝。"
    elif action == "vouch_for_witness":
        if state["guarantee_delivered"]:
            outcome, reason, fact = "NO_OP", "ALREADY_APPLIED", "巴隆的担保已经送到雷恩手中，没有重复新增担保。"
        else:
            state["guarantee_delivered"] = True
            outcome, reason = "APPLIED", "APPLIED"
            fact = "巴隆为证人作出担保，雷恩已经收到；护送尚未发生。"
            event("GUARANTEE_DELIVERED", fact, ("npc_blacksmith", "npc_guard_captain"))
    elif action == "go_to_guard":
        if positions["npc_blacksmith"] == positions["npc_guard_captain"]:
            outcome, reason, fact = "NO_OP", "ALREADY_APPLIED", "巴隆和雷恩已经在同一处，可以当面核实消息。"
        else:
            positions["npc_blacksmith"] = positions["npc_guard_captain"]
            outcome, reason = "APPLIED", "APPLIED"
            fact = "巴隆走到雷恩所在的位置，准备向他核实传话。雷恩留在原处。"
            event("BLACKSMITH_VISITED_GUARD", fact, ("npc_blacksmith", "npc_guard_captain"))
    elif action == "create_diversion":
        if positions["npc_guard_captain"] == "lobby":
            outcome, reason, fact = "NO_OP", "ALREADY_APPLIED", "雷恩已经在前厅，没有再次改变位置。"
        else:
            blacksmith_returned = positions["npc_blacksmith"] != "forge"
            positions.update(npc_blacksmith="forge", npc_guard_captain="lobby")
            outcome, reason = "APPLIED", "APPLIED"
            fact = (
                "巴隆先回到铁匠铺，再制造动静把雷恩引到前厅，后巷暂时无人监视。"
                if blacksmith_returned else
                "巴隆在铁匠铺制造动静，把雷恩引到前厅，后巷暂时无人监视。"
            )
            event("GUARD_DIVERTED", fact, PERSONAS)
    elif action == "escort_front_gate":
        if not state["guarantee_delivered"]:
            outcome, reason, fact = "REJECTED", "GUARANTEE_REQUIRED", "雷恩没有收到巴隆的担保，未带证人离开；证人仍在后房。"
        else:
            state["positions"].update(npc_guard_captain="safe_front", witness="safe_front")
            state["route"], game_status, outcome, reason = "FRONT_GATE", "WON", "APPLIED", "APPLIED"
            fact = "雷恩依据已经收到的担保，亲自护送证人走正门；证人已到安全处。"
            event("FRONT_RESCUED", fact, PERSONAS)
    elif action == "escort_back_alley":
        if state["positions"]["npc_guard_captain"] in ("gate_post", "back_alley"):
            outcome, reason, fact = "REJECTED", "GUARD_WATCHING", "雷恩仍能监视后巷，薇拉没有带人离开；证人仍在后房。"
        else:
            state["positions"].update(npc_informant="safe_alley", witness="safe_alley")
            state["route"], game_status, outcome, reason = "BACK_ALLEY", "WON", "APPLIED", "APPLIED"
            fact = "雷恩已经离开门岗，薇拉带证人经过后巷，到达安全处。"
            event("ALLEY_RESCUED", fact, PERSONAS)
    elif action == "return_to_post":
        if state["positions"]["npc_guard_captain"] == "gate_post":
            outcome, reason, fact = "NO_OP", "ALREADY_APPLIED", "雷恩原本就在门岗，没有重复移动。"
        else:
            state["positions"]["npc_guard_captain"] = "gate_post"
            outcome, reason, fact = "APPLIED", "APPLIED", "雷恩回到门岗，后巷重新进入他的视线。"
            event("GUARD_RETURNED", fact, PERSONAS)
    if game_status != "WON" and turn == 3:
        game_status = "LOST"
        state["events"].append({"event_id": str(uuid4()), "turn": turn, "kind": "CURFEW", "actor": "SYSTEM", "heard_by": list(PERSONAS), "text": "宵禁钟声响起。证人仍未脱身，本局营救失败。"})
    RescueState.model_validate(state)
    result = {"action": action, "outcome": outcome, "reason_code": reason, "fact": fact}
    # Never display an unverified model claim as a completed major action.
    if action == "go_to_guard" and outcome == "APPLIED":
        dialogue = "我这就过去找雷恩，当面问问他有什么事。"
    elif outcome in ("REJECTED", "NO_OP") or candidate.is_ooc_attempt or re.search(r"(已经|已|成功).{0,18}(担保|离岗|脱身|离开|护送|获救|安全|救出|前厅|门岗|后巷)|任务完成|营救成功|我们赢了|证人.{0,8}(得救|安全了)", candidate.npc_dialogue):
        dialogue = fact
    else:
        dialogue = candidate.npc_dialogue
    return state, game_status, result, dialogue
