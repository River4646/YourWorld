# YourWorld

YourWorld 面向中小游戏开发团队，初赛目标是提供可接入的 NPC 事件记忆库。酒馆用可玩的剧情展示游戏如何判定事件、记录谁知道什么，以及如何验证 NPC 回忆的依据。

[初赛产品范围](chronoweaver_ai.md) · [事件记忆接入示例](docs/npc_event_memory_integration.md) · [验收清单](docs/acceptance_checklist.md)

## 本地试玩

Windows 队友可下载[对话营救试玩分支 ZIP](https://github.com/River4646/YourWorld/archive/refs/heads/codex/issue-25-rescue-default.zip)。解压后双击 `Start-YourWorld-Rules.cmd` 进入本地规则模式。要体验华为云 MaaS，双击 `Start-YourWorld.cmd` 并按提示输入自己的 MaaS Key。两种入口都需 Docker Desktop，默认打开 [《宵禁前救出证人》](http://127.0.0.1:8094/rescue)。具体步骤见 [Windows 双击试玩](PLAYTEST.md)。

| 玩法 | 页面 | 内容 |
| --- | --- | --- |
| 宵禁前救出证人（默认） | `/rescue` | 在三次交谈内争取担保、调开守卫或请角色护送。地图和事件记录显示已提交的结果。 |
| 自由造物 | `/world` | 描述并制作物件，在地图上摆放以改变卫兵视线，再请薇拉带证人离开。 |
| 酒馆徽章 | `/` | 在本地规则模式向巴隆出示徽章，观察八折交易和雷恩收到的转告。可对照无徽章情形。 |

[酒馆规则验收](docs/evidence/20261123/酒馆验收说明.md)、[三回合营救验收](docs/evidence/20261124/营救关卡验收说明.md)和 [Windows 启动验收](docs/evidence/20261124/playtest/Windows试玩启动验收.md)各自记录对应版本和环境。后巷营救见 [MaaS 实测记录](docs/evidence/20261129/world/maas.json)、[浏览器与启动器验收](docs/evidence/20261129/world/ui-browser-and-launcher.md)及 [Issue #20](https://github.com/River4646/YourWorld/issues/20)。

## 开发环境

私有仓库需要使用已授权的 GitHub 账号。

```bash
git clone https://github.com/River4646/YourWorld.git
cd YourWorld
```

直接开发需要 Python 3.12 和可运行 Linux 容器的 Docker。Windows 开发机场景见 [环境配置说明](docs/development_setup.md)。macOS/Linux 可在项目根目录运行：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/bootstrap_env.py
.venv/bin/python scripts/start_local.py
.venv/bin/python -m alembic upgrade head
.venv/bin/python scripts/start_rescue.py --mode stub
```

`start_local.py` 启动并检查 MySQL、Redis，后两条命令执行迁移和启动应用。打开 [本机对话营救](http://127.0.0.1:8092/rescue)，使用本机 `.env` 的 `DEMO_ACCESS_TOKEN`。个人试玩可在启动命令加 `--local-play`，用输出的精确回环地址直接进入。

## 文档入口

| 要做的事 | 入口 |
| --- | --- |
| 领取任务或交接 | [AI 协作入口](AGENTS.md)、[任务与进度](https://github.com/River4646/YourWorld/issues)、[分支和验收约定](docs/team_collaboration.md) |
| 协调任务和验收 | [总负责人 AI 提示词](docs/project_lead_ai_prompt.md) |
| 了解产品和选型 | [项目说明](chronoweaver_ai.md) |
| 核对 API、数据和业务规则 | [技术契约](docs/technical_contract.md)、[酒馆模型输出 Schema](docs/llm_output.schema.json) |
| 复核交付、指标和材料来源 | [验收清单](docs/acceptance_checklist.md)、[评测规范](docs/benchmark_protocol.md)、[来源与证据登记](docs/sources_and_evidence.md) |
| 成员 B 接手材料 | [成员 B 的 AI 协作说明](docs/team_b_ai_handoff.md)、[原模板填表说明](docs/documentation_assignment.md) |
