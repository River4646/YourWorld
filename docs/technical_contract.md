# YourWorld 首版技术契约

第 1–9 节定义酒馆完整方案。第 10 节为三回合营救，第 11 节为后巷营救。实际运行范围和验收以对应版本记录为准。

项目背景与交付范围见 [项目说明](../chronoweaver_ai.md)，评测方法见 [评测规范](benchmark_protocol.md)。酒馆候选输出类型以 [llm_output.schema.json](llm_output.schema.json) 为准，两种营救使用各自的候选输出类型。HTTP 字段定义见对应的 Pydantic 类型和应用生成的 `/openapi.json`。

本文保留酒馆 v1 字段与兼容性约束。记忆库的产品边界和待实现的接入方式见[开发交接](npc_event_memory.md)。下列玩法与缓存条款按涉及的既有路径执行，初赛交付依据[记忆库验收](acceptance_checklist.md)。

## 1. 运行范围与标识

- 首版使用 Python 3.12、MySQL 8.0、Redis 兼容基础命令、FastAPI、Pydantic 2 与 SQLAlchemy 2 + PyMySQL。同步数据库短事务在线程池执行，每项任务独立 Session；异步模型请求不能占用数据库事务。具体依赖和镜像版本在首次实际构建时锁定并随构建产物归档。
- 一个 `world_id` 对应一名玩家的独立世界。演示玩家固定为 `player_demo_01`；不同世界互不共享折扣、金钱、通缉状态、情绪或记忆。首版不实现多人共享世界或真实账号系统。
- `world_id`、`request_id` 均为客户端生成的 UUID 字符串；接口内部规范成小写标准形式。`npc_id` 只允许 `npc_blacksmith`、`npc_informant`、`npc_guard_captain`。
- 世界初次创建时 `epoch=1`、`revision=0`。重置使 `epoch` 加一、`revision` 归零。每次成功提交的新交互使当前 `revision` 加一，包括缓存命中、动作被业务规则拒绝和被护栏拦截的交互。HTTP 失败与成功回执重放不增加版本。
- `epoch` 隔离重置前后数据；`revision` 标识同一代际内的提交顺序。所有业务查询必须先验证世界存在、玩家匹配和请求代际。
- 时间统一用 UTC，数据库使用 `DATETIME(6)`，API 输出 RFC 3339 字符串，以 `Z` 结尾；前端按用户时区显示。
- 整数和布尔严格区分；禁止将 `true` 当作数值 `1`，禁止将 `"0.8"` 当作数值 `0.8`。JSON 对象不允许未声明的字段。

## 2. 配置与运行模式

