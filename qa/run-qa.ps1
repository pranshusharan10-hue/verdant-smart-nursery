param(
  [ValidateSet("full", "quick", "cross-browser")]
  [string]$Suite = "full",
  [string]$Project = "verdant-qa",
  [switch]$KeepStack,
  [switch]$SkipUnit,
  [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$QaDir = $PSScriptRoot
$EnvFile = Join-Path $QaDir "qa.env"
$ComposeFile = Join-Path $RepoRoot "compose.yaml"
$ArtifactsDir = Join-Path $QaDir "artifacts"
$LogFile = Join-Path $ArtifactsDir "run.log"

New-Item -ItemType Directory -Force -Path $ArtifactsDir | Out-Null
Start-Transcript -Path $LogFile -Force | Out-Null

$ExitCode = 1
$StackStarted = $false

function Assert-PortFree([int]$Port) {
  $existing = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
  if ($existing) {
    throw "QA loopback port $Port is already in use; aborting to preserve running services."
  }
}

try {
  # Only this run's disposable resources may be removed by the finally block.
  if ($Project -cnotmatch '^verdant-qa(-[a-z0-9][a-z0-9-]*)?$') {
    throw "Choose verdant-qa or verdant-qa-<suffix> for an isolated run."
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

  $qaEnv = @{}
  Get-Content $EnvFile | ForEach-Object {
    if ($_ -match '^\s*([^#=]+)=(.+)\s*$') {
      $qaEnv[$matches[1].Trim()] = $matches[2].Trim()
    }
  }
  $ApiPort = [int]$qaEnv["API_PORT"]
  $WebPort = [int]$qaEnv["WEB_PORT"]

  Assert-PortFree $ApiPort
  Assert-PortFree $WebPort

  Write-Host "[QA] Validating isolated Compose configuration ($Project)..."
  $resolved = (docker compose -p $Project --env-file $EnvFile -f $ComposeFile config | Out-String)
  if ($LASTEXITCODE -ne 0) { throw "docker compose config failed" }
  if ($resolved -match "smart-nursery_nursery_data" -or $resolved -match "smart-nursery_default") {
    throw "Isolation check failed: resolved config references user's stack resources."
  }
  if ($resolved -notmatch "${Project}_nursery_data") {
    throw "Isolation check failed: expected throwaway volume ${Project}_nursery_data."
  }

  if (-not $SkipUnit) {
    if (-not $SkipBuild) {
      Write-Host "[QA] Building isolated simulator and API images before unit tests..."
      docker compose -p $Project --env-file $EnvFile -f $ComposeFile build simulator api
      if ($LASTEXITCODE -ne 0) { throw "Simulator/API image build failed" }
    }

    Write-Host "[QA] Running simulator unit tests..."
    docker compose -p $Project --env-file $EnvFile -f $ComposeFile run --rm --no-deps simulator python -m unittest -v
    if ($LASTEXITCODE -ne 0) { throw "Simulator unit tests failed" }

    Write-Host "[QA] Running API unit tests..."
    docker compose -p $Project --env-file $EnvFile -f $ComposeFile run --rm --no-deps api python -m unittest -v
    if ($LASTEXITCODE -ne 0) { throw "API unit tests failed" }

    Write-Host "[QA] Running frontend typecheck and production build..."
    npm run --prefix (Join-Path $RepoRoot "web") build
    if ($LASTEXITCODE -ne 0) { throw "Frontend typecheck/build failed" }
  }

  Write-Host "[QA] Typechecking QA Playwright suite..."
  npm run --prefix $QaDir typecheck
  if ($LASTEXITCODE -ne 0) { throw "QA TypeScript typecheck failed" }

  Write-Host "[QA] Starting isolated Compose stack ($Project) on API :$ApiPort / Web :$WebPort..."
  $StackStarted = $true
  $upArgs = @("compose", "-p", $Project, "--env-file", $EnvFile, "-f", $ComposeFile, "up", "-d", "--wait")
  if (-not $SkipBuild) { $upArgs += "--build" }
  & docker @upArgs
  if ($LASTEXITCODE -ne 0) { throw "Failed to start isolated QA Compose stack" }

  Write-Host "[QA] Verifying DB migrations and retention on disposable databases..."
  docker compose -p $Project --env-file $EnvFile -f $ComposeFile exec -T api python verify_db.py
  if ($LASTEXITCODE -ne 0) { throw "DB migration/retention verification failed" }

  docker compose -p $Project --env-file $EnvFile -f $ComposeFile exec -T api python -m retention --dry-run
  if ($LASTEXITCODE -ne 0) { throw "Retention dry-run CLI check failed" }

  Write-Host "[QA] Warming isolated DB with initial readings (~10s)..."
  Start-Sleep -Seconds 10

  $env:QA_PROJECT = $Project
  $env:QA_ENV_FILE = $EnvFile
  $env:QA_COMPOSE_FILE = $ComposeFile
  $env:QA_API_URL = "http://127.0.0.1:$ApiPort"
  $env:QA_BASE_URL = "http://127.0.0.1:$WebPort"

  Write-Host "[QA] Running Playwright suite: $Suite"
  if ($Suite -eq "quick") {
    npm run --prefix $QaDir test:quick
  } elseif ($Suite -eq "cross-browser") {
    npm run --prefix $QaDir test:all-browsers
  } else {
    npm run --prefix $QaDir test
  }
  $ExitCode = $LASTEXITCODE
}
catch {
  Write-Host "[QA ERROR] $($_.Exception.Message)" -ForegroundColor Red
  if ($StackStarted -and $ExitCode -ne 0) {
    docker compose -p $Project --env-file $EnvFile -f $ComposeFile logs --tail=40 api simulator web 2>&1 | Out-File (Join-Path $ArtifactsDir "compose-failure.log")
  }
  $ExitCode = 1
}
finally {
  if ($StackStarted -and -not $KeepStack) {
    Write-Host "[QA] Tearing down isolated QA stack ($Project) and throwaway volume..."
    docker compose -p $Project --env-file $EnvFile -f $ComposeFile down -v
    if ($LASTEXITCODE -ne 0) {
      Write-Warning "Isolated teardown failed for $Project. Check Docker before retrying."
      $ExitCode = 1
    }
  }
  Stop-Transcript | Out-Null
}

exit $ExitCode
