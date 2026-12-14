# Saved as UTF-8 with BOM for Windows PowerShell 5.1.
[CmdletBinding()]
param(
    [ValidateSet('maas', 'stub')][string]$Mode = 'maas',
    [int]$Port = 0,
    [switch]$NoBrowser,
    [switch]$NonInteractive,
    [switch]$QuietToken,
    [switch]$Stop
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Playtest.Common.ps1')
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$project = Get-YourWorldProjectName $root
$mutex = New-Object Threading.Mutex($false, ('Local\YourWorldPlaytest_' + $project))
$lockOwned = $false
$savedEnvironment = @{}

try {
    $lockOwned = $mutex.WaitOne(0)
    if (-not $lockOwned) { throw '本目录已有启动或停止操作正在进行，请等待那个窗口完成。' }
    $script:YourWorldDocker = Resolve-YourWorldDocker
    $null = Select-YourWorldLocalContext
    Wait-YourWorldDocker
    $composeVersion = Invoke-YourWorldDocker -Capture -DockerArguments @('compose', 'version', '--short')
    if ($composeVersion.ExitCode -ne 0) { throw 'Docker Compose 不可用，请修复 Docker Desktop 后重试。' }

    $configPath = Join-Path $root '.env.playtest'
    if ($Stop) {
        $config = Read-YourWorldConfig $configPath
    } else {
        $config = Get-OrCreateYourWorldConfig -Path $configPath -Mode $Mode -Port $Port -NonInteractive:$NonInteractive
    }
    $script:YourWorldPrivateValues = @($config.Values | Where-Object { $_.Length -ge 8 })
    foreach ($key in $config.Keys) {
        $savedEnvironment[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
        [Environment]::SetEnvironmentVariable($key, $config[$key], 'Process')
    }
    foreach ($key in @('YW_COMPOSE_PROJECT', 'YW_MODEL_MODE', 'BUILDX_BUILDER')) {
        $savedEnvironment[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
    }
    $env:YW_COMPOSE_PROJECT = $project
    $env:YW_MODEL_MODE = $Mode
    [Environment]::SetEnvironmentVariable('BUILDX_BUILDER', $null, 'Process')
    if ($Mode -eq 'stub') { $env:YW_MAAS_API_KEY = 'STUB_MODE_NO_PROVIDER_KEY' }
    $compose = Get-YourWorldComposeArguments -Root $root -Project $project

    if ($Stop) {
        $result = Invoke-YourWorldDocker -DockerArguments ($compose + @('stop'))
        if ($result.ExitCode -ne 0) { throw '停止本目录容器失败；没有删除容器或数据卷。' }
        Write-Host '本目录试玩容器已停止，配置、已有局和数据卷都保留。再次双击启动即可继续。'
        exit 0
    }

    $configured = Invoke-YourWorldDocker -Capture -DockerArguments ($compose + @('config', '--quiet'))
    if ($configured.ExitCode -ne 0) { throw '试玩容器配置检查未通过；未打印配置值，请核对本目录文件是否完整。' }
    $web = Invoke-YourWorldDocker -Capture -DockerArguments ($compose + @('ps', '--quiet', 'web'))
    $ownWebRunning = $web.ExitCode -eq 0 -and ($web.Output -join '').Trim() -match '^[a-f0-9]{12,64}$'
    $webPort = [int]$config['YW_WEB_PORT']
    if ($ownWebRunning) {
        $published = Invoke-YourWorldDocker -Capture -DockerArguments ($compose + @('port', 'web', '8000'))
        $ownWebRunning = $published.ExitCode -eq 0 -and ($published.Output -join '').Trim() -eq ('127.0.0.1:' + $webPort)
    }
    if (-not $ownWebRunning -and -not (Test-YourWorldPort $webPort)) {
        throw ('本机端口 ' + $webPort + ' 被其他程序占用或系统保留；没有替换它。请改 .env.playtest 中的 YW_WEB_PORT 后重试。')
    }
    Write-Host '正在构建并启动本目录的试玩。首次需要下载镜像和依赖，可能等待数分钟。'
    Write-Host '数据库、迁移和 Python 都在容器内；不会安装主机 Python，不会操作其他项目的数据卷。'
    $result = Invoke-YourWorldDocker -DockerArguments ($compose + @('up', '--detach', '--build', '--wait', '--wait-timeout', '180'))
    if ($result.ExitCode -ne 0) { throw '试玩未就绪。请保留上方脱敏错误检查网络/Docker；配置和数据卷已保留，不要删卷。' }
    $url = 'http://127.0.0.1:' + $webPort + '/rescue'
    Write-Host ''
    Write-Host ('YourWorld 已就绪：' + $url)
    Write-Host ('本次模式：' + $(if ($Mode -eq 'maas') { '真实华为云 MaaS（角色交谈会使用自己的 Key）' } else { '本地规则演练，不调用模型' }))
    if ($QuietToken) {
        Write-Host '已隐藏演示口令输出；操作者可在本目录 .env.playtest 的 YW_DEMO_ACCESS_TOKEN 查看。'
    } else {
        Write-Host ('在页面输入本站演示口令：' + $config['YW_DEMO_ACCESS_TOKEN'])
    }
    Write-Host 'MaaS Key 不会显示。不要把 .env.playtest 或含演示口令的窗口发给别人。'
    Write-Host '停止请双击 Stop-YourWorld.cmd；停止不会清除已玩的局。'
    if (-not $NoBrowser) { Start-Process $url }
    exit 0
} catch {
    Write-Host ''
    Write-Host ('启动未完成：' + (Protect-YourWorldOutput $_.Exception.Message)) -ForegroundColor Yellow
    exit 1
} finally {
    foreach ($key in $savedEnvironment.Keys) {
        [Environment]::SetEnvironmentVariable($key, $savedEnvironment[$key], 'Process')
    }
    if ($lockOwned) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
