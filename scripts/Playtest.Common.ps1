# Saved as UTF-8 with BOM for Windows PowerShell 5.1.
Set-StrictMode -Version 2.0

$script:YourWorldDocker = $null
$script:YourWorldContext = $null
$script:YourWorldPrivateValues = @()

function Get-YourWorldProjectName {
    param([Parameter(Mandatory = $true)][string]$Root)
    $canonical = [IO.Path]::GetFullPath($Root).TrimEnd('\', '/').ToLowerInvariant()
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = $hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($canonical))
        return 'ywplay_' + ([BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant().Substring(0, 12))
    } finally {
        $hash.Dispose()
    }
}

function New-YourWorldSecret {
    $bytes = New-Object byte[] 32
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $random.GetBytes($bytes)
        return [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    } finally {
        $random.Dispose()
    }
}

function Test-YourWorldKey {
    param([string]$Value)
    # Tokens are treated as opaque; reject shell/dotenv interpolation and newlines.
    return (-not [string]::IsNullOrWhiteSpace($Value)) -and ($Value -cmatch '^[A-Za-z0-9._:/+=~-]{8,2048}$')
}

function Get-YourWorldConfigKeys {
    return @('YW_CONFIG_VERSION', 'YW_WEB_PORT', 'YW_MYSQL_ROOT_PASSWORD', 'YW_MYSQL_PASSWORD', 'YW_REDIS_PASSWORD', 'YW_DEMO_ACCESS_TOKEN', 'YW_ADMIN_TOKEN', 'YW_MAAS_API_KEY')
}

function Read-YourWorldConfig {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw '没有找到本目录的 .env.playtest；请先双击启动入口。'
    }
    $config = @{}
    foreach ($line in [IO.File]::ReadAllLines($Path)) {
        if ([string]::IsNullOrWhiteSpace($line) -or $line.TrimStart().StartsWith('#')) { continue }
        if ($line -notmatch '^([A-Z0-9_]+)=(.*)$') { throw '本机试玩配置格式不正确；没有覆盖原文件。' }
        $key = $Matches[1]
        if ((Get-YourWorldConfigKeys) -notcontains $key -or $config.ContainsKey($key)) {
            throw '本机试玩配置包含未知或重复字段；没有覆盖原文件。'
        }
        $config[$key] = $Matches[2]
    }
    foreach ($key in (Get-YourWorldConfigKeys)) {
        if (-not $config.ContainsKey($key)) { throw '本机试玩配置缺少字段；没有重新生成口令。' }
    }
    if ($config['YW_CONFIG_VERSION'] -ne '1') { throw '本机试玩配置版本不支持。' }
    $portValue = 0
    if (-not [int]::TryParse($config['YW_WEB_PORT'], [ref]$portValue) -or $portValue -lt 1024 -or $portValue -gt 65535) {
        throw 'YW_WEB_PORT 必须是 1024 到 65535 之间的本机端口。'
    }
    foreach ($key in @('YW_MYSQL_ROOT_PASSWORD', 'YW_MYSQL_PASSWORD', 'YW_REDIS_PASSWORD', 'YW_DEMO_ACCESS_TOKEN', 'YW_ADMIN_TOKEN')) {
        if ($config[$key] -cnotmatch '^[a-f0-9]{64}$') { throw '本机试玩口令字段格式不正确；没有更改配置或数据卷。' }
    }
    if ($config['YW_MAAS_API_KEY'] -ne '' -and -not (Test-YourWorldKey $config['YW_MAAS_API_KEY'])) {
        throw '本机 MaaS Key 格式不正确；请从自己的控制台复制完整 Key，不带引号或 Bearer 前缀。'
    }
    return $config
}

