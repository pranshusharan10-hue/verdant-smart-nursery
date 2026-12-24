param(
  [ValidateSet("all", "tiers", "dashboard", "soak", "irrigation")]
  [string]$Mode = "all",
  [int]$SoakSeconds = 600,
  [int]$SoakDevices = 0,
  [string]$Prefix = "",
  [string]$Project = "verdant-bench",
  [switch]$KeepStack,
  [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BenchDir = $PSScriptRoot
$EnvFile = Join-Path $BenchDir "bench.env"
$ComposeFile = Join-Path $RepoRoot "compose.yaml"
$ArtifactsDir = Join-Path $BenchDir "artifacts"

New-Item -ItemType Directory -Force -Path $ArtifactsDir | Out-Null
$ExitCode = 1
$StackStarted = $false

function Assert-PortFree([int]$Port) {
  $existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
  if ($existing) {
    throw "Benchmark loopback port $Port is already in use; aborting safely."
  }
}

try {
  if ($Project -eq "smart-nursery") {
    throw "Refusing to benchmark against user's 'smart-nursery' stack."
  }
  $bEnv = @{}
  Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^\s*([^#=]+)=(.+)\s*$') { $bEnv[$matches[1].Trim()] = $matches[2].Trim() }
  }
  $ApiPort = [int]$bEnv["API_PORT"]
  $WebPort = [int]$bEnv["WEB_PORT"]
  Assert-PortFree $ApiPort
  Assert-PortFree $WebPort

  $resolved = (docker compose -p $Project --env-file $EnvFile -f $ComposeFile config | Out-String)
  if ($LASTEXITCODE -ne 0) { throw "docker compose config failed" }
  if ($resolved -match "smart-nursery_nursery_data" -or $resolved -match "smart-nursery_default") {
    throw "Isolation check failed: resolved config references user's stack."
  }

  $upArgs = @("compose", "-p", $Project, "--env-file", $EnvFile, "-f", $ComposeFile, "up", "-d", "--wait")
  if (-not $SkipBuild) { $upArgs += "--build" }
  Write-Host "[BENCH] Starting isolated Compose stack ($Project) on API :$ApiPort / Web :$WebPort..."
  & docker @upArgs
  if ($LASTEXITCODE -ne 0) { throw "Failed to start benchmark stack" }
  $StackStarted = $true

  Start-Sleep -Seconds 6

  $env:BENCH_PROJECT = $Project
  $env:BENCH_ENV_FILE = $EnvFile
  $env:BENCH_COMPOSE_FILE = $ComposeFile
  $env:BENCH_API_URL = "http://127.0.0.1:$ApiPort"
  $env:BENCH_WEB_URL = "http://127.0.0.1:$WebPort"
  $env:BENCH_PREFIX = $Prefix

  python (Join-Path $BenchDir "orchestrate.py") --mode $Mode --soak-seconds $SoakSeconds --soak-devices $SoakDevices
  $ExitCode = $LASTEXITCODE
}
catch {
  Write-Host "[BENCH ERROR] $($_.Exception.Message)" -ForegroundColor Red
  $ExitCode = 1
}
finally {
  if ($StackStarted -and -not $KeepStack) {
    Write-Host "[BENCH] Tearing down isolated benchmark stack ($Project) and throwaway volume..."
    docker compose -p $Project --env-file $EnvFile -f $ComposeFile down -v --remove-orphans
  }
}

exit $ExitCode
