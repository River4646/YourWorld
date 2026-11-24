# Actual Docker playtest acceptance; no host Python and no real MaaS requests.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$Checkout,
    [Parameter(Mandatory = $true)][string]$OutputPath,
    [string]$ApplicationCommit = ''
)

$ErrorActionPreference = 'Stop'
$checkoutPath = [IO.Path]::GetFullPath($Checkout)
. (Join-Path $checkoutPath 'scripts\Playtest.Common.ps1')
$script:YourWorldDocker = Resolve-YourWorldDocker
$contextName = Select-YourWorldLocalContext
$config = Read-YourWorldConfig (Join-Path $checkoutPath '.env.playtest')
$script:YourWorldPrivateValues = @($config.Values | Where-Object { $_.Length -ge 8 })
$project = Get-YourWorldProjectName $checkoutPath
foreach ($key in $config.Keys) { [Environment]::SetEnvironmentVariable($key, $config[$key], 'Process') }
$env:YW_COMPOSE_PROJECT = $project
$env:YW_MODEL_MODE = 'stub'
$env:YW_MAAS_API_KEY = 'STUB_MODE_NO_PROVIDER_KEY'
[Environment]::SetEnvironmentVariable('BUILDX_BUILDER', $null, 'Process')
$compose = Get-YourWorldComposeArguments -Root $checkoutPath -Project $project
$url = 'http://127.0.0.1:' + $config['YW_WEB_PORT']
$headers = @{'X-Demo-Token' = $config['YW_DEMO_ACCESS_TOKEN']}
$psExe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
$launcher = Join-Path $checkoutPath 'scripts\Start-YourWorld.ps1'
$results = New-Object 'Collections.Generic.List[object]'

function Assert-ContainerTest {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw $Message }
}

function Invoke-PlaytestApi {
    param([string]$ApiPath, [object]$Body = $null)
    if ($null -eq $Body) {
        $response = Invoke-WebRequest -UseBasicParsing -Uri ($url + $ApiPath) -Headers $headers -TimeoutSec 15
    } else {
        $bytes = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Compress -Depth 12))
        $response = Invoke-WebRequest -UseBasicParsing -Uri ($url + $ApiPath) -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' -Body $bytes -TimeoutSec 15
    }
    # JSON is UTF-8; Windows PowerShell 5 must not guess an ANSI response charset.
    $response.RawContentStream.Position = 0
    $reader = New-Object IO.StreamReader($response.RawContentStream, [Text.Encoding]::UTF8, $false)
    try { return ($reader.ReadToEnd() | ConvertFrom-Json) } finally { $reader.Dispose() }
}

function Invoke-LauncherForTest {
    param([string[]]$ExtraArguments)
    $previous = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        $captured = & $psExe -NoLogo -NoProfile -ExecutionPolicy Bypass -File $launcher -NonInteractive -NoBrowser -QuietToken @ExtraArguments 2>&1
        $exitValue = $LASTEXITCODE
    } finally { $ErrorActionPreference = $previous }
    # Do not export raw output or configuration values, only an exit status.
    return [pscustomobject]@{exit_code = $exitValue; output_lines = @($captured).Count}
}

function Get-ProtectedResources {
    $resources = @()
    foreach ($name in @('chronoweaver-mysql-1', 'chronoweaver-redis-1')) {
        $record = Invoke-YourWorldDocker -Capture -DockerArguments @('inspect', '--format', '{{.Id}}|{{.State.Running}}|{{range .Mounts}}{{.Name}};{{end}}', $name)
        Assert-ContainerTest ($record.ExitCode -eq 0) 'Protected original container was not found.'
        $resources += [pscustomobject]@{name = $name; identity_running_volumes = ($record.Output -join '')}
    }
    foreach ($port in @(8091, 8092, 8093)) {
        $page = Invoke-WebRequest -UseBasicParsing -Uri ('http://127.0.0.1:' + $port + '/') -TimeoutSec 10
        Assert-ContainerTest ($page.StatusCode -eq 200) 'An original application is not available.'
    }
    return $resources
}

