# 本地开发环境配置与接续步骤

第 2、4 节用于 Windows 源码开发，第 1、7 节保存早期环境和本机存储核验。只需试玩时可使用 [Windows 双击试玩](../PLAYTEST.md)。

当前初赛接入设计见[记忆库开发交接](npc_event_memory.md)。

## 1. 2026-11-09 的配置记录

| 项目 | 已核实结果 |
| --- | --- |
| Git | 2.52.0.windows.1；本地 main 分支已连接 `https://github.com/River4646/YourWorld.git` |
| Python | 已另行安装 3.12.10，保留原来的 3.14 |
| 项目独立环境 | `.venv` 已创建，pip 可用 |
| Python 依赖 | 已按 requirements.in 安装，requirements.txt 已记录精确版本；pip check 通过 |
| 框架验证 | FastAPI 本地 HTTP 请求检查通过；这是环境检查，不是项目接口已实现 |
| WSL | 已安装 3.0.3；Windows 系统组件提示待重启 |
| Docker Desktop | 已安装 4.98.0；Docker CLI 29.9.2、Compose v5.6.1 可用 |
| 容器配置 | docker compose config --quiet 通过；尚未完成数据库启动与连通验证 |
| 本地配置 | .env 已生成独立随机口令；Git 忽略检查通过，不输出口令 |
| 码道 | 原有 CodeArts Agent 26.9.902；已写入项目 Python 解释器配置，窗口自动操作被工具权限拦截，尚未验证登录与界面内选择 |
| 真实模型 | MAAS_API_KEY 留空，当前 MODEL_MODE=stub；真实云调用待账号配置 |

系统提示重启后才能启用虚拟化运行组件。重启由操作者在保存工作后执行，本次没有自动重启。

## 2. 启动开发服务

1. 打开 Docker Desktop，等待引擎启动。如果仍提示系统组件或 WSL 错误，保留提示原文后继续排查。
2. 在项目目录运行下列命令，只启动本地 MySQL/Redis 并验证连接：

```powershell
.\.venv\Scripts\python.exe scripts\start_local.py
```

脚本会检查 Docker Engine、验证 Compose 配置、等待两个数据库健康，再进行 MySQL SELECT 和 Redis PING。完成后执行迁移并启动应用：

```powershell
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe scripts\start_rescue.py --mode stub
```

