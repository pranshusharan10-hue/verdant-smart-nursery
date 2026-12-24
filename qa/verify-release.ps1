# Fresh-checkout entry point. All services use an isolated project and database.
$ErrorActionPreference = "Stop"
$Repo = Split-Path -Parent $PSScriptRoot
$Project = "verdant-qa-" + [guid]::NewGuid().ToString("N").Substring(0, 10)

docker info --format '{{.ServerVersion}}'
if ($LASTEXITCODE -ne 0) { throw "Start Docker Desktop with Linux containers and retry." }
foreach ($dir in @("web", "qa")) {
  Push-Location (Join-Path $Repo $dir)
  try {
    npm ci
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed in $dir" }
  } finally { Pop-Location }
}
Push-Location $PSScriptRoot
try {
  npx playwright install chromium firefox webkit
  if ($LASTEXITCODE -ne 0) { throw "Playwright browser installation failed." }
  & (Join-Path $PSScriptRoot "run-qa.ps1") -Project $Project -Suite cross-browser
  if ($LASTEXITCODE -ne 0) { throw "QA failed. See qa/artifacts/run.log and the Playwright report." }
} finally { Pop-Location }
Write-Host "Release checks passed. Review qa/artifacts/playwright-report/index.html."