Assert-ContainerTest (-not (Test-Path -LiteralPath (Join-Path $checkoutPath '.env')) -and -not (Test-Path -LiteralPath (Join-Path $checkoutPath '.venv'))) 'ZIP test unexpectedly depends on an original .env or host virtualenv.'
$protectedBefore = Get-ProtectedResources
$configHashBefore = (Get-FileHash -LiteralPath (Join-Path $checkoutPath '.env.playtest') -Algorithm SHA256).Hash
$serviceIds = @{}
$bindings = @{}
$volumes = @{}
foreach ($service in @('mysql', 'redis', 'web')) {
    $found = Invoke-YourWorldDocker -Capture -DockerArguments ($compose + @('ps', '--quiet', $service))
    $id = ($found.Output -join '').Trim()
    Assert-ContainerTest ($found.ExitCode -eq 0 -and $id -match '^[a-f0-9]{12,64}$') 'A playtest service is not running.'
    $serviceIds[$service] = $id
    $health = Invoke-YourWorldDocker -Capture -DockerArguments @('inspect', '--format', '{{.State.Health.Status}}', $id)
    Assert-ContainerTest (($health.Output -join '').Trim() -eq 'healthy') 'A playtest service is not healthy.'
    $ports = Invoke-YourWorldDocker -Capture -DockerArguments @('inspect', '--format', '{{json .NetworkSettings.Ports}}', $id)
    $bindings[$service] = ($ports.Output -join '' | ConvertFrom-Json)
    $mounts = Invoke-YourWorldDocker -Capture -DockerArguments @('inspect', '--format', '{{range .Mounts}}{{.Name}};{{end}}', $id)
    $volumes[$service] = ($mounts.Output -join '').TrimEnd(';')
}
foreach ($service in @('mysql', 'redis')) {
    foreach ($property in $bindings[$service].PSObject.Properties) {
        Assert-ContainerTest ($null -eq $property.Value) 'A database port was published to the host.'
    }
}
$webBinding = $bindings['web'].'8000/tcp'
Assert-ContainerTest ($webBinding.Count -eq 1 -and $webBinding[0].HostIp -eq '127.0.0.1' -and $webBinding[0].HostPort -eq $config['YW_WEB_PORT']) 'Web port is not restricted to the configured loopback address.'

$runtimeCode = @'
import json, os, pathlib, sys
from urllib.parse import urlsplit
import redis
from sqlalchemy import create_engine, text
engine = create_engine(os.environ['DATABASE_URL'])
with engine.connect() as connection:
    mysql_version = connection.scalar(text('SELECT VERSION()'))
    migration = connection.scalar(text('SELECT version_num FROM alembic_version'))
