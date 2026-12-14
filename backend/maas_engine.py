"""Deterministic local substitute. No real MaaS requests in this milestone."""
import asyncio

from backend.schemas import ModelOutput


async def generate(npc_id, player_input, guard_attitude, recalled_memories):
    # An asynchronous boundary also makes snapshot/commit conflicts testable.
    await asyncio.sleep(0)
    action = "show_guard_badge" if "徽章" in player_input and any(word in player_input for word in ("出示", "给你看", "八折吗")) else None
    if npc_id == "npc_guard_captain" and guard_attitude == "FRIENDLY" and any(m["anchor_key"] == "rule:badge_acknowledged" for m in recalled_memories):
        dialogue = "巴隆已经转告我：你出示了有效卫兵徽章，他给你这批箭八折。谢谢你遵守约定。"
    elif npc_id == "npc_guard_captain":
        dialogue = "我这里没有与你这次询问相关的铁匠转告。进镇请守规矩。"
    elif npc_id == "npc_informant":
        dialogue = "我叫薇拉，消息自有价码。先在酒馆里听听风声吧。"
    else:
        dialogue = "我是巴隆。要核实卫兵优惠，请出示背包里的徽章。"
    return ModelOutput.model_validate({"schema_version": "1.0", "decision_summary": "固定回复提出候选，由后端核验真实背包。", "npc_dialogue": dialogue, "is_ooc_attempt": False, "proposed_actions": [{"action": action}] if action else [], "memory_anchor_to_save": None})