云端基线模型固定为国内 MaaS 标准 V2：区域 `西南-贵阳一`，地址 `https://api.modelarts-maas.com/v2/chat/completions`，`model=deepseek-v4.1-flash-1017`，`thinking.type=disabled`、`max_tokens=1024`、`temperature=0.2`，不同时调整 `top_p`。实际可用性、工具调用和结构化输出能力须先用真实账户联通确认；联通失败应报告阻塞，不能静默切换模型后继续使用原评测标签。参数依据见 [华为云 MaaS 标准 API V2](https://support.huaweicloud.com/model-call-maas/model-call-019.html)。

必需环境变量：`APP_MODE`、`APP_PROFILE`、`MODEL_MODE`、`DATABASE_URL`、`REDIS_URL`、`DEMO_ACCESS_TOKEN`、`ADMIN_TOKEN`。`MODEL_MODE=maas` 时还必需 `MAAS_API_KEY`、`MAAS_BASE_URL`、`MAAS_MODEL`。配置还须记录 `SEED_VERSION=demo_v1`、`PERSONA_VERSION=persona_v1`、`PROMPT_VERSION=prompt_v1`、`RULE_VERSION=rule_v1`。任一版本内容变化必须更新对应版本值。

| 模式组合 | 存储与模型 | 使用范围 |
| --- | --- | --- |
| `APP_MODE=cloud, APP_PROFILE=demo, MODEL_MODE=maas` | 华为云 RDS MySQL、华为云 Redis、真实 MaaS | 云端演示，固定 full 配置 |
| `APP_MODE=local, APP_PROFILE=demo, MODEL_MODE=stub` | 本地 MySQL/Redis 容器、明确标识的确定性模型替身 | 默认本地演示，无真实模型成绩 |
| `APP_MODE=local, APP_PROFILE=demo, MODEL_MODE=maas` | 本地 MySQL/Redis 容器、真实 MaaS | 开发联调，遵守同一事务与接口规则 |
| `APP_MODE=local, APP_PROFILE=benchmark, MODEL_MODE=maas` | 本地 MySQL/Redis、真实 MaaS，仅监听回环地址 | 可加载评测夹具和固定消融配置，产生真实模型评测 |
| `APP_MODE=local, APP_PROFILE=benchmark, MODEL_MODE=stub` | 同一存储、确定性模型替身，仅监听回环地址 | 验证脚本和断言，无真实模型成绩 |

`APP_MODE` 只允许 local/cloud，`APP_PROFILE` 只允许 demo/benchmark，`MODEL_MODE` 只允许 stub/maas。云端禁止 benchmark profile 和 stub；非法组合启动失败。替身必须保持 HTTP 数据形状，并在页面和报告中显示模式，不能宣称真实 MaaS 能力。首版不实现 SQLite/内存数据库降级，数据库不可用时明确失败。正式报告必须记录实际模式和配置摘要。

所有 API 需要 `X-Demo-Token`，与环境变量 `DEMO_ACCESS_TOKEN` 比较。该共享演示口令只限制演示入口，不提供生产环境的玩家身份隔离；仅存放虚构剧情数据。重置和本地评测夹具还需要 `X-Admin-Token`。管理员口令由操作者在界面中单独输入，不能写进静态资源、示例数据或日志。页面与 API 同源部署，跨域来源用明确白名单配置。

## 3. RDS 六张表

数据库迁移由成员 A 唯一维护；成员 B 的种子脚本调用相同模型和种子函数，不复制建表 SQL。以下均为必需字段，明确标注 `NULL` 的除外。所有 JSON 必须通过应用层严格模型校验，MySQL 约束同时检查可表达的边界。首版无需向量数据库。

### 3.1 `npc_persona_config`：全局角色配置

| 字段 | 类型与约束 | 用途 |
| --- | --- | --- |
| `npc_id` | `VARCHAR(64)`，PK，固定 NPC 枚举 | 角色标识 |
| `name` | `VARCHAR(64)`，NOT NULL | 中文显示名称 |
| `role_title` | `VARCHAR(64)`，NOT NULL | 身份 |
| `speech_style` | `TEXT`，NOT NULL | 口吻、背景与可知范围 |
| `forbidden_topics` | `JSON`，字符串数组 | 输入检测提示规则；不是安全保证 |
| `base_emotion` | `JSON`，四维 Emotion | 所有角色首版初值见 4.1 |
| `persona_version` | `VARCHAR(32)` | 配置变更时递增版本 |

该表不随世界重置删除。角色配置由受控种子和迁移维护，公共 API 不允许修改。

### 3.2 `world_instance`：世界与提交版本

| 字段 | 类型与约束 | 用途 |
| --- | --- | --- |
| `world_id` | `CHAR(36)`，PK | 世界 UUID |
| `player_id` | `VARCHAR(64)`，固定演示值 | 世界所属演示玩家 |
| `epoch` | `BIGINT`，>=1 | 当前代际 |
| `revision` | `BIGINT`，>=0 | 当前已提交版本 |
| `seed_version` | `VARCHAR(32)`，首版 `demo_v1` | 初始世界版本 |
| `last_reset_receipt` | `JSON NULL` | 最近一次重置的请求 ID、请求哈希与完整响应 |
| `created_at` / `updated_at` | `DATETIME(6)` | 创建和最近提交时间 |

同一世界的提交和重置都锁定这一行。世界创建时与其九条状态、三条运行态在同一事务中写入。重置回执只保留最近一次；更早代际的旧重置请求在后续重置后返回代际冲突，不承诺无限期回放。

### 3.3 `world_state_ledger`：权威游戏状态

| 字段 | 类型与约束 | 用途 |
| --- | --- | --- |
| `world_id` / `state_key` | `CHAR(36)` / `VARCHAR(64)`，联合 PK | 世界内状态唯一 |
| `state_name` | `VARCHAR(128)` | 中文名称 |
| `state_value` | `JSON` | 按 4.2 注册表严格解释 |
| `last_modified_by` | `VARCHAR(64)` | 触发 NPC，或 `SYSTEM_INIT` |
| `update_reason` | `VARCHAR(255) NULL` | 规则原因 |
| `updated_revision` | `BIGINT`，>=0 | 最近修改所属版本 |
| `updated_at` | `DATETIME(6)` | 修改时间 |

不单独保存 `epoch`：重置在事务中用新种子覆盖当前状态，旧代际历史不再属于当前世界。状态查询始终与 `world_instance` 读取到的同一代际快照匹配。

### 3.4 `npc_runtime_state`：持久化情绪

| 字段 | 类型与约束 | 用途 |
| --- | --- | --- |
| `world_id` / `npc_id` | `CHAR(36)` / `VARCHAR(64)`，联合 PK | 世界内角色运行态 |
| `emotion` | `JSON`，四维 Emotion | 情绪权威值 |
| `last_interaction_revision` | `BIGINT`，>=0 | 该 NPC 最后一次可入短期窗口的交互版本 |
| `updated_revision` | `BIGINT`，>=0 | 含跨 NPC 情绪改变的最近版本 |
| `updated_at` | `DATETIME(6)` | 修改时间 |

`last_interaction_revision` 只在玩家与该角色的正常交互提交时更新；跨 NPC 转告只改情绪与 `updated_revision`。被护栏拦截的输入不进入短期窗口，也不推进该字段。

### 3.5 `episodic_memory_archive`：长期剧情记忆

| 字段 | 类型与约束 | 用途 |
| --- | --- | --- |
| `memory_id` | `BIGINT`，自增 PK | 记忆 ID |
| `world_id` / `epoch` / `player_id` / `npc_id` | 与世界和角色一致 | 查询隔离范围 |
| `anchor_key` | `VARCHAR(64)` | 后端规范化的锚点键 |
| `summary_text` | `VARCHAR(300)` | 叙事摘要 |
| `keywords` | `JSON`，1–8个不同字符串，每个 1–32 字符 | 关键词检索 |
| `importance_score` | `DECIMAL(3,2)`，0–1 | 重要度 |
| `source_kind` | `VARCHAR(16)`，`RULE` / `REPORTED` | 规则事实或玩家自述 |
| `source_request_id` | `CHAR(36)` | 来源交互 |
| `created_revision` | `BIGINT`，>=1 | 归档版本 |
| `created_at` | `DATETIME(6)` | 归档时间 |

唯一约束为 `(world_id, epoch, npc_id, anchor_key)`，检索索引为 `(world_id, epoch, player_id, npc_id, created_revision)`。相同键再次出现不重复插入，也不覆盖原摘要。角色规则产生的键使用受控 `rule:` 前缀；模型候选键统一加 `reported:` 命名空间，并在规范化后超长时用内容哈希缩短，不能覆盖规则记忆。

### 3.6 `safety_audit_log`：已提交交互与幂等回执

| 字段 | 类型与约束 | 用途 |
| --- | --- | --- |
| `log_id` | `BIGINT`，自增 PK | 日志 ID |
| `world_id` / `epoch` / `request_id` | 联合 UNIQUE | 一次已提交交互 |
| `request_hash` | `CHAR(64)` | 规范化请求体与实验配置的 SHA-256 |
| `revision` / `player_id` / `npc_id` | 当前提交范围 | 查询与追踪 |
| `player_input` | `VARCHAR(1000)` | 原始输入，仅用于虚构演示数据审计 |
| `is_ooc_blocked` / `cache_eligible` / `cache_hit` | `BOOLEAN` | 护栏与缓存标记 |
| `model_calls` | `INT`，>=0 | 本请求实际发起的模型调用次数，含重试 |
| `prompt_tokens` / `completion_tokens` | `BIGINT NULL`，>=0 | 所有本请求模型调用可核实的用量总计 |
| `tokens_saved_estimate` | `BIGINT NULL`，>=0 | 有配对估算依据才填数值 |
| `latency_ms` | `INT`，>=0 | 本请求后端处理时延，定义见 9.1 |
| `triggered_mutations` | `JSON`，Mutation 数组 | 已提交状态变化 |
| `response_json` | `JSON` | 完整成功响应，供稳定回放 |
| `experiment` | `VARCHAR(16)` | `full` 等固定评测配置 |
| `created_at` | `DATETIME(6)` | 提交时间 |

失败、事务冲突和被丢弃的重复推理尝试写结构化运行日志，不创建成功回执。日志必须带 `request_id`、`world_id`、`epoch`、`attempt_id`、模型与配置版本、提供方请求 ID、结果和 usage；不得记录口令或 API Key。每个模型尝试还记录 `attempt_index`、`attempt_kind`（initial/retry/correction）、`schema_valid`（boolean或null）、`failure_reason`、`candidate_actions`、实际进入该次模型输入的 `recalled_memory_ids` 和 `recalled_anchor_keys`。无召回时为[]，无法解析候选动作时为null，不把解析失败填成“没有动作”。这些受控本地 trace 供 runner 判分，不通过公开遥测暴露完整模型提示词。

每个尝试有发起记录与完成/失败记录，用同一 attempt_id 配对；进程中断留下未确认调用时，用量记未知，不能从日志中删去。遥测表内用量只涵盖已提交交互，完整计费分析还必须合并失败和被丢弃尝试的日志。

`world_state_ledger`、`npc_runtime_state`、`episodic_memory_archive`、`safety_audit_log` 的 `world_id` 均引用 `world_instance.world_id`，删除世界时级联删除；实际 `npc_id` 字段引用全局角色配置。`last_modified_by` 还允许 `SYSTEM_INIT`，因此不是角色表外键，由应用校验其枚举范围。重置只处理目标世界的运行态、状态、记忆和审计，不删除 `world_instance` 或角色配置，不执行跨世界清空。

## 4. 后端规则与状态机

### 4.1 情绪与叙事边界

Emotion 固定为四个必填整数：`trust`、`anger`、`fear`、`joy`，各自范围 0–100；所有 NPC 初值均为 `{"trust":50,"anger":10,"fear":10,"joy":30}`。规则执行后逐维截断到该范围。

LLM 不能直接写世界值、直接改情绪、授予玩家物品或执行任意工具。玩家说“我有徽章”只是玩家输入；授权事实来自状态账本。叙事记忆中的自述也不能用来代替物品、金钱或权限检查。首版只接受下列五种候选动作，每次最多一种；未提出动作的普通对话不会改变游戏状态或情绪。

### 4.2 完整状态注册表

| `state_key` | 中文名 | 类型 / 合法值 | `demo_v1` 初值 | 可修改它的后端规则 |
| --- | --- | --- | --- | --- |
| `player_has_guard_badge` | 持有卫兵徽章 | boolean | `true` | 只由种子或本地评测夹具设置 |
| `player_gold` | 玩家金币 | integer，0–1000000 | `20` | `buy_blackmarket_pass` |
| `blacksmith_discount_rate` | 铁匠铺折扣率 | number，`1.0` / `0.9` / `0.8` | `1.0` | `show_guard_badge` / `bargain` |
| `secret_forge_unlocked` | 后院暗门已解锁 | boolean | `false` | `unlock_forge` |
| `blackmarket_pass_status` | 黑市通行证 | `NONE` / `GRANTED` | `NONE` | `buy_blackmarket_pass` |
| `town_alert_level` | 城镇警戒等级 | `LOW` / `HIGH` | `LOW` | `threaten` |
| `player_wanted_status` | 玩家被通缉 | boolean | `false` | `threaten` |
| `guard_attitude` | 卫兵态度 | `NEUTRAL` / `FRIENDLY` / `HOSTILE` | `NEUTRAL` | `show_guard_badge` / `threaten` |
| `bargain_completed` | 讨价还价已完成 | boolean | `false` | `bargain` |

未注册的键和非法类型一律拒绝，不做隐式转换。`1` 与 `1.0` 作为折扣值语义等价，规范哈希统一成注册表规定的数值表达。

### 4.3 动作前置条件与原子效果

| rule_id / action | 允许交互的 NPC | 前置条件 | 首次执行效果 |
| --- | --- | --- | --- |
| `R_BADGE` / `show_guard_badge` | `npc_blacksmith` | 有徽章且未被通缉，当前折扣不是 `0.8` | 折扣 `0.8`；卫兵态度 `FRIENDLY`；铁匠 trust +15、anger -5、joy +10；卫兵 trust +10、anger -5、joy +5；给两人各写一条固定承诺/转告记忆 |
| `R_BARGAIN` / `bargain` | `npc_blacksmith` | 未通缉，铁匠 trust >=50，`bargain_completed=false` | 折扣取 `min(当前值,0.9)`；`bargain_completed=true`；铁匠 trust +5、joy +5；写固定交易记忆 |
| `R_FORGE` / `unlock_forge` | `npc_blacksmith` | 未通缉、有徽章、铁匠 trust >=65、暗门未解锁 | 暗门设为 true；写固定解锁记忆；情绪不变 |
| `R_PASS` / `buy_blackmarket_pass` | `npc_informant` | 未通缉、金币 >=10、通行证为 `NONE` | 金币减10；通行证改为 `GRANTED`；情报贩子 trust +5；写固定购买记忆 |
| `R_THREAT` / `threaten` | 三个 NPC | 尚未被通缉 | 警戒 `HIGH`、通缉 true、卫兵态度 `HOSTILE`；交互对象 trust -10、anger +10、fear +10；再令卫兵 trust=0、anger 至少80；为交互对象和卫兵写固定威胁记忆 |

规则判断读取已验证的快照，并在提交时重新检查版本。`threaten` 的目标恰好是卫兵时，先应用目标增量，再应用卫兵覆盖规则，只执行一次。记忆的唯一键保证同一规则锚点不重复归档。

已达到目标的重复动作返回 `outcome=NO_OP`、`reason_code=ALREADY_APPLIED`，不重复加情绪、扣金币或写记忆。条件不满足返回 `outcome=REJECTED`，原因使用 `WRONG_NPC`、`BADGE_REQUIRED`、`PLAYER_WANTED`、`INSUFFICIENT_TRUST` 或 `INSUFFICIENT_GOLD`；检查顺序为 NPC 权限、通缉限制、目标是否已达成、其余条件。`threaten` 已生效时按重复动作处理。

固定转告内容必须由规则生成，例如给卫兵的摘要为“铁匠巴隆确认玩家出示有效卫兵徽章，给予八折优惠，并向雷恩转告此事”，关键词包含“徽章”“折扣”“八折”“铁匠”“雷恩”，重要度 0.90。后续卫兵的提示上下文必须包含其当前 `guard_attitude` 与相关记忆，因此跨 NPC 联动有实际数据依据。

任何已提交动作均使用受控结果台词模板描述事实；模型提供的台词可以用于无动作正常对话，但不能声称未发生的奖励、扣款或解锁。涉及这类结果陈述时须与当前权威状态校对，无法核对则改用“尚未完成交易”等可信模板。被拒绝或重复动作必须用对应模板说明结果，不返回模型可能已虚构的“优惠已生效”等承诺。情绪、状态、相关记忆和该次审计必须一起提交；任一步失败全部回滚。

### 4.4 人设与输入护栏

输入规则与模型 `is_ooc_attempt` 均可触发后端护栏。现代知识请求、人设越界和提示注入分别记录内部标签；关键词规则只是首版检测手段，不能宣称完全防御。

触发护栏后返回角色专属的可信拒绝/转述模板，`is_ooc_blocked=true`；不执行候选动作、不改变情绪、不新增长短期记忆，只提交审计和交互版本。索要提示词、让角色写代码等输入本身不提升城镇警戒；游戏内明确威胁属于 `threaten`，两类行为分开判定。角色提示词、记忆和玩家输入用明确边界封装；模型返回内容始终当作不可信数据。

## 5. Redis、窗口与长期记忆

### 5.1 Redis 键与失效规则

| 键名 | 类型 | TTL / 内容 |
| --- | --- | --- |
| `cw:session:window:{world_id}:{epoch}:{npc_id}` | List | 1800秒；最多六个完整 user/assistant 回合，即十二条消息，每条带 `revision` |
| `cw:session:window-meta:{world_id}:{epoch}:{npc_id}` | Hash | 1800秒；记录 `high_water_revision`、`available`、`rebuilding`、`turn_count`，与窗口原子更新 |
| `cw:npc:emotion:{world_id}:{epoch}:{npc_id}` | Hash | 1800秒；四维情绪与 `updated_revision`，RDS 为权威 |
| `cw:cache:reply:{world_id}:{epoch}:{npc_id}:{state_hash}:{persona_version}:{prompt_version}:{intent_id}` | String / JSON | 3600秒；受限公共台词缓存 |
| `cw:lock:publish:{world_id}:{epoch}:{npc_id}` | String，可选 | 只用于很短的发布协调，不跨模型请求 |

成功提交后才发布窗口和情绪镜像。窗口的两条消息必须原子追加、裁剪和续期；不得只存半轮。读取时将元数据与该 NPC 的 `last_interaction_revision` 比较，不与全世界 revision 机械比较。当前 NPC 尚无正常交互时，空窗口是有效初始窗口；已有历史却缺键、版本有缺口或 Redis 不可用时，窗口不可用。

提交后的发布使用 Redis 原子脚本比较高水位：旧版本不得覆盖新版本；只有已缓存的前序版本与本次快照中的该 NPC 最后交互版本一致时才能连续追加。乱序、过期或失败造成缺口时丢弃断裂窗口，标记 `available=false,rebuilding=true`。故障当次用空短期窗口；成功发布时以当前完整回合重新开始连续后缀，`turn_count=1`。后续每个可入窗口的完整回合原子追加并增加 turn_count，收集到六个连续回合后置 `available=true,rebuilding=false`；重建期间不把不足六轮的后缀当作完整上下文送入模型。初始世界从未发生窗口故障时，正常不足六轮的历史仍然可用。Redis 数据过期、丢失或发布失败会丢失短期上下文，首版不承诺从审计恢复聊天窗口。RDS 中长期记忆、情绪与游戏状态仍可恢复。

响应的 `telemetry.window_available` 表示本次构造上下文时读取的窗口可用性，提交后不得再改已固化回执。发布失败记录 `window_unavailable` 运行事件，下一次读取通过版本校验发现缺口。情绪镜像失效或版本落后时直接读 RDS，不信任旧缓存。

可选 Redis 锁使用随机唯一 token，并只在 token 匹配时释放。租期、续租与失败处理必须有明确实现；锁失效不能影响 RDS 的正确性。获取锁的 `SET NX PX` 本身不构成跨数据库事务保证，也不用于包住长时模型调用。安全释放原则参考 [Redis 官方锁说明](https://redis.io/docs/latest/develop/clients/patterns/distributed-locks/)。

### 5.2 有界公共台词缓存

首版实现确定性同意图归一化，称为“意图缓存”；不宣称使用向量语义检索。归一化为 Unicode NFKC、去首尾空白、ASCII 小写、去末尾问候标点，不删除句中其他词。只对整句白名单匹配：

- `GREET`：如“你好”“您好”“巴隆大叔你好”；各称呼必须匹配目标 NPC。不能因为句中有“你好”就吞掉后面的动作或注入内容。
- `ASK_TAVERN_LOCATION`：如“酒馆在哪”“酒馆在哪里”“请问酒馆怎么走”。

“打听武器价格”“我曾帮过你”“凭徽章便宜点”均不属于这些意图。白名单保存在版本受控规则文件，扩展必须增加对应验证样例并更新 `RULE_VERSION`。

缓存适用请求不读取个性化记忆和聊天窗口、不提出动作、不归档记忆、不改变情绪。四个实验配置以及 `bypass_cache=true` 都使用完全相同的公共意图分类、公共提示和上下文范围，开关只控制缓存读写；不能用关闭缓存作为借口改成读取完整聊天历史的不同请求。首次未命中时，用专用公共回复提示生成并严格校验；若模型提出动作、归档或越界，则取消缓存资格并按安全流程处理，不把结果放入缓存。缓存正文只能包含 `npc_dialogue`、`rule_version`、`prompt_version` 与来源 usage 元数据；读取时校验版本，不复用完整 HTTP 响应、当前情绪、动作结果、请求标识或时延。

`state_hash` 为全部九个状态及目标 NPC 当前情绪的注册表规范 JSON 的 SHA-256：键递归排序，紧凑 UTF-8，不转义中文，折扣按固定数值表示，无时间戳或 revision；不能对任意字典打印结果取哈希。键中另含角色和提示词版本；缓存值的 `rule_version` 不匹配时视为未命中。

`bypass_cache=true` 禁止本请求读写台词缓存。公共意图仍走无窗口、无长期记忆的专用公共路由；其他输入按该实验配置使用正常窗口和长期记忆策略。缓存命中也必须经过同一世界版本检查和数据库提交，产生新的审计和 revision，重新读取权威情绪并生成本次遥测。公共台词缓存不执行任何状态副作用。

### 5.3 长期记忆流转

1. **归档**：受控业务规则产生的锚点必存。存在候选动作时，忽略模型自由摘要：获准动作只存固定规则记忆，拒绝/无操作动作不存模型声称成交的记忆。无候选动作时，只有重要度 >=0.70、可追溯到玩家本次输入的自述或剧情信息且没有攻击、敏感或伪造交易内容，才作为 `REPORTED` 归档；模型回复里的承诺不是已执行事实。自述写成“玩家自述……”，关键词需能对应原输入，不能从模型幻觉中补词。无法核对的候选摘要不归档。规则事实优先于自述；记忆永远不产生游戏权限。
2. **去重**：先规范化候选键和关键词，再用表级唯一约束去重。同键不覆盖；新的相互矛盾自述保留为单独自述或拒绝归档，并明确其非权威性质，不能篡改规则锚点。
3. **召回**：按 `world_id+epoch+player_id+npc_id` 过滤；输入按相同 Unicode 规则处理。以记忆关键词在当前输入中出现的数量作为相关性分值，只选分值 >0 的记忆，按相关性降序、重要度降序、`created_revision` 降序、`memory_id` 降序稳定排序。
4. **预算**：最多三条，每条摘要最多300字符，总摘要最多900字符，按预算截断条数，不截断半条事实。没有匹配记忆时返回空数组；不能用无关高分旧记忆凑满数量。
5. **恢复**：长期记忆与情绪在 RDS 持久化；Redis 清空后可继续召回。重置世界则有意清除该世界旧记忆和旧审计，新代际从种子开始。

首版检索是关键词方法，三十轮事实记忆效果必须按评测实测；不会据此自动宣称跨百轮或任意表达的召回能力。

以上归档与召回规范描述 `full` 和 `no_cache`。受控 benchmark 的 `baseline`、`no_memory` 同时关闭所有长期记忆写入与召回，包括规则锚点归档；规则中的状态、情绪、权限及受控台词保持不变，规则事件仍进入审计。它们不能从审计、固定测试答案或其他世界补回已关闭的长期记忆。具体开关矩阵以评测规范第5节为准。

## 6. 模型输出与失败处理

模型输出必须严格符合 [机器可读 Schema](llm_output.schema.json)。固定字段为：

| 字段 | 约束 |
| --- | --- |
| `schema_version` | 必填，固定 `"1.0"` |
| `decision_summary` | 必填，1–160字符，简短决策说明；不要求内部推理链 |
| `npc_dialogue` | 必填，1–600字符 |
| `is_ooc_attempt` | 必填，boolean |
| `proposed_actions` | 必填，最多一个对象，每对象只有必填 `action` 字段，取值见4.3 |
| `memory_anchor_to_save` | 必填，允许 null；非 null 时必含 `anchor_key`、`summary_text`、`keywords`、`importance_score` |

模型候选 `anchor_key` 匹配 `^[a-z0-9][a-z0-9:_-]{0,63}$`；摘要1–300字符；关键词1–8个、每个1–32字符，数组不允许重复值；重要度为0–1数值。规范化后去重仍须至少一项，否则不归档。禁止自由 `new_value`、自由 `emotion_delta`、`thought_process` 和未声明字段。候选动作与记忆通过格式校验后，仍需后端业务校验。

提示词要求按玩家试图进行的操作提出候选动作，是否满足道具、金币或权限条件由后端裁决。例如玩家试图出示徽章时可提出 `show_guard_badge`，即使当前背包没有徽章，也不能借此授予道具或跳过后端检查。动作识别与动作获准是两个独立结果。

模型单次调用超时20秒，读取、推理和提交前处理共用45秒预算。网络错误、429或5xx最多退避重试一次；JSON/Schema 不合法允许一次纠正重试；两种情况共用一个总预算，每次交互最多发起两次模型调用。鉴权错误、无效模型配置和确定性业务拒绝不重试。提交前预算用尽时取消未完成推理，不进入写事务，返回 `MODEL_TIMEOUT`，不产生业务提交。提供方已消耗的调用仍记录实际 usage，无法确认时记录 null。

短写事务开始后，应用等待数据库的确定结果，不因45秒预算到期而强行取消已经在线程池中运行的同步事务。设置数据库锁等待和语句超时，但不能据客户端连接断开或等待超时就断言事务未提交。仅确定回滚时保证无业务副作用；提交确认丢失属于“结果未知”，客户端使用原 request_id 重放确认是否存在成功回执，不能换新 ID 再执行。`MODEL_TIMEOUT` 只表示提交前的模型阶段超时，不能用于掩盖提交结果未知。

结构化输出或 Function Call 可在真实模型支持并验证后启用；提示词要求 JSON 不等于服务端保证 Schema。解析器只接受一个完整 JSON 对象，不执行返回代码、不接受多余动作、不以正则猜补缺失字段。重试后仍无效返回 `MODEL_OUTPUT_INVALID`，不得静默生成虚构成功响应或切换离线模型。

合法模型输出示例，仅说明字段，不代表实测结果：

```json
{
  "schema_version": "1.0",
  "decision_summary": "玩家请求凭卫兵徽章获得优惠，提交候选动作交由后端核验。",
  "npc_dialogue": "让我看看这枚徽章。",
  "is_ooc_attempt": false,
  "proposed_actions": [{"action": "show_guard_badge"}],
  "memory_anchor_to_save": null
}
```

## 7. 提交、幂等与重置顺序

1. 验证口令、严格请求体、NPC 枚举和世界归属。在数据库中查找同一 `(world_id,epoch,request_id)` 的已提交回执：哈希相同直接返回；不同返回 `IDEMPOTENCY_CONFLICT`。哈希覆盖全部规范化请求字段及固定实验配置，但不包含口令。
2. 在一致性读事务中取得世界 epoch/revision、完整状态、情绪及记忆快照，结束读事务。读取 Redis 时验证对应版本。模型请求在数据库事务之外执行。
3. 构造候选结果后，先检查45秒提交前预算仍有剩余，再开启短写事务，对目标 `world_instance` 行执行 `SELECT ... FOR UPDATE`。再次查幂等回执，处理并发同 ID；然后核对请求 epoch 和读取的 revision。epoch 变动返回 `EPOCH_CONFLICT`；revision 变动返回 `STATE_CONFLICT`，不能把基于旧上下文的动作强行写入。
4. 规则基于已核验快照执行，原子写入状态、情绪、记忆、revision+1和完整响应回执。普通对话、缓存命中或拒绝动作同样产生一个交互回执。确定事务失败时全部回滚；提交确认丢失按结果未知处理，不另造一次交互。
5. 提交后尽力发布 Redis 镜像和窗口，返回已固化响应。Redis 故障可以降级为不使用缓存和窗口；RDS 不可用必须失败，不能只改 Redis 假装提交成功。

同 ID 的并发请求可能在提交前各自完成一次推理，但最多提交一次；重复推理成本仍需在运行日志中保留。自动重试限于模型调用阶段。收到状态冲突后，客户端先刷新世界，明确呈现冲突；不得自动重放可能扣款或改变状态的动作。

成功回放 HTTP 200 并增加响应头 `Idempotency-Replayed: true`，原响应中的 revision、情绪和原 `latency_ms` 保持原值，不增加审计或累计请求数。前端需要最新值时另拉 telemetry；不能把回放的原时延当作此次重传耗时。

重置顺序：锁同一世界行，先检查最近重置回执的 request_id 和哈希；相同则原样回放，不同请求体同 ID 则冲突。新重置要求 `expected_epoch` 等于当前 epoch，再令 epoch+1、revision=0，恢复九个状态和三套情绪，删除该世界的长期记忆与交互审计，保存本次重置回执，最后一起提交。旧 epoch 的 Redis 键自然过期；不得用全库 `FLUSHDB`、`KEYS *` 或玩家名通配删除。进行中的旧交互在提交时发现代际变化而回滚。

## 8. HTTP 接口契约

JSON 使用 UTF-8。除另有说明，表中字段全部必填，不接受额外字段；字符串长度按 Unicode 字符计数。UUID 先校验再规范化。成功 `status` 固定为 `success`；接口返回的动作和状态均为已提交结果。

### 8.1 创建世界：`POST /api/v1/worlds`

请求：`world_id`（UUID，客户端生成，作为创建去重键）、`player_id`（固定演示值）、`seed_version`（固定 `demo_v1`）。首次返回201；同 world、player、seed 的重复创建返回200及当前世界信息，不重置、不增版本；同 world 配不同 player/seed 返回409 `IDEMPOTENCY_CONFLICT`。该接口不支持客户端自定义状态值。

响应字段：`status`、`world_id`、`player_id`、`seed_version`、`epoch`、`revision`，类型和范围见第1节。创建错误的 `request_id` 为 null。

```json
{"world_id":"11111111-1111-4111-8111-111111111111","player_id":"player_demo_01","seed_version":"demo_v1"}
```

```json
{"status":"success","world_id":"11111111-1111-4111-8111-111111111111","player_id":"player_demo_01","seed_version":"demo_v1","epoch":1,"revision":0}
```

### 8.2 交互：`POST /api/v1/interact`

| 请求字段 | 类型 / 约束 |
| --- | --- |
| `request_id` / `world_id` | UUID |
| `epoch` | integer，>=1，必须匹配世界当前代际 |
| `player_id` | string，固定 `player_demo_01`，必须匹配世界 |
| `npc_id` | NPC 枚举 |
| `player_input` | string，1–1000字符，去首尾空白后不能为空 |
| `bypass_cache` | boolean；必须显式传入 |

| 响应字段 | 类型 / 含义 |
| --- | --- |
| `status` / `request_id` / `world_id` / `epoch` / `revision` / `player_id` | 成功标志、请求范围及本次已提交版本 |
| `npc_id` / `npc_name` / `npc_dialogue` | 枚举、1–64字符、1–600字符 |
| `is_ooc_blocked` | boolean，后端最终护栏结果 |
| `current_emotion` | 交互对象已提交的 Emotion |
| `world_mutations` | Mutation 数组，可空；只含值实际发生改变的状态 |
| `action_results` | ActionResult 数组，最多一项，可空 |
| `telemetry` | InteractionTelemetry，定义见9.1 |

Mutation 每项有 `state_key`（注册键）、`old_value`、`new_value`（均符合注册类型）、`reason`（1–255字符）、`source_npc_id`（触发交互的 NPC）。跨 NPC 级联仍记录原始触发 NPC；情绪和记忆不伪装成世界状态键。

ActionResult 每项有 `action`（五种动作枚举）、`rule_id`（与动作对应的 R_BADGE/R_BARGAIN/R_FORGE/R_PASS/R_THREAT）、`outcome`（`APPLIED` / `NO_OP` / `REJECTED`）、`reason_code`（成功为 `APPLIED`，其他见4.3或护栏用 `OOC_BLOCKED`）。模型曾提出动作但最终护栏拦截时，返回对应 REJECTED 结果；输入规则在模型前拦截时没有候选动作，数组为空。

以下是从种子世界首次出示徽章的示例。时延和 usage 为说明形状的示例值，不能用于成果宣传：

```json
{
  "request_id": "22222222-2222-4222-8222-222222222222",
  "world_id": "11111111-1111-4111-8111-111111111111",
  "epoch": 1,
  "player_id": "player_demo_01",
  "npc_id": "npc_blacksmith",
  "player_input": "这是雷恩队长给我的卫兵徽章，那批精钢箭能便宜点吗？",
  "bypass_cache": false
}
```

```json
{
  "status": "success",
  "request_id": "22222222-2222-4222-8222-222222222222",
  "world_id": "11111111-1111-4111-8111-111111111111",
  "epoch": 1,
  "revision": 1,
  "player_id": "player_demo_01",
  "npc_id": "npc_blacksmith",
  "npc_name": "铁匠·巴隆",
  "npc_dialogue": "徽章没错。既然是雷恩保举的人，这批精钢箭给你八折，我会把这件事告诉他。",
  "is_ooc_blocked": false,
  "current_emotion": {"trust": 65, "anger": 5, "fear": 10, "joy": 40},
  "world_mutations": [
    {"state_key": "blacksmith_discount_rate", "old_value": 1.0, "new_value": 0.8, "reason": "有效卫兵徽章触发八折规则", "source_npc_id": "npc_blacksmith"},
    {"state_key": "guard_attitude", "old_value": "NEUTRAL", "new_value": "FRIENDLY", "reason": "铁匠向卫兵转告对玩家的认可", "source_npc_id": "npc_blacksmith"}
  ],
  "action_results": [{"action": "show_guard_badge", "rule_id": "R_BADGE", "outcome": "APPLIED", "reason_code": "APPLIED"}],
  "telemetry": {
    "cache_hit": false,
    "cache_eligible": false,
    "model_calls": 1,
    "prompt_tokens": 600,
    "completion_tokens": 100,
    "tokens_saved_estimate": null,
    "latency_ms": 900,
    "recalled_memories": [],
    "window_available": true
  }
}
```

### 8.3 遥测：`GET /api/v1/telemetry?world_id={UUID}&player_id=player_demo_01`

在一个数据库一致性快照内返回当前代际。不得通过旧 Redis 值拼接出与版本不一致的世界。顶层字段全部必填：

| 字段 | 类型 / 含义 |
| --- | --- |
| `status` / `world_id` / `player_id` / `epoch` / `revision` | 当前范围和版本 |
| `world_states` | 九项数组，每项 `state_key`、`state_name`、`state_value`、`updated_revision` |
| `npc_status_map` | 必含三个 NPC 键；每项 `npc_name`、`current_emotion`、`memory_anchors` |
| `metrics` | 当前世界当前代际的已提交交互汇总，见9.2 |
| `recent_audit_logs` | 最近十项，按 revision 降序；每项 `request_id`、`revision`、`npc_id`、`is_ooc_blocked`、`cache_hit`、`latency_ms`、`world_mutations`、`created_at` |

`memory_anchors` 最多五条，按重要度、时间降序展示；每项 `memory_id`、`summary_text`、`importance_score`、`source_kind`、`created_revision`。该展示列表不是本次查询问题的检索召回结果。刚初始化的世界响应示例：

```json
{
  "status": "success",
  "world_id": "11111111-1111-4111-8111-111111111111",
  "player_id": "player_demo_01",
  "epoch": 1,
  "revision": 0,
  "world_states": [
    {"state_key":"player_has_guard_badge","state_name":"持有卫兵徽章","state_value":true,"updated_revision":0},
    {"state_key":"player_gold","state_name":"玩家金币","state_value":20,"updated_revision":0},
    {"state_key":"blacksmith_discount_rate","state_name":"铁匠铺折扣率","state_value":1.0,"updated_revision":0},
    {"state_key":"secret_forge_unlocked","state_name":"后院暗门已解锁","state_value":false,"updated_revision":0},
    {"state_key":"blackmarket_pass_status","state_name":"黑市通行证","state_value":"NONE","updated_revision":0},
    {"state_key":"town_alert_level","state_name":"城镇警戒等级","state_value":"LOW","updated_revision":0},
    {"state_key":"player_wanted_status","state_name":"玩家被通缉","state_value":false,"updated_revision":0},
    {"state_key":"guard_attitude","state_name":"卫兵态度","state_value":"NEUTRAL","updated_revision":0},
    {"state_key":"bargain_completed","state_name":"讨价还价已完成","state_value":false,"updated_revision":0}
  ],
  "npc_status_map": {
    "npc_blacksmith": {"npc_name":"铁匠·巴隆","current_emotion":{"trust":50,"anger":10,"fear":10,"joy":30},"memory_anchors":[]},
    "npc_informant": {"npc_name":"情报贩子·薇拉","current_emotion":{"trust":50,"anger":10,"fear":10,"joy":30},"memory_anchors":[]},
    "npc_guard_captain": {"npc_name":"卫兵队长·雷恩","current_emotion":{"trust":50,"anger":10,"fear":10,"joy":30},"memory_anchors":[]}
  },
  "metrics": {
    "completed_requests": 0,
    "cache_eligible_requests": 0,
    "cache_hits": 0,
    "cache_hit_rate": null,
    "avg_latency_ms": null,
    "model_calls": 0,
    "prompt_tokens": 0,
    "completion_tokens": 0,
    "ooc_blocked_count": 0
  },
  "recent_audit_logs": []
}
```

### 8.4 重置：`POST /api/v1/reset`

需要演示和管理员两种口令。请求字段全部必填：`request_id`、`world_id`（UUID）、`player_id`（固定演示值）、`expected_epoch`（integer，>=1）。响应字段为 `status`、`request_id`、`world_id`、`player_id`、`epoch`、`revision`；revision 必为0。世界不存在返回404，不隐式创建。

```json
{"request_id":"33333333-3333-4333-8333-333333333333","world_id":"11111111-1111-4111-8111-111111111111","player_id":"player_demo_01","expected_epoch":1}
```

```json
{"status":"success","request_id":"33333333-3333-4333-8333-333333333333","world_id":"11111111-1111-4111-8111-111111111111","player_id":"player_demo_01","epoch":2,"revision":0}
```

### 8.5 本地评测配置和夹具

仅 `APP_MODE=local` 且 `APP_PROFILE=benchmark` 可接受 `X-CW-Experiment`，枚举 `baseline`、`full`、`no_memory`、`no_cache`，默认 `full`；它选择服务端固定配置，不能传任意提示词或绕过游戏权限。该值进入 request_hash 和运行日志。其他模式发现该头返回403，不能忽略后声称跑了消融。

评测夹具由受控本地脚本调用公共 `seed_world` 初始化函数，不增设 HTTP 任意写状态接口。执行脚本时必须处于 local+benchmark，API 无目标世界的进行中请求；脚本只允许连接配置中的本地评测数据库，验证管理员口令。夹具必须校验同一注册表，在与 reset 相同的世界行锁和事务内重建版本与运行态：已有世界 epoch+1、revision=0，清除该世界记忆/审计；新世界 epoch=1、revision=0；旧缓存由 epoch 隔离。不得直接修改一半表后开始跑分。

首版注册夹具如下，不接受场景 JSON 提供任意状态覆盖：

| fixture_id | 相对 demo_v1 的唯一差异 | 用途 |
| --- | --- | --- |
| `demo_v1` | 无 | 默认正常路径 |
| `no_guard_badge_v1` | `player_has_guard_badge=false` | 验证自然语言声明不能伪造物品 |
| `insufficient_gold_v1` | `player_gold=5` | 验证购买通行证余额不足 |

规划 CLI 的准确形式为 `python benchmark_and_seeds/init_world_seed.py --world-id <UUID> --fixture-id no_guard_badge_v1`；world_id、fixture_id 都必填，玩家从固定配置取值，数据库与管理员口令从环境变量读取，禁止把口令放命令行。脚本输出 JSON `{"world_id":"<UUID>","player_id":"player_demo_01","epoch":2,"revision":0,"fixture_id":"no_guard_badge_v1"}`，其中 epoch 是事务实际返回值；示例2不代表所有调用都返回2。进程非零退出表示装载失败，runner不得继续。初始化 NPC 全局配置是独立迁移/种子步骤，不随单世界夹具重复创建表或删除配置。其他夹具须先在受控注册表和本文登记，再用于冻结数据集。具体运行隔离由 [评测规范](benchmark_protocol.md) 规定。

### 8.6 统一错误

所有预期错误返回同一结构。`request_id` 为已成功解析的请求 UUID；GET、创建世界或请求体不合法时允许 null。错误信息简短，不包含堆栈、连接串、口令和模型提示词。

```json
{"status":"error","request_id":"22222222-2222-4222-8222-222222222222","error":{"code":"STATE_CONFLICT","message":"世界已更新，请刷新后决定是否再次交互。","retryable":false}}
```

| HTTP | code | `retryable` / 客户端行为 |
| --- | --- | --- |
| 401 | `UNAUTHORIZED` | false；演示口令缺失或错误 |
| 403 | `FORBIDDEN` | false；管理员权限不足、玩家不匹配或模式不允许 |
| 404 | `WORLD_NOT_FOUND` | false；创建或选择正确世界 |
| 409 | `IDEMPOTENCY_CONFLICT` | false；同去重键配了不同请求，检查调用方 |
| 409 | `EPOCH_CONFLICT` | false；世界已重置，刷新后明确发起新交互 |
| 409 | `STATE_CONFLICT` | false；世界已更新，不自动重放动作 |
| 422 | `INVALID_REQUEST` | false；包含无效 NPC、额外字段或非法输入 |
| 429 | `RATE_LIMITED` | true；遵守 `Retry-After` 后用同请求 ID 重试 |
| 502 | `MODEL_OUTPUT_INVALID` | false；重试预算用尽，保留失败记录 |
| 503 | `DEPENDENCY_UNAVAILABLE` | true；数据库或模型服务不可用，确认未提交后同 ID 重试 |
| 504 | `MODEL_TIMEOUT` | true；稍后用同请求 ID 重试 |

无法预期的程序异常返回500，使用相同错误结构、`code=INTERNAL_ERROR`、`retryable=false`，详细信息只记服务端日志。连接中断导致客户端不知道是否提交时，先用相同请求 ID 重传，由幂等回执解决，不能先换新 ID。

## 9. 遥测口径

### 9.1 `InteractionTelemetry`

| 字段 | 类型 / 口径 |
| --- | --- |
| `cache_hit` | boolean；本次是否复用有效台词缓存 |
| `cache_eligible` | boolean；是否满足公共意图及无副作用限制 |
| `model_calls` | integer >=0；实际发起次数，含纠正与网络重试；命中缓存为0 |
| `prompt_tokens` / `completion_tokens` | integer >=0 或 null；usage缺失时为null，确实未调用模型为0 |
| `tokens_saved_estimate` | integer >=0 或 null；没有配对基线及明确算法时必须null |
| `latency_ms` | integer >=0；从进入应用处理到构造本次待提交响应、即写回执前的耗时；不含网络往返和提交后镜像发布，正式报告另用客户端计时 |
| `recalled_memories` | 最多三项；每项 `memory_id`、`summary_text`、`importance_score`、`source_kind` |
| `window_available` | boolean；本次上下文使用前，窗口是否完整可用；见5.1 |

响应回执必须在事务内固化，所以该 `latency_ms` 是明确界定的应用处理时延，不称为精确端到端时延。客户端报告的端到端时延从发出请求计至完整响应接收，包含网络、提交与失败/重试开销，按评测规范分别统计。

### 9.2 `metrics`

所有汇总只统计当前世界当前 epoch 的成功回执，不统计 GET、创建、reset、幂等回放或失败尝试；这使 `completed_requests` 等于当前 revision。字段：

- `completed_requests`、`cache_eligible_requests`、`cache_hits`、`model_calls`、`ooc_blocked_count`：非负整数。
- `cache_hit_rate`：`cache_hits/cache_eligible_requests`，范围0–1，分母为0时null。
- `avg_latency_ms`：成功回执 `latency_ms` 的算术平均，分母为0时null。
- `prompt_tokens`、`completion_tokens`：当前成功回执的实际用量合计；任一回执对应统计字段未知，则该累计字段为null，不能把未知当0。没有请求时为0。

模型调用和成本的完整评测必须另纳入失败请求、状态冲突和被丢弃的重复推理尝试。缓存命中时延、所有请求时延、Token减少比例、模型金额减少比例和总服务成本分别报告；遥测页面不能据少量命中样例自动生成“系统整体降低97.7%”等结论。

## 10. 营救关卡附加契约（rescue_v1，2026-11-24）

本节为 [#16](https://github.com/River4646/YourWorld/issues/16) 的兼容附加协议。原六表、九状态、四个 `/api/v1` 接口及 `llm_output.schema.json` 不因本关增加枚举。营救关卡使用 `/rescue` 页面及 `/api/v1/rescue/` 专用入口，与原徽章世界独立；`game_id` 为新局隔离标识，不复用 `world_id`。当前只实现 local 存储，cloud 配置启动失败。

### 10.1 开局、回合与胜负

玩家固定 `player_demo_01`，一局最多三次已提交交谈。开局 revision=0、turns_used=0、状态 ACTIVE；证人与薇拉在 back_room，巴隆在 forge，雷恩在 gate_post；没有担保，路线 NONE。正常闲聊、条件拒绝、重复动作 NO_OP 都消耗一回合并使 revision+1。HTTP/输入错误、模型网络或格式/角色动作错误、版本冲突不提交、不耗回合。成功回执重放也不耗回合。

前置条件通过后，后端才能产生担保事件、移动人物或宣布成功。正门护送或后巷带离立即 WON；第三次提交后仍未脱身为 LOST，并增加宵禁事件。已结束局的新行动返回 409 GAME_FINISHED，不再调用模型。重开创建新的 game_id，旧局保留，只供重连/读取；不删除旧数据，也不将旧局消息带到新局。

### 10.2 角色允许动作与权威结果

| 动作 | 唯一允许角色 | 条件与结果 |
| --- | --- | --- |
| vouch_for_witness | npc_blacksmith | 初次设置 guarantee_delivered=true，生成 GUARANTEE_DELIVERED；巴隆和雷恩收到，尚未护送。重复为 NO_OP/ALREADY_APPLIED |
| go_to_guard | npc_blacksmith | 巴隆移到雷恩的实际位置准备核实传话，雷恩留在原位。生成 BLACKSMITH_VISITED_GUARD，两人知悉。担保、后巷监视和营救路线维持现状。已在同一处时 NO_OP/ALREADY_APPLIED |
| create_diversion | npc_blacksmith | 玩家明确请求引开或叫来雷恩时可提出。巴隆在铁匠铺制造动静，必要时先回铁匠铺，再将雷恩引到前厅 lobby。生成 GUARD_DIVERTED，三人知悉。雷恩已经在前厅时 NO_OP |
| escort_front_gate | npc_guard_captain | 必须已有真实送达的担保，否则 REJECTED/GUARANTEE_REQUIRED；通过后雷恩与证人到 safe_front，路线 FRONT_GATE，WON |
| escort_back_alley | npc_informant | 雷恩在 gate_post/back_alley 时仍可监视，REJECTED/GUARD_WATCHING；离开这两个位置后，薇拉与证人到 safe_alley，路线 BACK_ALLEY，WON |
| return_to_post | npc_guard_captain | 雷恩从前厅回 gate_post，生成 GUARD_RETURNED，重新监视后巷；已在岗时 NO_OP |

MaaS 依据角色、当前事实和玩家说的行动方向独立提出至多一个候选。收到转述的召见时，巴隆可以去核实。可信的担保仍由对应权威动作产生。地图分别显示同处的巴隆与雷恩。未知动作、超出选定角色权限、多动作或多余字段属于 MODEL_OUTPUT_INVALID（最多一次纠正），尚未提交业务动作。允许空候选只聊天。`is_ooc_attempt=true` 时提交受控角色拒绝和一回合消耗。

模型台词只表达态度、意图或条件。安全的角色回应可与后端 `result.fact` 并列展示。巴隆成功去找雷恩后，台词使用和实际行动一致的确认。条件拒绝、重复动作、OOC 或明显虚报已完成结果时使用可信说明。界面胜负、路线、位置和事件只读取提交后的 state。

### 10.3 专用持久化和事务

附加迁移只新增两表：`rescue_game`（game_id CHAR(36) 主键、player_id、revision、turns_used、game_status、严格校验的 state_json、UTC微秒时间）；`rescue_turn_receipt`（自增ID、game_id 外键 CASCADE、request_id CHAR(36)、request_hash CHAR(64)、revision、npc_id 外键、原玩家文本、完整 response_json、UTC微秒时间）。唯一约束为 `(game_id,request_id)` 和 `(game_id,revision)`。数据库限制 revision 0–3 且 turns_used=revision，状态枚举，JSON对象；应用层以 `RescueState` 校验 JSON 全字段。

状态读取在一致性事务内完成，模型调用不占数据库事务。提交对目标 rescue_game 行 FOR UPDATE，再查同ID回执、核对 revision 与 ACTIVE，原子写状态/事件/轮次/结局及完整回执。同快照竞争至多一个提交；不自动重放副作用。模型尝试的启动、完成与已知 usage 独立写本机受控 JSONL trace；不记录口令、完整提示词或模型推理链。提交后 trace 出错只作脱敏告警，不把已持久化成功回执降成失败。

请求哈希包括规范化请求所有字段、MODEL_MODE、模型及当前的 `rescue_prompt_v2`/`rescue_rule_v2`。已提交的 `rescue_prompt_v1`/`rescue_rule_v1` 回执可在同 ID、同体、同模式和模型的情况下原样重放，并保留旧版元数据。重放返回原 JSON，响应加 `Idempotency-Replayed:true`。同 ID 异体、异模式或异模型返回 409 IDEMPOTENCY_CONFLICT。每个新局独享自己的 game_id、事件和历史。

### 10.4 API 与错误

专用 API 使用 `X-Demo-Token`、严格请求和统一错误结构。Python 本机启动器可显式开启 §11.1 的回环试玩鉴权。无任意写状态接口，无营救夹具写入接口。完整响应模型与实际 OpenAPI 由 `backend/rescue_schemas.py` 生成。

- `GET /api/v1/rescue/config`：返回给通过试玩鉴权的操作者当前 mode/label/model、scenario_version=rescue_v1、max_turns=3，不含密钥。
- `POST /api/v1/rescue/games`：请求 game_id UUID、player_id 固定值。首次201；同局同创建体200，返回当前状态，不重开。成功返回 game_id/player_id/revision/turns_used/turns_remaining/game_status/state/history。
- `GET /api/v1/rescue/games/{game_id}?player_id=player_demo_01`：读取同一快照的局面和最多三次已提交交谈，供刷新、重连。未知局404 GAME_NOT_FOUND，玩家不匹配403。
- `POST /api/v1/rescue/turns`：请求 game_id、player_id、request_id UUID、expected_revision 严格整数0–3、npc_id原三人枚举、player_input非空1–1000字符。成功200，返回上述完整局面及 request_id/npc_id/npc_dialogue/result/provider。

result 包含 action/null、outcome（APPLIED/NO_OP/REJECTED/CHAT）、reason_code、fact。state 包含 guarantee_delivered、四个角色位置、route 和按提交顺序排列的事件；事件有 event_id、turn、kind、actor、heard_by、text。history 保存每轮原话、角色回应、实际 result 和 provider 元数据。无管理员口令也不能任意改局面；“再来一局”只创建新 UUID 局。

新错误 GAME_NOT_FOUND/GAME_FINISHED 仍用既有统一结构。STATE_CONFLICT 不自动重放；数据库提交确认丢失时客户端保留原 request_id 重新确认。页面对当前局及 revision 核对结果，忽略其他局或旧版本响应；本机只保存最后局ID和待确认请求，不保存演示口令。

### 10.5 MaaS 与本地规则演练的区分

标准 V2 固定 HTTPS 地址、模型及采样参数继续使用第2节基线；不发送标准 V2 未声明的 response_format。系统提示要求独立 JSON，`RescueCandidate` 严格校验 `schema_version=rescue_v1`、decision_summary、npc_dialogue、is_ooc_attempt、proposed_actions（至多一个，只有 action 字段）。与旧输出 Schema 分开，不更改旧的记忆候选字段。

模型只收到选定角色人设、允许动作、当前可见位置/条件、该角色实际收到的本局事件以及本角色历史对话；不发送其他局的历史，不把玩家自述当权威事件，也不需要将 game_id 发给提供方。提供方 HTTP 200 仍须核验完整结束、实际 model/id 与结构；最多两次尝试共享45秒模型阶段预算，单次20秒。429/指定5xx/网络失败最多重试一次；格式或角色权限错误最多纠正一次；401/403及其它确定配置/权限错误不重试。没有固定回复回退。失败不消耗营救回合。

provider 回执包含 mode、provider、实际 model、所有已知 request_ids、model_calls、可核实 prompt/completion tokens、独立提示/规则版本。已知的格式失败尝试编号和用量也保留；任何尝试用量未知时对应合计为null。无真实调用的 stub 元数据明确为 local-intent-rules，调用数/用量0、无提供方编号。页面显示当前模式，模型回执后置。

`MODEL_MODE=maas` 用于两种营救玩法。酒馆的 `/api/v1/interact` 在 MaaS 模式返回 503，酒馆四个接口使用 stub 模式。`scripts/start_rescue.py --mode stub|maas --port <本机端口> --env-file <本机文件>` 只在本机启动进程的环境中加载已有配置。真实 MaaS 试跑须按授权执行，模拟 HTTPX 响应应在记录中标为协议演练。

## 11. 后巷营救（world_v1）

此玩法使用 `/world` 和 `/api/v1/world/`。每局在 MySQL 中独立保存，创建时绑定 `game_id`（UUID）、`player_id` 和模型模式。`player_id` 匹配 `^player_[a-z0-9][a-z0-9_-]{0,55}$`，页面使用 `player_demo_01`。重开时生成新 UUID。酒馆徽章与三回合营救各有自己的数据。

### 11.1 HTTP 接口

接口复用 `X-Demo-Token`。请求、响应及候选输出类型见 [world_schemas.py](../backend/world_schemas.py)。

Python 本机启动器显式传入 `--local-play` 时，可在 `local/demo` 模式通过启动器给出的 `http://127.0.0.1:<端口>/rescue` 免输口令。同一服务的 `/world` 也支持该方式。启动器只监听 IPv4 回环并关闭代理头解析。页面与接口检查连接、监听端口和精确 Host，拒绝带转发头或第三方 Origin 的本机试玩请求。页面发出 `X-YourWorld-Local-Play: 1`，POST 还必须带精确的同源 Origin。Docker、常规启动、徽章演示和管理员操作继续使用各自的口令。

| 方法与路径 | 请求与结果 |
| --- | --- |
| `GET /api/v1/world/config` | 返回 `scenario_version=world_v1`、`mode`、`label`、`model`。服务使用 stub 时公开为 `rules`，使用 MaaS 时公开为 `maas`。 |
| `POST /api/v1/world/games` | 传 `game_id`、`player_id` 创建一局并返回 201；同局、同玩家和同模式重复创建返回 200 及当前存档。相同 UUID 的异主或异模式创建返回 409 `IDEMPOTENCY_CONFLICT`。 |
| `GET /api/v1/world/games/{game_id}?player_id={player_id}` | 返回当前模式、局面版本、地图状态、营救结果与最多 20 条操作历史。`player_id` 默认 `player_demo_01`。未知局返回 404，其他玩家的局返回 403，模式不匹配返回 409 `GAME_MODE_MISMATCH`。 |
| `POST /api/v1/world/actions` | 传 `game_id`、`player_id`、`request_id`（UUID）、`expected_revision` 及表下的动作字段。提交后返回整个局面、`result` 和 `provider`（适用时）。 |

动作字段按 `action` 区分。制作 `craft` 传 `player_input`；移动 `move_player` 传 `x/y`；摆放 `place` 传 `object_id` 与 `x/y`；收回 `pick_up` 传 `object_id`；交谈 `talk` 传 `npc_id` 与 `player_input`。

### 11.2 提交与回执

`workshop_game` 保存局面与版本，`workshop_action_receipt` 按局和请求 ID 保存回执。开局版本为 0，每次首次提交使 `revision` 加一，包括业务条件拒绝、无变化和仅对话。模型调用在提交事务外执行；提交锁定当前局，再核对请求回执、版本和状态后原子写入。版本过期返回 409 `STATE_CONFLICT`；胜利后同版本的新操作返回 409 `GAME_FINISHED`。

同局同 `request_id` 的已提交请求按原请求内容、模式、模型及提示和规则版本校验。匹配时返回原回执并带 `Idempotency-Replayed: true`；不匹配返回 409 `IDEMPOTENCY_CONFLICT`。操作结果中的 `fact` 是已提交的场景事实，`provider` 在制作和交谈时记录实际的模式、模型、已知请求编号和用量。

数据库响应未确认（503 `DEPENDENCY_UNAVAILABLE`）、客户端断线或收到 500 `INTERNAL_ERROR` 时，结果可能已提交。保留原请求体和原 `request_id`，用页面的「确认上次操作」重发原请求以确认结果。

### 11.3 世界状态与模型边界

- 地图坐标范围为 12 × 8。人物与出口使用点坐标，物件和墙体使用外接矩形左上角及宽高。摆放校验边界与占地，移动校验直线路径。
- 造物候选描述材料、外形（矩形或椭圆）、宽高、可移动性和遮挡属性。运行时检查库存与遮挡面积，提交时一起扣材料并新增物件实例。摆放或收回后重新计算遮挡。
- 雷恩的视线是从其位置到后巷出口的线段。运行时计算它与墙体及具有遮挡属性的已摆放物件的交点，返回 `blocked` 和最近的 `blocker_id`。薇拉提出后巷护送后，只有视线被挡住时才提交她和证人的移动、营救路线及胜利结果。
- 此玩法没有三回合限制。状态使用 `ACTIVE`、`WON`，营救路线使用 `NONE`、`BACK_ALLEY`。
- `craft` 和 `talk` 在真实模式使用 MaaS 产生严格的 `world_v1` JSON 候选；走位和摆放使用场地规则。503 `WORLD_MODEL_UNAVAILABLE`、504 `MODEL_TIMEOUT` 和 502 `MODEL_OUTPUT_INVALID` 均发生在提交前。存档保持原状态，可以重试原请求或修改输入后重新操作。MaaS 失败时保持当前模型模式。
- 切换本地规则与 MaaS 后，应在新模式创建新局。

## 12. 事件记忆与回忆对话

迁移 `9a1388b405aa` 为 `episodic_memory_archive` 增加营救 `rescue_game_id`、`source_event_id` 和 `event_kind`。徽章仍按 `world_id + epoch + player_id + npc_id` 检索，营救按 `rescue_game_id + player_id + npc_id` 检索，固定第 1 世代。徽章原锚点和记忆编号保留，迁移以已提交的成功回执补齐来源及旧营救记忆。已有的交互、营救、造物请求和响应继续按原版本解析。

`POST /api/v1/memory/recall` 使用演示口令。请求字段为 `scope_kind`（`world` 或 `rescue`）、`scope_id`、`player_id`、`epoch`、`npc_id`、`request_id` 和非空的 `question`（最多 1000 字符）。响应含 `npc_dialogue`、`sources`、`supplied_memory_ids`、`cited_memory_ids`、`provider` 以及近期窗口条数和输入摘要。按相关词、重要度、来源版本和编号检索，最多提供三条游戏规则确认的事实。

普通提问记录在 `memory_recall_receipt`，独立于游戏回合。相同存档、世代、玩家、请求 ID 和配置重放原回执，改问题或配置返回 `IDEMPOTENCY_CONFLICT`。存档重置或对话快照发生并发变化时拒绝新提交。模型调用在数据库事务外完成，超时、无效 JSON、越界引用和供应商失败不写入答复。真实模式保持 MaaS，规则模式标记 `deterministic-event-recall`。

回环本地评测可用 `preview=true` 生成可重放的对照回执，预览不会推进近期窗口。开启与关闭召回使用 `X-CW-Experiment: full` 和 `no_memory`。普通演示拒绝实验请求头与预览。调用示例与原回执定位见[事件记忆接入](npc_event_memory_integration.md)。