cache = pathlib.Path('/app/.cache/launcher-persistence-proof.txt')
cache.write_text('isolated-runtime-volume', encoding='utf-8')
forbidden = [str(p) for p in pathlib.Path('/app').rglob('*') if p.is_file() and (p.name.startswith('.env') or p.suffix in ('.zip', '.docx') or '.venv' in p.parts)]
client = redis.Redis.from_url(os.environ['REDIS_URL'])
print(json.dumps({'python':sys.version.split()[0], 'uid':os.getuid(), 'mysql_version':mysql_version, 'redis_version':client.info('server')['redis_version'], 'migration':migration, 'database_host':urlsplit(os.environ['DATABASE_URL']).hostname, 'redis_host':urlsplit(os.environ['REDIS_URL']).hostname, 'cache_writable':cache.read_text()=='isolated-runtime-volume', 'forbidden_build_files':forbidden, 'stub_key_is_placeholder':os.environ.get('MAAS_API_KEY')=='STUB_MODE_NO_PROVIDER_KEY'}))
'@
$runtime = Invoke-YourWorldDocker -Capture -DockerArguments ($compose + @('exec', '-T', 'web', 'python', '-c', $runtimeCode))
Assert-ContainerTest ($runtime.ExitCode -eq 0) 'Container runtime proof command failed.'
$runtimeProof = $runtime.Output -join '' | ConvertFrom-Json
Assert-ContainerTest ($runtimeProof.uid -eq 10001 -and $runtimeProof.cache_writable -and $runtimeProof.database_host -eq 'mysql' -and $runtimeProof.redis_host -eq 'redis') 'Non-root cache/inner-container addressing proof failed.'
Assert-ContainerTest ($runtimeProof.forbidden_build_files.Count -eq 0 -and $runtimeProof.stub_key_is_placeholder) 'Private build files or an unintended provider Key reached the stub container.'
$mode = Invoke-PlaytestApi '/api/v1/rescue/config'
Assert-ContainerTest ($mode.mode -eq 'stub') 'The acceptance server is not explicitly in rules mode.'
$initial = Invoke-PlaytestApi '/api/v1/rescue/games' @{game_id = [Guid]::NewGuid().ToString(); player_id = 'player_demo_01'}
$request = @{game_id = $initial.game_id; player_id = 'player_demo_01'; request_id = [Guid]::NewGuid().ToString(); expected_revision = 0; npc_id = 'npc_blacksmith'; player_input = '请为证人担保。'}
$turn = Invoke-PlaytestApi '/api/v1/rescue/turns' $request
Assert-ContainerTest ($turn.revision -eq 1 -and $turn.state.guarantee_delivered -and $turn.provider.model_calls -eq 0) 'The fresh container did not persist a real stub round.'
Assert-ContainerTest ($turn.history[0].player_input -ceq $request.player_input) 'UTF-8 Chinese request/receipt text changed during acceptance decoding.'
$saved = Invoke-PlaytestApi ('/api/v1/rescue/games/' + $initial.game_id)
$results.Add([pscustomobject]@{case_id = 'COLD_CONTAINER_READY_AND_TURN'; passed = $true; initial = $initial; request = $request; response = $turn; runtime = $runtimeProof; bindings = $bindings; volumes = $volumes})

$second = Invoke-LauncherForTest @('-Mode', 'stub')
Assert-ContainerTest ($second.exit_code -eq 0) 'Second launcher invocation failed.'
$afterSecond = Invoke-PlaytestApi ('/api/v1/rescue/games/' + $initial.game_id)
Assert-ContainerTest (($saved | ConvertTo-Json -Compress -Depth 14) -eq ($afterSecond | ConvertTo-Json -Compress -Depth 14)) 'Second launch changed the saved game.'
Assert-ContainerTest ((Get-FileHash -LiteralPath (Join-Path $checkoutPath '.env.playtest') -Algorithm SHA256).Hash -eq $configHashBefore) 'Second launch changed stored credentials.'
$results.Add([pscustomobject]@{case_id = 'SECOND_LAUNCH_PRESERVES_GAME'; passed = $true; launcher = $second; saved_game = $afterSecond})

$stopped = Invoke-LauncherForTest @('-Stop')
Assert-ContainerTest ($stopped.exit_code -eq 0) 'Stop launcher failed.'
foreach ($volume in $volumes.Values) {
    $exists = Invoke-YourWorldDocker -Capture -DockerArguments @('volume', 'inspect', '--format', '{{.Name}}', $volume)
    Assert-ContainerTest ($exists.ExitCode -eq 0) 'Stop removed a data volume.'
}
$restarted = Invoke-LauncherForTest @('-Mode', 'stub')
Assert-ContainerTest ($restarted.exit_code -eq 0) 'Restart after stop failed.'
$afterRestart = Invoke-PlaytestApi ('/api/v1/rescue/games/' + $initial.game_id)
Assert-ContainerTest (($saved | ConvertTo-Json -Compress -Depth 14) -eq ($afterRestart | ConvertTo-Json -Compress -Depth 14)) 'Stop/restart lost the saved game.'
$results.Add([pscustomobject]@{case_id = 'STOP_RESTART_PERSISTENCE'; passed = $true; stop = $stopped; restart = $restarted; same_game = $afterRestart; retained_volumes = $volumes})