function Write-YourWorldConfig {
    param([string]$Path, [hashtable]$Config, [switch]$CreateOnly)
    $lines = @('# YourWorld local-only playtest configuration. Never share or commit this file.')
    foreach ($key in (Get-YourWorldConfigKeys)) { $lines += $key + '=' + $Config[$key] }
    $bytes = (New-Object Text.UTF8Encoding($false)).GetBytes(($lines -join "`r`n") + "`r`n")
    if ($CreateOnly) {
        $stream = New-Object IO.FileStream($Path, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::None)
        try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
        return
    }
    $temporary = $Path + '.new-' + [Guid]::NewGuid().ToString('N')
    try {
        [IO.File]::WriteAllBytes($temporary, $bytes)
        # Windows PowerShell 5.1 coerces $null to an empty backup path for this overload.
        [IO.File]::Replace($temporary, $Path, [System.Management.Automation.Language.NullString]::Value)
    } finally {
        if ([IO.File]::Exists($temporary)) { [IO.File]::Delete($temporary) }
    }
}

function Read-YourWorldKey {
    param([switch]$NonInteractive)
    if ($NonInteractive) { throw '真实模式需要本机已保存的 MaaS Key；请交互双击 Start-YourWorld.cmd 输入自己的 Key，或使用规则演练入口。' }
    Write-Host '首次真实模式需要你自己的已开通华为云 MaaS Key；输入过程隐藏，不会打印。'
    Write-Host '只会保存在本目录的 .env.playtest；不要发送此文件。按 Ctrl+C 可取消。'
    $secure = Read-Host '粘贴自己的 MaaS Key 后回车' -AsSecureString
    $pointer = [IntPtr]::Zero
    try {
        $pointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
        $value = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($pointer).Trim()
        if (-not (Test-YourWorldKey $value)) { throw '没有输入有效的 Key，启动已取消；没有写入或覆盖配置。' }
        return $value
    } finally {
        if ($pointer -ne [IntPtr]::Zero) { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($pointer) }
        if ($null -ne $secure) { $secure.Dispose() }
    }
}

function Get-OrCreateYourWorldConfig {
    param([string]$Path, [string]$Mode, [int]$Port = 0, [switch]$NonInteractive)
    if (Test-Path -LiteralPath $Path) {
        $config = Read-YourWorldConfig $Path
        if ($Port -ne 0 -and $Port -ne [int]$config['YW_WEB_PORT']) {
            throw '此目录已经保存另一个端口。请先停止本目录服务，再修改 .env.playtest 的 YW_WEB_PORT；没有覆盖现有配置。'
        }
        if ($Mode -eq 'maas' -and $config['YW_MAAS_API_KEY'] -eq '') {
            $config['YW_MAAS_API_KEY'] = Read-YourWorldKey -NonInteractive:$NonInteractive
            Write-YourWorldConfig -Path $Path -Config $config
        }
        return $config
    }
    if ($Port -eq 0) { $Port = 8094 }
    if ($Port -lt 1024 -or $Port -gt 65535) { throw '请选择 1024 到 65535 之间的本机端口。' }
    $keyValue = ''
    if ($Mode -eq 'maas') { $keyValue = Read-YourWorldKey -NonInteractive:$NonInteractive }
    $config = @{'YW_CONFIG_VERSION' = '1'; 'YW_WEB_PORT' = [string]$Port; 'YW_MAAS_API_KEY' = $keyValue}
    foreach ($key in @('YW_MYSQL_ROOT_PASSWORD', 'YW_MYSQL_PASSWORD', 'YW_REDIS_PASSWORD', 'YW_DEMO_ACCESS_TOKEN', 'YW_ADMIN_TOKEN')) {
        $config[$key] = New-YourWorldSecret
    }
    Write-YourWorldConfig -Path $Path -Config $config -CreateOnly
    return $config
}

function Resolve-YourWorldDocker {
    $found = Get-Command docker.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($null -ne $found) { return $found.Source }
    $candidates = @(
        (Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe'),
        (Join-Path $env:LOCALAPPDATA 'Programs\DockerDesktop\resources\bin\docker.exe')
    )
    foreach ($candidate in $candidates) { if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate } }
    throw '没有找到 Docker Desktop。请先安装并正常打开 Docker Desktop（Linux containers），再双击本入口；无需安装 Python。'
}

