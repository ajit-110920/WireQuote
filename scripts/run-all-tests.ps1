param(
    [switch]$IncludeLiveE2E,
    [int]$TimeoutSeconds = 1200
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot '..')
$OverallWatch = [System.Diagnostics.Stopwatch]::StartNew()

function Stop-ProcessTreeSafely {
    param([int]$ProcessId)
    if ($ProcessId -le 0) { return }
    try {
        $null = & taskkill.exe /PID $ProcessId /T /F 2>$null
    } catch {
        # Process may have already exited
    }
}

function Invoke-StageWithDeadline {
    param(
        [string]$Label,
        [string]$WorkingDirectory,
        [string]$FilePath,
        [string[]]$ArgumentList
    )

    $remainingSeconds = $TimeoutSeconds - [int][Math]::Floor($OverallWatch.Elapsed.TotalSeconds)
    if ($remainingSeconds -le 0) {
        Write-Error "Overall execution deadline (${TimeoutSeconds}s) exceeded before starting: $Label"
        exit 124
    }

    Write-Host $Label -ForegroundColor Cyan
    $outFile = [System.IO.Path]::GetTempFileName()
    $errFile = [System.IO.Path]::GetTempFileName()

    $argString = ($ArgumentList | ForEach-Object {
        if ($_ -match '\s|"') {
            '"' + ($_ -replace '"', '\"') + '"'
        } else {
            $_
        }
    }) -join ' '

    $proc = $null
    try {
        $proc = Start-Process `
            -FilePath $FilePath `
            -ArgumentList $argString `
            -WorkingDirectory $WorkingDirectory `
            -RedirectStandardOutput $outFile `
            -RedirectStandardError $errFile `
            -NoNewWindow `
            -PassThru
        # Access Handle immediately so Windows PowerShell 5.1 populates ExitCode reliably
        $null = $proc.Handle

        while (-not $proc.WaitForExit(500)) {
            if ($OverallWatch.Elapsed.TotalSeconds -ge $TimeoutSeconds) {
                Write-Warning "Stage '$Label' exceeded overall ${TimeoutSeconds}s deadline. Terminating child process tree (PID $($proc.Id))..."
                Stop-ProcessTreeSafely -ProcessId $proc.Id
                if (Test-Path $outFile) { Get-Content -Path $outFile -ErrorAction SilentlyContinue }
                if (Test-Path $errFile) { Get-Content -Path $errFile -ErrorAction SilentlyContinue | Write-Error }
                exit 124
            }
        }

        $proc.WaitForExit()
        $exitCode = $proc.ExitCode
        if (Test-Path $outFile) {
            Get-Content -Path $outFile -ErrorAction SilentlyContinue | ForEach-Object { [Console]::Out.WriteLine($_) }
        }
        if (Test-Path $errFile) {
            $errLines = Get-Content -Path $errFile -ErrorAction SilentlyContinue
            if ($errLines) {
                $errLines | ForEach-Object { [Console]::Error.WriteLine($_) }
            }
        }

        if ($null -eq $exitCode -or $exitCode -ne 0) {
            exit $(if ($null -eq $exitCode) { 1 } else { $exitCode })
        }
    } finally {
        if ($proc -and -not $proc.HasExited) {
            Stop-ProcessTreeSafely -ProcessId $proc.Id
        }
        if ($proc) { $proc.Dispose() }
        Remove-Item -Path $outFile, $errFile -Force -ErrorAction SilentlyContinue
    }
}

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

$backendDir = Join-Path $RepoRoot 'backend'
$backendPython = Join-Path $backendDir '.venv\Scripts\python.exe'
$frontendDir = Join-Path $RepoRoot 'frontend'
$cmdExe = $env:ComSpec

if (-not $IncludeLiveE2E) {
  Invoke-StageWithDeadline -Label '=== 1/5 Backend pytest ===' -WorkingDirectory $backendDir -FilePath $backendPython -ArgumentList @('-m', 'pytest', '-m', 'not live_supabase and not live_ai')
  Invoke-StageWithDeadline -Label '=== 2/5 Frontend Lint (oxlint) ===' -WorkingDirectory $frontendDir -FilePath $cmdExe -ArgumentList @('/c', 'npm', 'run', 'lint')
  Invoke-StageWithDeadline -Label '=== 3/5 Frontend Unit/Integration Tests (Vitest) ===' -WorkingDirectory $frontendDir -FilePath $cmdExe -ArgumentList @('/c', 'npm', 'test')
  Invoke-StageWithDeadline -Label '=== 4/5 Frontend Production Build ===' -WorkingDirectory $frontendDir -FilePath $cmdExe -ArgumentList @('/c', 'npm', 'run', 'build')
  Invoke-StageWithDeadline -Label '=== 5/5 Playwright Chromium E2E Tests ===' -WorkingDirectory $frontendDir -FilePath $cmdExe -ArgumentList @('/c', 'npm', 'run', 'test:e2e:mocked')
} else {
  Invoke-StageWithDeadline -Label '=== 1/7 Backend pytest (offline) ===' -WorkingDirectory $backendDir -FilePath $backendPython -ArgumentList @('-m', 'pytest', '-m', 'not live_supabase and not live_ai')
  Invoke-StageWithDeadline -Label '=== 2/7 Frontend Lint (oxlint) ===' -WorkingDirectory $frontendDir -FilePath $cmdExe -ArgumentList @('/c', 'npm', 'run', 'lint')
  Invoke-StageWithDeadline -Label '=== 3/7 Frontend Unit/Integration Tests (Vitest) ===' -WorkingDirectory $frontendDir -FilePath $cmdExe -ArgumentList @('/c', 'npm', 'test')
  Invoke-StageWithDeadline -Label '=== 4/7 Frontend Production Build ===' -WorkingDirectory $frontendDir -FilePath $cmdExe -ArgumentList @('/c', 'npm', 'run', 'build')
  Invoke-StageWithDeadline -Label '=== 5/7 Backend Live pytest (all live_supabase suites) ===' -WorkingDirectory $backendDir -FilePath $backendPython -ArgumentList @('-m', 'pytest', '-m', 'live_supabase and not live_ai')
  Invoke-StageWithDeadline -Label '=== 6/7 Playwright Chromium Mocked E2E Tests ===' -WorkingDirectory $frontendDir -FilePath $cmdExe -ArgumentList @('/c', 'npx', 'playwright', 'test', '--project=chromium-mocked', '--workers=1')
  Invoke-StageWithDeadline -Label '=== 7/7 Playwright Chromium Live E2E Tests ===' -WorkingDirectory $frontendDir -FilePath $cmdExe -ArgumentList @('/c', 'npx', 'playwright', 'test', '--project=chromium-live', '--workers=1')
}

Write-Host ("All stages passed in {0:n1}s." -f $OverallWatch.Elapsed.TotalSeconds) -ForegroundColor Green
exit 0
