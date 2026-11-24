# YourWorld Windows 试玩启动验收（Issue #18）

本次交付把现有营救关卡包装成 Windows 下载 ZIP 后可启动的独立 Docker 项目。默认入口是真实 MaaS，另有明确的不计费规则入口；没有修改营救玩法、旧 API、模型提示词、依赖锁或原有迁移。关联 [Issue #18](https://github.com/River4646/YourWorld/issues/18)。

## 版本与可复核记录

- 实际冷启动 ZIP 的程序版本：`2f7d49b`，起点为已审阅 PR #17 的 `74e666492799784d552df80a190b522fa2622b94`。
- 本次验收脚本版本：`24200e33612c2f989788c025d8898e4323c28d6b`。它仅增加容器检查脚本和收窄已验路径表述；与 ZIP 的启动器、Compose、Dockerfile 和应用代码一致。
- [源码、锁文件和实际 ZIP 的 SHA-256](source_manifest.json)。镜像为 `sha256:af0f27e9e500a6db26480e169ae2030bdcc9dcc317d6e8d0d11cbc81b3280c3b`，容器用户 `10001:10001`。
- [启动器 10 项检查](launcher_checks.json)、[实际容器 6 项检查及原始请求/回执](container_acceptance.json)、[原生批处理入口与占用端口检查](batch_entry_and_port.json)、[一次真实容器 MaaS 回合](real_container_maas.json)、[自动打开页面记录](browser_launch.json)。

## 实际执行

在当前 Windows 机器上，从程序提交导出新的 ZIP，再解压到全新、带空格的 `Fresh Windows ZIP Test` 目录。目录初始没有 `.env`、`.env.playtest` 或 `.venv`；启动入口只调用系统 Windows PowerShell 5.1 和 Docker，不调用主机 Python。验收准备时用开发机已有 Python 做归档/记录，不是队友启动依赖。

实际冷启动下载官方 Python 基础镜像、按现有锁文件构建、安装依赖并通过 `pip check`，再创建独立数据库和运行卷、自动执行 Alembic。启动完成时 MySQL、Redis、Web 均为 healthy。运行版本为 Python 3.12.10、MySQL 8.0.46、Redis 7.4.12，迁移到 `b9b7c3fbd112`。非 root Web 能写挂载的 `/app/.cache`。构建上下文约 148 KB；故意放入 backend 的无敏 `.env`/ZIP canary 未进入镜像，镜像内未找到 `.env`、Word、ZIP 或虚拟环境。

实际使用 Windows PowerShell **5.1.26100.9818** 运行检查。下表区分实际动作和模拟错误分支，未把它们合并计作真实环境故障实验。

| 检查 | 结果与边界 |
| --- | --- |
| 冷启动、迁移、健康、创建空白局并提交一轮 | 通过；规则模式，实际 HTTP 回执 revision=1、担保落库、model_calls=0。 |
| 中文请求和回执 | 通过；用 RawContentStream 显式 UTF-8 解码，断言保存的 player_input 与输入逐字相等。没有改 API。 |
| 第二次启动 | 通过；同一局完整快照和 `.env.playtest` 文件摘要不变。 |
| 停止后重开 | 通过；仅 stop，三个独立卷仍在，同一局完整快照不变。 |
| 默认真实模式缺 Key | 实际拒绝；既有配置字节不变，未降级、未调用模型。新目录缺 Key 也在生成配置前拒绝。 |
| MaaS 配置校验 | 一次性容器用合成值验证模式可加载、空值拒绝；零模型请求，不等于权限认证。 |
| Windows `.cmd` 与空格路径 | 实际原生 cmd 执行 Rules 入口 exit=0；没有主机 Python。最初验收驱动的引号拼接曾失败，修正驱动后执行通过，未改产品入口。 |
| 8094 已占用 | 第二个全新 ZIP 实际拒绝，不替换现有监听、不创建该目录的服务。 |
| 自动打开浏览器 | 实际不传 NoBrowser，启动 exit=0；浏览器出现 `127.0.0.1:8094/rescue`，标题和营救入口可见，见截图。 |
| Docker 未安装、引擎未起、远程上下文等 | 启动器检查覆盖模拟分支、精确本机 named-pipe 白名单和有限等待；未停止正在使用的 Docker 引擎来制造故障。 |
| 原有环境 | 原 MySQL/Redis 容器身份及数据卷前后相同；8091、8092、8093 均 HTTP 200。主目录 Word、报名 ZIP 与 `.env` 未改。 |

容器检查脚本的复跑入口（只针对该解压目录，规则模式，不发真实请求）：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\check_playtest_launcher.ps1 -OutputPath <记录路径>
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\check_playtest_container.ps1 -Checkout "<已启动的独立ZIP目录>" -OutputPath <记录路径> -ApplicationCommit 2f7d49b
```

`ExecutionPolicy` 只作用于该进程，不修改持久系统策略，也不处理组织强制策略。容器脚本会在被测独立项目做停止/重开，勿把 Checkout 指向其他正在演示的目录。

## 唯一一次真实容器请求

按队长授权，验收驱动只在内存读取主目录现有 MaaS Key，经进程环境传入 `docker compose run --rm --no-deps -e MAAS_API_KEY --entrypoint python web ...` 的一次性容器。没有把 Key 写入试玩配置、镜像或任何记录；容器结束即删除。永久 Web 仍是规则模式和无敏占位值，队友 `.env.playtest` 的 Key 仍空。

该容器用真实 HTTPX transport 发送虚构的一句担保请求，并走现有 engine + service 的事务路径；transport 在第二次发送前硬性拒绝，实际物理请求 **1 次**。成功落库 revision=1，动作 `vouch_for_witness`、结果 `APPLIED`。这验证了容器到固定华为云标准 V2 端点的实际联网、权限与回执，不是把合成配置检查当真实调用，也不是这台常驻规则实例的 UI 请求。

- model：`deepseek-v4.1-flash-1017`
- provider request id：`17af699247414e0da8876edd38fe7fde`
- usage：prompt 730、completion 146 tokens；不推算费用。
- 原始角色台词把担保描述为尚未递送，而本轮权威事件已提交为递送；记录完整保留这一措辞与提交时序的不一致。地图、担保条件和结局以服务端事件为准，本包装任务未修改既有玩法机制。

## 队友和队长使用

队友使用 [本任务分支 ZIP](https://github.com/River4646/YourWorld/archive/refs/heads/codex/issue-18-rescue-launcher.zip)，按 [PLAYTEST.md](../../../../PLAYTEST.md) 双击启动。默认需要自己已开通模型的 Key；不计费先选 `Start-YourWorld-Rules.cmd`。Windows 只要求 Docker Desktop 的 Linux containers 和联网构建条件，不要求安装 Python。

验收时独立试玩在 **http://127.0.0.1:8094/rescue** 以规则模式运行。验收结束仅停止测试实例 `ywplay_f1a1960659fe`，三个独立卷和证据保留，释放默认 8094 供队长的新目录启动；8091–8093 再次核对均 HTTP 200。本站演示口令由本机该解压目录 `.env.playtest` 的 `YW_DEMO_ACCESS_TOKEN` 提供，不在证据中公布。再次用该目录 Rules 入口可继续；改用真实入口需该目录操作者自己的 Key。

![实际自动打开的营救页，口令框为空](auto_opened_rescue.png)

## 尚未验证

异地队友机器的独立验收、中文目录、物理鼠标双击、交互式隐藏输入的人工作业、企业策略环境、Docker 许可/登录提示、冷引擎自动启动的实际故障现场未测。真实模式已在一次性容器发一轮；未把队长 Key 留在常驻容器做重复调用。本次没有公网部署、云端 Skills 或新的 CodeArts 使用记录。
