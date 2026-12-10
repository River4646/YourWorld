# YourWorld

YourWorld 结合 AI NPC 服务与可交互的二维世界运行时原型。玩家可以交谈、移动、制作和摆放物件，改变角色所处的世界。模型提出物件或剧情动作，运行时核验库存、空间和角色条件后提交结果。

## 本地试玩

Windows 队友可下载[后巷营救试玩分支 ZIP](https://github.com/River4646/YourWorld/archive/refs/heads/codex/issue-20-world-runtime.zip)。解压后双击 `Start-YourWorld-Rules.cmd` 进入本地规则模式。要体验华为云 MaaS，双击 `Start-YourWorld.cmd` 并按提示输入自己的 MaaS Key。两个入口均需 Docker Desktop，默认打开后巷营救，详见 [Windows 双击试玩](PLAYTEST.md)。

| 玩法 | 页面 | 内容 |
| --- | --- | --- |
| 酒馆徽章 | `/` | 在本地规则模式向巴隆出示徽章，观察八折交易和雷恩收到的转告。可对照无徽章情形。 |
| 宵禁前救出证人 | `/rescue` | 在三次交谈内设法营救证人。可选本地规则或 MaaS。 |
| 后巷营救 | `/world` | 描述并制作物件，在地图上摆放以改变卫兵视线，再请薇拉带证人离开。可选本地规则或 MaaS。 |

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

`start_local.py` 启动并检查 MySQL、Redis；迁移和应用由后两条命令启动。开发服务默认监听 `127.0.0.1:8092`，演示口令来自本机 `.env` 的 `DEMO_ACCESS_TOKEN`。

## 文档入口

| 要做的事 | 入口 |
| --- | --- |
| 领取任务或交接 | [AI 协作入口](AGENTS.md)、[任务与进度](https://github.com/River4646/YourWorld/issues)、[分支和验收约定](docs/team_collaboration.md) |
| 协调任务和验收 | [总负责人 AI 提示词](docs/project_lead_ai_prompt.md) |
| 了解产品和选型 | [项目说明](chronoweaver_ai.md) |
| 核对 API、数据和业务规则 | [技术契约](docs/technical_contract.md)、[酒馆模型输出 Schema](docs/llm_output.schema.json) |
| 复核交付、指标和材料来源 | [验收清单](docs/acceptance_checklist.md)、[评测规范](docs/benchmark_protocol.md)、[来源与证据登记](docs/sources_and_evidence.md) |
| 成员 B 接手材料 | [成员 B 的 AI 协作说明](docs/team_b_ai_handoff.md)、[原模板填表说明](docs/documentation_assignment.md) |
