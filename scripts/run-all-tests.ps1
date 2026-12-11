param(
    [switch]$IncludeLiveE2E
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot '..')

if ($IncludeLiveE2E) {
    $e2eEnvPath = Join-Path $RepoRoot 'frontend\.env.e2e'
    if (Test-Path $e2eEnvPath) {
        Get-Content $e2eEnvPath | ForEach-Object {
            $trimmed = $_.Trim()
            if ($trimmed -and -not $trimmed.StartsWith('#') -and $trimmed.Contains('=')) {
                $parts = $trimmed.Split('=', 2)
                $key = $parts[0].Trim()
                $val = $parts[1].Trim()
                if ($key -and -not (Test-Path "Env:$key")) {
                    Set-Item -Path "Env:$key" -Value $val
                }
            }
        }
    }
}

Write-Host '=== 1/5 Backend pytest ===' -ForegroundColor Cyan
Push-Location (Join-Path $RepoRoot 'backend')
if ($IncludeLiveE2E) {
    & .\.venv\Scripts\python.exe -m pytest
} else {
    & .\.venv\Scripts\python.exe -m pytest -m "not live_supabase"
}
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
