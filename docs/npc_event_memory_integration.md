# YourWorld 事件记忆接入

## 从游戏事件写入

完成裁决后，在锁定当前存档的同一个数据库事务内写回执和记忆。徽章世界使用 `world_id` 和当前 `epoch`，营救使用独立 `game_id` 并固定为第 1 世代。两个入口共用 `archive_confirmed` 和 `search`。

| 游戏回执 | 归档接收者 | 来源 |
| --- | --- | --- |
| `R_BADGE` 已生效，铁匠核验有效徽章并告知卫兵八折 | 巴隆、雷恩 | 该次 `/api/v1/interact` 回执，事件标识沿用请求 UUID |
| `ALLEY_RESCUED`，薇拉带证人离开后巷并到达安全处 | 执行护送的薇拉 | 该次营救回执的事件 UUID 和请求 UUID |

新玩法可以从自己的权威事件投递。以下函数应在游戏调用方的存档事务中执行，`receipt` 和 `event` 来自该事务裁决后的回执。每个事件使用稳定 UUID，同一回执产生多件事时分别分配事件标识。用玩家可能说的词做关键词，最多八个。

```python
from backend.event_memory import ConfirmedEvent, MemoryScope, archive_confirmed

def archive_game_event(session, world, receipt, event):
    scope = MemoryScope("world", world.world_id, world.epoch, world.player_id)
    archive_confirmed(session, scope, ConfirmedEvent(
        event_id=event["id"],
        kind=event["kind"],
        request_id=receipt.request_id,
        revision=receipt.revision,
        fact=event["confirmed_fact"],
        keywords=tuple(event["keywords"]),
        audience=tuple(event["witnesses"]),
    ))
```

同一存档、世代、事件、NPC 的重复投递保留原记录。徽章的旧锚点 `rule:badge_acknowledged` 与记忆编号继续有效。营救迁移从旧的成功护送回执补记给实际执行者，拒绝、传话、普通聊天和玩家的成功自述不会生成成功记忆。

## 查询、交谈与追溯

运行 `alembic upgrade head` 后，用 `X-Demo-Token` 向 `POST /api/v1/memory/recall` 发送 JSON。例如，在走完后巷营救后，以本局 UUID 和新的问题请求 UUID 替换下面的占位值。

```json
{
  "scope_kind": "rescue",
  "scope_id": "<本局 UUID>",
  "player_id": "player_demo_01",
  "epoch": 1,
  "npc_id": "npc_informant",
  "request_id": "<请求 UUID>",
  "question": "那次你亲自护送的证人，最后从哪条路抵达安全处？"
}
```

徽章案例使用 `scope_kind: "world"`、徽章世界的 UUID 和当前 `epoch`，向 `npc_guard_captain` 询问本次转告。换成未获知的薇拉，或换一个世界 UUID，可比较隔离结果。查询使用游戏当前权限，回忆对话单独计数，结束的营救局仍可追问。每次正常答复会成为该 NPC 的新一轮回忆对话。原请求原样重传会读回保存的答复，响应头含 `Idempotency-Replayed: true`。

开发者可在 `sources` 中查看每条回忆的 `source_event_id`、`source_request_id` 和事实。徽章用 `world_id + epoch + source_request_id` 在 `safety_audit_log` 查互动回执。护送用 `game_id + source_request_id` 在 `rescue_turn_receipt` 查回执，再在 `state.events` 中对上事件 UUID。`supplied_memory_ids` 记录实际提供的条目，`cited_memory_ids` 是回答引用的条目。`provider` 记录实际模式、模型、供应商请求 ID 和已知用量。

## 复跑六轮对照

先配置独立的本机 MySQL 和 Redis，运行迁移并使用 `MODEL_MODE=stub` 准备剧情。以下脚本创建两个示例、重复提交原请求、检验未授权角色和其他存档，先让知情者回忆一轮，再进行六轮无关的回忆对话。

```powershell
.\.venv\Scripts\python.exe scripts\check_event_memory.py --output reports/event_memory.json
```

需要补做真实 MaaS 时，加 `--maas-env <保存了本人 MaaS Key 的本机 .env>`。两组对照都使用同一模型和参数。四个真实请求之前的事件与暖场由规则模式准备。脚本使用受控本机评测模式，发送 `?preview=true` 并分别使用 `X-CW-Experiment: full` 与 `no_memory`。预览有可重放的回执，不加入近期窗口。查看每对回执中 `common_context_sha256` 是否一致，以及开启组的召回 ID、引用 ID 与事实是否相符。

每个 NPC 的窗口最多六轮。新回忆对话优先占用窗口，剩余位置可取有效 Redis 徽章对话或营救存档中该角色自己的对话。模型上下文包含角色、问题、这段近期对话与授权记忆。游戏状态、布局和其他角色的回执留在游戏服务。回忆回复没有提交动作的字段。

接口和兼容细节见[技术契约](technical_contract.md#12-事件记忆与回忆对话)。独立操作者可先按本节复验，再用自己的提问措辞或事件接入。
