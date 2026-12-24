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
  # Only this run's disposable resources may be removed by the finally block.
  if ($Project -cnotmatch '^verdant-bench(-[a-z0-9][a-z0-9-]*)?$') {
    throw "Choose verdant-bench or verdant-bench-<suffix> for an isolated run."
  }
  $volumes = @(docker volume ls --format '{{.Name}}')
  if ($LASTEXITCODE -ne 0) { throw "Could not inspect Docker volumes" }
  $containers = @(docker ps -aq --filter "label=com.docker.compose.project=$Project")
  if ($LASTEXITCODE -ne 0) { throw "Could not inspect Docker containers" }
  $networks = @(docker network ls --format '{{.Name}}')
  if ($LASTEXITCODE -ne 0) { throw "Could not inspect Docker networks" }
  if ($volumes -contains "${Project}_nursery_data" -or $containers.Count -gt 0 -or $networks -contains "${Project}_default") {
    throw "Existing $Project resources detected. Choose a fresh -Project name. No resources removed."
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

  if ($resolved -notmatch "${Project}_nursery_data") {
    throw "Expected an isolated benchmark volume."
  }

  $StackStarted = $true
  $upArgs = @("compose", "-p", $Project, "--env-file", $EnvFile, "-f", $ComposeFile, "up", "-d", "--wait")
  if (-not $SkipBuild) { $upArgs += "--build" }
  Write-Host "[BENCH] Starting isolated Compose stack ($Project) on API :$ApiPort / Web :$WebPort..."
  & docker @upArgs
  if ($LASTEXITCODE -ne 0) { throw "Failed to start benchmark stack" }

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
    docker compose -p $Project --env-file $EnvFile -f $ComposeFile down -v
    if ($LASTEXITCODE -ne 0) {
      Write-Warning "Isolated teardown failed for $Project. Check Docker before retrying."
      $ExitCode = 1
    }
  }
}

exit $ExitCode