$missingKey = Invoke-LauncherForTest @()
Assert-ContainerTest ($missingKey.exit_code -ne 0) 'Default MaaS silently accepted a missing Key.'
Assert-ContainerTest ((Get-FileHash -LiteralPath (Join-Path $checkoutPath '.env.playtest') -Algorithm SHA256).Hash -eq $configHashBefore) 'Default missing-Key check changed existing configuration.'
$results.Add([pscustomobject]@{case_id = 'DEFAULT_MAAS_MISSING_KEY'; passed = $true; launcher = $missingKey; unchanged_existing_config = $true})

$env:YW_MODEL_MODE = 'maas'
$env:YW_MAAS_API_KEY = 'SYNTHETIC_CONFIG_CHECK_ONLY'
$maasCode = @'
import json, os
from pydantic import ValidationError
from backend.config import Settings
configured = Settings(_env_file=None).model_mode == 'maas'
os.environ['MAAS_API_KEY'] = ''
try:
    Settings(_env_file=None)
    empty_rejected = False
except ValidationError:
    empty_rejected = True
print(json.dumps({'configured_mode_accepted':configured, 'empty_key_rejected':empty_rejected, 'provider_calls':0, 'test_kind':'synthetic local configuration only; no authentication or model call'}))
'@
$maas = Invoke-YourWorldDocker -Capture -DockerArguments ($compose + @('run', '--rm', '--no-deps', '--entrypoint', 'python', 'web', '-c', $maasCode))
$env:YW_MODEL_MODE = 'stub'
$env:YW_MAAS_API_KEY = 'STUB_MODE_NO_PROVIDER_KEY'
Assert-ContainerTest ($maas.ExitCode -eq 0) 'Synthetic MaaS configuration check failed.'
$maasJson = @($maas.Output | Where-Object { $_.TrimStart().StartsWith('{') }) -join '' | ConvertFrom-Json
Assert-ContainerTest ($maasJson.configured_mode_accepted -and $maasJson.empty_key_rejected -and $maasJson.provider_calls -eq 0) 'MaaS configuration validation is not explicit.'
$results.Add([pscustomobject]@{case_id = 'MAAS_CONFIG_ONLY_NO_REQUEST'; passed = $true; actual = $maasJson})

$protectedAfter = Get-ProtectedResources
Assert-ContainerTest (($protectedBefore | ConvertTo-Json -Compress) -eq ($protectedAfter | ConvertTo-Json -Compress)) 'Original container identity/volumes changed.'
$results.Add([pscustomobject]@{case_id = 'ORIGINAL_SERVICES_UNCHANGED'; passed = $true; original_storage_before = $protectedBefore; original_storage_after = $protectedAfter; original_app_ports_http_200 = @(8091, 8092, 8093)})

$report = [pscustomobject]@{
    project = 'YourWorld'; issue = 'https://github.com/River4646/YourWorld/issues/18'; application_commit = $ApplicationCommit
    executed_at_utc = [DateTime]::UtcNow.ToString('o'); powershell = $PSVersionTable.PSVersion.ToString()
    checkout_has_spaces = $checkoutPath.Contains(' '); no_host_virtualenv = -not (Test-Path -LiteralPath (Join-Path $checkoutPath '.venv'))
    docker_context = $contextName; compose_project = $project; url = ($url + '/rescue'); passed = $true
    tests = @($results.ToArray()); limitations = @('This is a fresh ZIP on the current Windows machine, not an independent teammate machine.', 'No real MaaS request was made by these container tests.', 'Docker-unavailable/automatic-engine-start failures are covered by mock logic checks; the shared live engine was not stopped.')
}
$destination = [IO.Path]::GetFullPath($OutputPath)
$null = [IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
[IO.File]::WriteAllText($destination, ($report | ConvertTo-Json -Depth 30) + "`n", (New-Object Text.UTF8Encoding($false)))
Write-Output ('Container checks passed: ' + $results.Count + '; ' + $url + '/rescue; no real MaaS calls.')
