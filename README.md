# YourWorld

YourWorld 面向中小游戏开发团队，初赛目标是提供可接入的 NPC 事件记忆库。游戏记录谁经历过或获知了某件事，NPC 在后续对话中按权限回忆，开发者可以追查回答的来源。酒馆用于演示接入与验证。

[初赛产品范围](chronoweaver_ai.md) · [代码改造与接入设计](docs/npc_event_memory.md) · [初赛验收](docs/acceptance_checklist.md)

当前任务、负责人和进度统一记录在 [GitHub Issues](https://github.com/River4646/YourWorld/issues)。功能完成情况以对应版本和验收证据为准，不把设计或模拟回复作为已完成成果。

## 从哪里开始

| 你要做什么 | 入口 |
| --- | --- |
| 让任一成员的 AI 开始工作 | 先读 [AGENTS.md](AGENTS.md)，再读实际分配的 [Issue](https://github.com/River4646/YourWorld/issues) |
| 开启总负责人 AI 协调任务和验收 | [完整启动提示词](docs/project_lead_ai_prompt.md) |
| 了解项目目标、演示故事与分工 | [项目主文档](chronoweaver_ai.md) |
| 让文档队友的AI接手 | [成员B的AI协作说明](docs/team_b_ai_handoff.md) |
| 核对初稿及整理新证据 | [原稿提交记录 #2](https://github.com/River4646/YourWorld/issues/2)、[材料与独立验收 #11](https://github.com/River4646/YourWorld/issues/11) |
| 配置开发环境和启动本地数据库 | [环境配置说明](docs/development_setup.md) |
| 确认仓库成员、分支和交接流程 | [仓库协作约定](docs/team_collaboration.md) |
| 实现接口、规则与数据模型 | [技术契约](docs/technical_contract.md)、[模型输出Schema](docs/llm_output.schema.json) |
| 检查功能与量化效果 | [验收清单](docs/acceptance_checklist.md)、[评测规范](docs/benchmark_protocol.md) |
| 查阅规则来源与证据状态 | [来源与证据登记](docs/sources_and_evidence.md) |

开发从已验证的徽章转告出发，抽取公共事件写入，再接入营救成功事件，用真实 MaaS 验证跨窗口召回。[试玩代码基线与已有运行记录](https://github.com/River4646/YourWorld/pull/21)

## 获取项目

仓库为私有仓库，使用已授权的GitHub账号：

```bash
git clone https://github.com/River4646/YourWorld.git
cd YourWorld
```

`guo-yanying`（B，文档）和 `ImissFlysnow`（C，当前旁听）具有写入权限。guo 的首次分支/PR 流程已通过 [PR #1](https://github.com/River4646/YourWorld/pull/1) 验证；其他机器和业务环境分别按实际检查，不以成员列表代替联通检查。

## 本地环境

需要 Python 3.12、Git、码道及可运行Linux容器的Docker Desktop/Engine。Windows所需WSL组件安装后若提示重启，保存工作后重启。Python运行在项目独立环境中，MySQL/Redis按Compose配置运行。

在新的Windows项目目录中：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\bootstrap_env.py
.\.venv\Scripts\python.exe scripts\check_env.py
.\.venv\Scripts\python.exe scripts\start_local.py
```

macOS/Linux使用：

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/bootstrap_env.py
.venv/bin/python scripts/check_env.py
.venv/bin/python scripts/start_local.py
```

若已有虚拟环境，先确认其为Python 3.12，不覆盖其他项目环境。启动脚本会检查Docker Engine、启动MySQL和Redis、等待健康状态并验证连接；这里的启动步骤仅用于本地存储。酒馆业务原型的独立启动说明见[试玩版指南](https://github.com/River4646/YourWorld/blob/b799461af46be99eefc86412c21a040ee26045f4/PLAYTEST.md)。

默认只绑定本机端口：MySQL `13306`，Redis `16379`。每台电脑自行运行bootstrap脚本生成 `.env`；已有配置会保留。真实MaaS密钥尚未配置时，模式为 `MODEL_MODE=stub`。

## 协作

- A（River4646）负责主程序、公共契约、迁移、依赖与集成。
- B（guo-yanying）按实际 Issue 负责材料、独立接入验收和已分配的辅助程序。
- C（ImissFlysnow）当前旁听，考研后再分配独立任务。
- 以 Issue 为任务入口，从最新 main 建 `codex/issue-<编号>-<短名>` 分支，提 PR 由 A 审阅合并；main 验收后关闭任务。流程见 [协作约定](docs/team_collaboration.md)。
- 提交明确的任务文件；`.env`、`.venv`、安装缓存、运行输出和生成的资料包已排除。

华为云码道、Skills、云端部署和异地复现由[云端交付任务 #22](https://github.com/River4646/YourWorld/issues/22)跟进；按实际工具、版本与环境保存证据。
