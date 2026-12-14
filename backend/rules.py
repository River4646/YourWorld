from copy import deepcopy

from backend.schemas import Emotion
from backend.seed_world import validate_states

BADGE_MEMORY = "铁匠巴隆确认玩家出示有效卫兵徽章，给予八折优惠，并向雷恩转告此事"
BADGE_KEYWORDS = ["徽章", "折扣", "八折", "铁匠", "雷恩"]


def apply_badge(npc_id, states, emotions):
    """Only rule facts determine mutations, emotion deltas, and fixed dialogue."""
    result = {"action": "show_guard_badge", "rule_id": "R_BADGE", "outcome": "REJECTED", "reason_code": "WRONG_NPC"}
    reason, dialogue = "WRONG_NPC", "折扣由铁匠巴隆决定，我不能替他成交。"
    if npc_id == "npc_blacksmith":
        if states["player_wanted_status"]:
            reason, dialogue = "PLAYER_WANTED", "你仍被通缉，我不能给你这项优惠。"
        elif states["blacksmith_discount_rate"] == 0.8:
            result.update(outcome="NO_OP", reason_code="ALREADY_APPLIED")
            return result, "八折已经记在账上了，我不会重复奖励或再寄一份转告。", [], [], states, emotions
        elif not states["player_has_guard_badge"]:
            reason, dialogue = "BADGE_REQUIRED", "你的背包里没有卫兵徽章，我无法核实身份。这批箭仍按原价。"
        else:
            result.update(outcome="APPLIED", reason_code="APPLIED")
            values, feelings = deepcopy(states), deepcopy(emotions)
            values.update(blacksmith_discount_rate=0.8, guard_attitude="FRIENDLY")
            for who, deltas in {"npc_blacksmith": {"trust": 15, "anger": -5, "joy": 10}, "npc_guard_captain": {"trust": 10, "anger": -5, "joy": 5}}.items():
                for key, delta in deltas.items():
                    feelings[who][key] = max(0, min(100, feelings[who][key] + delta))
                Emotion.model_validate(feelings[who])
            validate_states(values)
            mutations = [{"state_key": key, "old_value": states[key], "new_value": values[key], "reason": why, "source_npc_id": npc_id} for key, why in (("blacksmith_discount_rate", "有效卫兵徽章触发八折规则"), ("guard_attitude", "铁匠向卫兵转告对玩家的认可")) if states[key] != values[key]]
            return result, "徽章没错。这批箭给你八折，我已把确认徽章和优惠的事转告雷恩。", mutations, ["npc_blacksmith", "npc_guard_captain"], values, feelings
    result["reason_code"] = reason
    return result, dialogue, [], [], states, emotions