function Protect-YourWorldOutput {
    param([string]$Text)
    foreach ($value in $script:YourWorldPrivateValues) {
        if (-not [string]::IsNullOrEmpty($value)) { $Text = $Text.Replace($value, '[REDACTED]') }
    }
    return $Text
}

function Invoke-YourWorldDocker {
    param([string[]]$DockerArguments, [switch]$Capture, [switch]$NoContext)
    $invokeArguments = @()
    if (-not $NoContext -and $script:YourWorldContext) { $invokeArguments += @('--context', $script:YourWorldContext) }
    $invokeArguments += $DockerArguments
    $output = New-Object 'Collections.Generic.List[string]'
    $previousPreference = $ErrorActionPreference
    try {
        # Native progress on stderr is normal, especially in Windows PowerShell 5.
        $ErrorActionPreference = 'Continue'
        & $script:YourWorldDocker @invokeArguments 2>&1 | ForEach-Object {
            $text = Protect-YourWorldOutput ([string]$_)
            $output.Add($text)
            if (-not $Capture) { Write-Host $text }
        }
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $previousPreference }
    return [pscustomobject]@{ExitCode = $code; Output = @($output.ToArray())}
}

function Select-YourWorldLocalContext {
    foreach ($name in @('desktop-linux', 'default')) {
        $inspection = Invoke-YourWorldDocker -NoContext -Capture -DockerArguments @('context', 'inspect', $name, '--format', '{{.Endpoints.docker.Host}}')
        if ($inspection.ExitCode -ne 0) { continue }
        $hostValue = ($inspection.Output -join '').Trim()
        if (@('npipe:////./pipe/dockerDesktopLinuxEngine', 'npipe:////./pipe/docker_engine') -contains $hostValue) {
            $script:YourWorldContext = $name
            return $name
        }
        if ($name -eq 'desktop-linux') { throw 'desktop-linux 上下文不是本机 Docker Desktop 管道；为保护 Key，未连接远程引擎。请在 Docker Desktop 切回本机 Linux containers。' }
    }
    throw '没有找到本机 Docker Desktop Linux 上下文。请正常打开 Docker Desktop 并切换到 Linux containers；不会向远程 Docker 引擎发送配置。'
}

function Wait-YourWorldDocker {
    param([int]$TimeoutSeconds = 90)
    $ready = Invoke-YourWorldDocker -Capture -DockerArguments @('info', '--format', '{{.OSType}}')
    if ($ready.ExitCode -eq 0 -and ($ready.Output -join '').Trim() -eq 'linux') { return }
    Write-Host 'Docker 引擎尚未就绪，正在尝试启动已安装的 Docker Desktop…'
    $null = Invoke-YourWorldDocker -NoContext -Capture -DockerArguments @('desktop', 'start', '--detach')
    $timer = [Diagnostics.Stopwatch]::StartNew()
    while ($timer.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
        Start-Sleep -Seconds 2
        $ready = Invoke-YourWorldDocker -Capture -DockerArguments @('info', '--format', '{{.OSType}}')
        if ($ready.ExitCode -eq 0 -and ($ready.Output -join '').Trim() -eq 'linux') { return }
    }
    throw 'Docker Desktop 尚未就绪。请手动打开，完成必要的许可、登录或系统提示，确认 Linux containers 正常后重试。没有安装软件或更改系统策略。'
}

function Test-YourWorldPort {
    param([int]$Port)
    $listener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, $Port)
    try { $listener.Start(); return $true } catch [Net.Sockets.SocketException] { return $false } finally { $listener.Stop() }
}

function Get-YourWorldComposeArguments {
    param([string]$Root, [string]$Project)
    return @('compose', '--project-name', $Project, '--env-file', (Join-Path $Root '.env.playtest'), '--file', (Join-Path $Root 'compose.playtest.yml'))
}