本机开发服务默认使用端口 `8092`。默认试玩地址为 [三回合营救](http://127.0.0.1:8092/rescue)，也可从同一服务进入[自由造物](http://127.0.0.1:8092/world)和[酒馆徽章](http://127.0.0.1:8092/)。演示口令存于本机 `.env` 的 `DEMO_ACCESS_TOKEN`。使用已配置的 MaaS Key 时，可在营救玩法上选 `--mode maas`。

个人试玩可给 Python 启动命令加上 `--local-play`，用窗口给出的 `http://127.0.0.1:<端口>/rescue` 直接开局或读回上一次营救。相同地址的 `/world` 也支持本机免口令。常规启动、酒馆徽章和 Docker 试玩包使用各自的演示口令。

只检查 Python 与依赖时运行：

```powershell
.\.venv\Scripts\python.exe scripts\check_env.py
```

数据库启动后单独检查服务时运行：

```powershell
.\.venv\Scripts\python.exe scripts\check_env.py --services
```

默认数据库只绑定本机地址：MySQL 为 `127.0.0.1:13306`，Redis 为 `127.0.0.1:16379`。第 7 节记录原开发电脑的本机端口例外。连接配置保存在本地 `.env`，不要复制进截图或提交仓库。开发环境使用 Docker 命名卷保存数据；普通启动和停止不会主动删除这些卷。

## 3. 码道打开项目

在码道中打开 `C:\Files\programs\huaweiICT`。项目已包含 `.vscode/settings.json`，默认解释器指向 `.venv\Scripts\python.exe`。

实际打开后，确认 Python 支持已启用，解释器显示 Python 3.12 的项目环境。账号登录由操作者完成。配置文件已写入不等于已核验界面与账号状态。

## 4. 在另一台 Windows 电脑复现

先从 [团队仓库](https://github.com/River4646/YourWorld) 获取项目；成员和分支约定见 [仓库协作约定](team_collaboration.md)。

安装 Git、码道、Python 3.12、WSL 与 Docker Desktop；系统要求重启时先保存工作并重启。使用官方安装源，下载与安装可由 AI 协助执行，管理员确认和账号登录由操作者处理。

取到同一份项目后，在项目根目录执行：

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe scripts\bootstrap_env.py
.\.venv\Scripts\python.exe scripts\check_env.py
.\.venv\Scripts\python.exe scripts\start_local.py
```

如果已有 `.venv`，先确认版本是 3.12，不覆盖其他版本环境。bootstrap_env.py 只在 .env 不存在时生成随机口令，重复执行保留已有配置。直接调用环境内的 python.exe，无需修改 PowerShell 执行策略。

Python 安装管理器在当前电脑安装时遇到网络错误，因此实际采用官方 Python 3.12 安装包。新电脑可以通过已验证的 Windows 软件源安装 `Python.Python.3.12`；安装后重新打开终端再验证版本。

## 5. 已加入项目的环境文件

- requirements.in：直接依赖范围；requirements.txt：此次解析的精确依赖。
- .env.example：无真实凭证的配置模板；.env：仅当前电脑使用的实际配置。
- docker-compose.yml：MySQL 与 Redis 容器、健康检查和本地端口。
- scripts/bootstrap_env.py：生成独立本地口令。
- scripts/start_local.py：启动数据库并调用连通检查。
- scripts/check_env.py：检查 Python、依赖及可选的数据库连接。
- .vscode/settings.json：项目解释器入口。
- .gitignore：排除口令、虚拟环境、下载缓存与运行输出。

## 6. 官方依据

- [Python Windows 安装与多版本管理](https://docs.python.org/3/using/windows.html)
- [Python 3.12.10 官方安装包](https://www.python.org/downloads/release/python-31210/)
- [Docker Desktop Windows 安装](https://docs.docker.com/desktop/setup/install/windows-install/)
- [Microsoft WSL 命令与安装选项](https://learn.microsoft.com/en-us/windows/wsl/basic-commands)

实际数据库镜像版本和摘要应在首次成功启动后补充记录。当前 mysql:8.0 与 redis:7.4 是开发启动标签，不能据此声称已经锁定运行镜像摘要或测得云端性能。

## 7. 2026-11-21 本机存储核验

在本机原项目上，Python 3.12.10 的应用账号查询 MySQL 8.0.46 得到 1，Redis 7.4.12 的 PING 成功。连续运行两次启动脚本后，运行容器及所挂载的命名卷一致。镜像摘要、原环境失败结果、独立新卷复验和最终端口见[脱敏核验记录](evidence/20261121/local_storage.json)。

本机 Windows 保留了 13287–13386 端口段。仅此机器在 Git 忽略的 .env 中将 MYSQL_PORT 和 DATABASE_URL 的回环端口同时设为 23306，Redis 仍使用 16379。其他机器可继续使用原默认端口。MySQL 初始化使用镜像原有流程，健康检查通过应用账户连接已配置的数据库并执行 SELECT 1。

原 MySQL 卷 chronoweaver_mysql_data 在首次初始化应用账号时中断，保留供排查。本机 .env 的 MYSQL_DATA_VOLUME 选用新卷 chronoweaver_mysql_data_issue10_20261121。Redis 继续使用原卷。未指定这项配置时，Compose 按原有项目名选择 MySQL 卷。若确需回切，先停止本项目的 MySQL 容器，再删除仅本机 .env 的 MYSQL_DATA_VOLUME 一行，保留可用端口，用同一份修复后的 Compose 配置运行启动脚本并重验账号。恢复该行可切回新卷。切换仅改变挂载，两个卷中的数据各自独立，旧卷的应用账号仍需单独处理。

分支验收时显式指定了该分支的 Compose 文件和原项目配置。修复合入 main 后，在原项目目录按第 2 节命令复验。Compose 可能提示旧卷与当前选择的卷名不同并保留旧卷，可维持原状。
