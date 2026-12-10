# Saved as UTF-8 with BOM; runs on Windows PowerShell 5.1 without Pester/Python.
[CmdletBinding()]
param([string]$OutputPath = '')

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Playtest.Common.ps1')
$results = New-Object 'Collections.Generic.List[object]'
$testRoot = Join-Path ([IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))) ('.cache\launcher tests ' + [Guid]::NewGuid().ToString('N'))
$null = [IO.Directory]::CreateDirectory($testRoot)

function Assert-Playtest {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw $Message }
}

function Add-PlaytestResult {
    param([string]$Case, [string]$Detail)
    $results.Add([pscustomobject]@{case_id = $Case; passed = $true; detail = $Detail})
}

$projectA = Get-YourWorldProjectName (Join-Path $testRoot 'Team Download')
$projectAgain = Get-YourWorldProjectName ((Join-Path $testRoot 'TEAM DOWNLOAD') + '\')
$projectB = Get-YourWorldProjectName (Join-Path $testRoot 'Different Download')
Assert-Playtest ($projectA -eq $projectAgain -and $projectA -ne $projectB -and $projectA -match '^ywplay_[a-f0-9]{12}$') 'Project identity is not stable/path-isolated.'
Add-PlaytestResult 'PROJECT_ISOLATION' 'Stable case-insensitive path identity; another checkout gets another Compose project.'

$first = New-YourWorldSecret
$second = New-YourWorldSecret
Assert-Playtest ($first -cmatch '^[a-f0-9]{64}$' -and $first -ne $second) 'Random secret generation failed.'
Assert-Playtest (-not (Test-YourWorldKey '') -and -not (Test-YourWorldKey 'key$INJECTION') -and -not (Test-YourWorldKey "key`nINJECTION") -and (Test-YourWorldKey 'synthetic-test-key-only')) 'Key input validation failed.'
Add-PlaytestResult 'SECRET_GENERATION' 'Independent cryptographic secrets; empty/newline/interpolated keys rejected without output.'

$configPath = Join-Path $testRoot '.env.playtest'
$rejected = $false
try { $null = Get-OrCreateYourWorldConfig -Path $configPath -Mode maas -NonInteractive } catch { $rejected = $true }
Assert-Playtest ($rejected -and -not [IO.File]::Exists($configPath)) 'Default MaaS missing-key path wrote configuration or silently fell back.'
Add-PlaytestResult 'DEFAULT_MAAS_REQUIRES_KEY' 'No saved Key in noninteractive real mode fails before creating configuration; no stub fallback.'

$original = Get-OrCreateYourWorldConfig -Path $configPath -Mode stub -Port 8094 -NonInteractive
$readBack = Read-YourWorldConfig $configPath
$originalBytes = [Convert]::ToBase64String([IO.File]::ReadAllBytes($configPath))
$again = Get-OrCreateYourWorldConfig -Path $configPath -Mode stub -NonInteractive
Assert-Playtest ($again['YW_DEMO_ACCESS_TOKEN'] -eq $original['YW_DEMO_ACCESS_TOKEN'] -and $readBack['YW_MYSQL_PASSWORD'] -eq $original['YW_MYSQL_PASSWORD']) 'Second launch changed local credentials.'
$rejected = $false
try { $null = Get-OrCreateYourWorldConfig -Path $configPath -Mode maas -NonInteractive } catch { $rejected = $true }
Assert-Playtest ($rejected -and [Convert]::ToBase64String([IO.File]::ReadAllBytes($configPath)) -eq $originalBytes) 'Missing Key changed an existing local config.'
$portRejected = $false
try { $null = Get-OrCreateYourWorldConfig -Path $configPath -Mode stub -Port 8095 -NonInteractive } catch { $portRejected = $true }
Assert-Playtest $portRejected 'Existing saved port was silently replaced.'
Add-PlaytestResult 'CONFIG_PRESERVED' 'Second launch, missing-Key check and accidental port override preserve all existing configuration bytes.'

$syntheticKey = 'synthetic-test-key-only'
$upgraded = & {
    function Read-Host {
        param([string]$Prompt, [switch]$AsSecureString)
        Assert-Playtest $AsSecureString.IsPresent 'First MaaS Key prompt must hide input.'
        ConvertTo-SecureString -String $syntheticKey -AsPlainText -Force
    }
    Get-OrCreateYourWorldConfig -Path $configPath -Mode maas
}
$persisted = Read-YourWorldConfig $configPath
foreach ($key in (Get-YourWorldConfigKeys)) {
    $expected = if ($key -eq 'YW_MAAS_API_KEY') { $syntheticKey } else { $original[$key] }
    Assert-Playtest ($persisted[$key] -ceq $expected -and $upgraded[$key] -ceq $expected) ('First MaaS launch did not preserve or save ' + $key + '.')
}
$reopened = Get-OrCreateYourWorldConfig -Path $configPath -Mode maas -NonInteractive
Assert-Playtest ($reopened['YW_MAAS_API_KEY'] -ceq $syntheticKey) 'Second MaaS launch did not reuse the saved Key.'
Assert-Playtest ([IO.Directory]::GetFiles($testRoot, '.env.playtest.new-*').Length -eq 0) 'Configuration update left a temporary file.'
Add-PlaytestResult 'FIRST_MAAS_AFTER_RULES' 'Hidden synthetic Key input updates an existing rules config and preserves its port and credentials; the next MaaS launch reuses the Key.'

$script:YourWorldPrivateValues = @($first)
Assert-Playtest ((Protect-YourWorldOutput ('message ' + $first)) -eq 'message [REDACTED]') 'Output redaction failed.'
Add-PlaytestResult 'OUTPUT_REDACTION' 'Known local secret values are removed from Docker output before display.'

$portListener = New-Object Net.Sockets.TcpListener([Net.IPAddress]::Loopback, 0)
$portListener.Start()
$portNumber = $portListener.LocalEndpoint.Port
try { Assert-Playtest (-not (Test-YourWorldPort $portNumber)) 'Occupied port was not detected.' } finally { $portListener.Stop() }
Assert-Playtest (Test-YourWorldPort $portNumber) 'Released local port was not available.'
Add-PlaytestResult 'PORT_CONFLICT' 'A real loopback listener is detected without terminating it; released port is usable.'

$originalDockerFunction = (Get-Item Function:\Invoke-YourWorldDocker).ScriptBlock
$originalSleepFunction = Get-Item Function:\Start-Sleep -ErrorAction SilentlyContinue
try {
    function Invoke-YourWorldDocker {
        param([string[]]$DockerArguments, [switch]$Capture, [switch]$NoContext)
        return [pscustomobject]@{ExitCode = 0; Output = @('npipe:////remote-host/pipe/dockerDesktopLinuxEngine')}
    }
    $rejected = $false
    try { $null = Select-YourWorldLocalContext } catch { $rejected = $true }
    Assert-Playtest $rejected 'Remote named pipe was accepted as local Docker Desktop.'
    Add-PlaytestResult 'REMOTE_ENGINE_REJECTED' 'Mock remote named-pipe context is rejected before configuration is loaded or sent.'

    function Invoke-YourWorldDocker {
        param([string[]]$DockerArguments, [switch]$Capture, [switch]$NoContext)
        return [pscustomobject]@{ExitCode = 0; Output = @('npipe:////./pipe/dockerDesktopLinuxEngine')}
    }
    $context = Select-YourWorldLocalContext
    Assert-Playtest ($context -eq 'desktop-linux') 'Local Docker context was not selected.'
    Add-PlaytestResult 'LOCAL_CONTEXT_SELECTED' 'Exact local Windows named-pipe endpoint is accepted and selected explicitly.'

    $script:mockInfoCount = 0
    $script:mockDesktopStarts = 0
    function Invoke-YourWorldDocker {
        param([string[]]$DockerArguments, [switch]$Capture, [switch]$NoContext)
        if ($DockerArguments[0] -eq 'desktop') {
            $script:mockDesktopStarts++
            return [pscustomobject]@{ExitCode = 0; Output = @()}
        }
        $script:mockInfoCount++
        if ($script:mockInfoCount -eq 1) { return [pscustomobject]@{ExitCode = 1; Output = @()} }
        return [pscustomobject]@{ExitCode = 0; Output = @('linux')}
    }
    function Start-Sleep { param([int]$Seconds) }
    Wait-YourWorldDocker -TimeoutSeconds 2
    Assert-Playtest ($script:mockDesktopStarts -eq 1 -and $script:mockInfoCount -eq 2) 'Engine startup did not use bounded supported desktop start.'
    Add-PlaytestResult 'ENGINE_RECOVERY_MOCK' 'Mock stopped engine starts once via docker desktop start, then reaches Linux readiness.'

    function Invoke-YourWorldDocker {
        param([string[]]$DockerArguments, [switch]$Capture, [switch]$NoContext)
        return [pscustomobject]@{ExitCode = 1; Output = @()}
    }
    $rejected = $false
    try { Wait-YourWorldDocker -TimeoutSeconds 0 } catch { $rejected = $true }
    Assert-Playtest $rejected 'Unavailable Docker did not return a clear bounded failure.'
    Add-PlaytestResult 'ENGINE_UNAVAILABLE_MOCK' 'Mock engine/desktop-start failure returns bounded manual Docker guidance; live engine was never stopped.'
} finally {
    Set-Item Function:\Invoke-YourWorldDocker $originalDockerFunction
    if ($null -ne $originalSleepFunction) { Set-Item Function:\Start-Sleep $originalSleepFunction.ScriptBlock } else { Remove-Item Function:\Start-Sleep -ErrorAction SilentlyContinue }
}

$report = [pscustomobject]@{
    test_kind = 'Windows PowerShell launcher functions; actual file/port tests plus explicitly mocked Docker failure branches'
    powershell_version = $PSVersionTable.PSVersion.ToString()
    passed = $true
    cases = @($results.ToArray())
}
if ($OutputPath) {
    $destination = [IO.Path]::GetFullPath($OutputPath)
    $null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
    [IO.File]::WriteAllText($destination, ($report | ConvertTo-Json -Depth 8) + "`n", (New-Object Text.UTF8Encoding($false)))
}
Write-Output ('Launcher checks passed: ' + $results.Count + '; PowerShell ' + $PSVersionTable.PSVersion)
