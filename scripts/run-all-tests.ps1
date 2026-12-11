param(
    [switch]$IncludeLiveE2E
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot '..')

Write-Host '=== 1/5 Backend pytest ===' -ForegroundColor Cyan
Push-Location (Join-Path $RepoRoot 'backend')
& .\.venv\Scripts\python.exe -m pytest
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }
Pop-Location

Write-Host '=== 2/5 Frontend Lint (oxlint) ===' -ForegroundColor Cyan
Push-Location (Join-Path $RepoRoot 'frontend')
npm run lint
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }

Write-Host '=== 3/5 Frontend Unit/Integration Tests (Vitest) ===' -ForegroundColor Cyan
npm test
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }

Write-Host '=== 4/5 Frontend Production Build ===' -ForegroundColor Cyan
npm run build
if ($LASTEXITCODE -ne 0) { Pop-Location; exit $LASTEXITCODE }

Write-Host '=== 5/5 Playwright Chromium E2E Tests ===' -ForegroundColor Cyan
if ($IncludeLiveE2E) {
    npm run test:e2e
} else {
    npm run test:e2e:mocked
}
$e2eExit = $LASTEXITCODE
Pop-Location
exit $e2eExit
