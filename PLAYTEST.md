# Windows 队友试玩：下载后双击

[下载本试玩分支 ZIP](https://github.com/River4646/YourWorld/archive/refs/heads/codex/issue-18-rescue-launcher.zip)（私有仓库需用有权限的 GitHub 账号登录）。也可切到 `codex/issue-18-rescue-launcher` 分支。请下载整个仓库，不要只取三个启动文件。

首次只需要 **Windows 10/11、Docker Desktop 的 Linux containers 和可下载镜像/依赖的网络**。不用安装 Python，不用手动建数据库或运行迁移。真实模式需你自己的、已开通 `deepseek-v4.1-flash-1017` 的华为云 MaaS Key；它使用你的账号额度，不会替你开通或购买服务。

## 第一次

1. 解压 ZIP 到一个固定目录（已验证含空格的 Windows 路径），先正常打开 Docker Desktop，完成它要求的许可、登录或系统提示。
2. 双击 **`Start-YourWorld.cmd`**。按提示粘贴你自己的 MaaS Key，输入隐藏。空 Key 或取消会停止，不会改为固定回复。
3. 等待窗口显示“YourWorld 已就绪”。首次会拉镜像和构建依赖，可能等待数分钟；数据库、Python 和迁移全在容器内。
4. 浏览器自动打开 [本机营救页](http://127.0.0.1:8094/rescue)。把启动窗口显示的**本站演示口令**复制到页面，开始三回合营救。MaaS Key 不在页面中输入。

页面没自动打开时，直接访问窗口给出的地址；默认是 `http://127.0.0.1:8094/rescue`。这个地址只在你自己的电脑有效，不是队长电脑的页面，也不是公网链接。

## 以后重开、停止和不计费演练

- 以后仍双击 `Start-YourWorld.cmd`，沿用本机配置和已有局。已安装但未启动的 Docker Desktop 会通过官方命令尝试启动，并有限等待；仍有提示时先手动处理 Docker，再重试。
- 停止只双击 **`Stop-YourWorld.cmd`**，不会删除已有局或数据卷。不要自己执行清卷或 `down -v`。
- **不调用模型**：双击 **`Start-YourWorld-Rules.cmd`**。页面会清楚标为本地规则演练；首次不要求 Key。以后改回真实入口时，如果还没保存 Key，才会提示输入。
- 刷新后重新输入本站演示口令，点“连接 / 继续本局”可读回进度；“再来一局”创建新的独立局。

本机随机数据库/演示口令及自己的 Key 仅保存在 **`.env.playtest`**。它不在 Git 和 Docker 构建上下文中，不会覆盖 `.env`。不要把这个文件或含演示口令的启动窗口发给他人。不要复制队长的 `.env` 或 Key。想保留局面时，请保留目录和 Docker 数据卷，避免随意改目录位置。

## 遇到提示

- **没装 Docker / 引擎仍未就绪**：先正常安装或打开 Docker Desktop，切到 Linux containers；启动器不会自动安装软件、改系统策略或处理安全确认。
- **远程 Docker 上下文**：启动器只接受本机 Docker Desktop 的精确 named-pipe 地址，不会向远程引擎发送 Key。
- **8094 已占用或被系统保留**：不会停止其他程序。停止本目录试玩后，用记事本只改 `.env.playtest` 的 `YW_WEB_PORT`（如8095），再双击；访问窗口给出的新地址。已有数据库口令不要改。
- **首次下载/构建失败**：检查网络和 Docker Desktop，保留脱敏错误重试；不要删卷，不要发 Key。日常重开会复用已经构建的层和数据。
- **模型权限/余额/网络错误**：页面显示实际错误，本轮不消耗，不会偷偷换成固定回复。核对自己的模型开通情况；不要重复无意义地提交。
- **公司/学校策略禁止脚本**：联系管理员按本机规则处理。`.cmd` 只为它启动的 PowerShell 进程设置执行选项，不运行 `Set-ExecutionPolicy`、`Unblock-File` 或修改持久系统策略；也不绕过组织强制策略。

启动器按解压目录生成独立 Compose 项目与 MySQL/Redis/运行记录卷，数据库端口不发布到主机，Web 仅映射 `127.0.0.1`。多个解压目录相互隔离；同时运行时需要不同 Web 端口。关闭启动窗口不会停止容器，停止请用停止入口。

开发与验收依据：[Issue #18](https://github.com/River4646/YourWorld/issues/18)；真实运行记录随该任务 PR 提供。这个包装复用营救玩法，不代表已完成公网部署、云上 Skills 或队友机器的独立验收。
