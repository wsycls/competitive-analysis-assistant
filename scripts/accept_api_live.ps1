# API Live Acceptance Test
# Requires: venv with uvicorn, fastapi
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File scripts/accept_api_live.ps1

$ErrorActionPreference = "Stop"
$script:Failures = @()

function Write-Step { param($msg) Write-Host "  $msg" }
function Fail { param($msg) $script:Failures += $msg; Write-Host "  [FAIL] $msg" -ForegroundColor Red }

# ── Locate project root and venv Python ──
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$venvPython = Join-Path $projectRoot ".venv\Scripts\python.exe"

Write-Host "=== Project root: $projectRoot"
Write-Host "=== Venv Python:  $venvPython"

if (-not (Test-Path $venvPython)) {
    Write-Host "[FAIL] venv Python not found: $venvPython" -ForegroundColor Red
    Write-Host "  Create venv: python -m venv .venv"
    Write-Host "  Install deps: .venv\Scripts\pip install fastapi uvicorn pydantic python-multipart openpyxl"
    exit 1
}
Write-Step "venv Python exists"

# ── Verify uvicorn ──
Write-Host "`n=== Checking uvicorn ==="
$uvVer = & $venvPython -m uvicorn --version 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "[FAIL] uvicorn not available: $uvVer" -ForegroundColor Red
    exit 1
}
Write-Step "uvicorn $uvVer"

$PORT = 18723
$BASE = "http://127.0.0.1:${PORT}/api/v1"

# ── Start server ──
Write-Host "`n=== Starting uvicorn on port $PORT ==="
$proc = Start-Process -FilePath $venvPython `
    -ArgumentList "-m", "uvicorn", "api.app:app", "--host", "127.0.0.1", "--port", "$PORT" `
    -PassThru -WindowStyle Hidden -WorkingDirectory $projectRoot
Start-Sleep -Seconds 2

try {
    # ── Health check ──
    Write-Host "`n--- Health ---"
    $healthOk = $false
    for ($i = 0; $i -lt 15; $i++) {
        try {
            $r = Invoke-RestMethod -Uri "${BASE}/health" -TimeoutSec 2 -ErrorAction Stop
            if ($r.status -eq "ok") { Write-Step "health OK"; $healthOk = $true; break }
        } catch { Start-Sleep -Seconds 1 }
    }
    if (-not $healthOk) {
        Fail "health check failed — aborting remaining HTTP tests"
        throw "HEALTH_FAILED"
    }

    # ── Create workflow ──
    Write-Host "`n--- Create Workflow ---"
    $body = @{ description="ACCEPTANCE_TEST_FIXTURE_ONLY: PowerShell e2e test"; is_test_run=$true } | ConvertTo-Json
    $create = Invoke-RestMethod -Uri "${BASE}/workflows" -Method Post -Body $body -ContentType "application/json"
    $runId = $create.run_id
    $jobId = $create.job_id
    if (-not $runId) { Fail "run_id is empty in create response" }
    if (-not ($runId -match "^run-")) { Fail "run_id doesn't start with run-: $runId" }
    if (-not $jobId) { Fail "job_id is empty" }
    if (-not ($jobId -match "^job-")) { Fail "job_id doesn't start with job-: $jobId" }
    if ($create.workflow_status -ne "queued") { Fail "workflow_status != queued: $($create.workflow_status)" }
    Write-Step "run_id=$runId job_id=$jobId status=$($create.workflow_status)"

    # ── Poll job ──
    Write-Host "`n--- Poll Job ---"
    $jobSucceeded = $false
    for ($i = 0; $i -lt 60; $i++) {
        $job = Invoke-RestMethod -Uri "${BASE}/jobs/${jobId}" -TimeoutSec 2
        if (-not $job.run_id) { Fail "job.run_id is empty during polling (attempt $i)" }
        if ($job.run_id -ne $runId) { Fail "job.run_id ($($job.run_id)) != create.run_id ($runId)" }
        if ($job.status -eq "succeeded") { Write-Step "job succeeded"; $jobSucceeded = $true; break }
        if ($job.status -eq "failed") { Fail "job failed: $($job.error)"; break }
        Start-Sleep -Seconds 1
    }
    if (-not $jobSucceeded) { Fail "job did not succeed within timeout" }

    # ── Verify single run directory ──
    Write-Host "`n--- Single Run Directory ---"
    $runsDir = Join-Path $projectRoot "runs"
    $dirs = @(Get-ChildItem -Path $runsDir -Directory -Name | Where-Object { $_ -eq $runId })
    if ($dirs.Count -ne 1) { Fail "expected 1 run dir matching $runId, got $($dirs.Count)" }
    else { Write-Step "exactly 1 run directory: $runId" }

    # ── GET workflow status ──
    Write-Host "`n--- GET Workflow Status ---"
    $wf = Invoke-RestMethod -Uri "${BASE}/workflows/${runId}" -TimeoutSec 5
    if ($wf.run_id -ne $runId) { Fail "GET run_id mismatch: $($wf.run_id) != $runId" }
    if ($wf.workflow_status -ne "awaiting_human") { Fail "workflow_status != awaiting_human: $($wf.workflow_status)" }
    if ($wf.current_gate -ne "competitor_review") { Fail "current_gate != competitor_review: $($wf.current_gate)" }
    if ($wf.formal_complete -ne $false) { Fail "formal_complete should be false" }
    if ($wf.final -ne $false) { Fail "final should be false" }
    if ($wf.not_for_final_report -ne $true) { Fail "not_for_final_report should be true" }
    if ($wf.is_test_run -ne $true) { Fail "is_test_run should be true" }
    Write-Step "gate=$($wf.current_gate) status=$($wf.workflow_status)"

    # ── Wrong gate returns 409 ──
    Write-Host "`n--- Gate Mismatch 409 ---"
    try {
        $skipBody = @{ reason="test" } | ConvertTo-Json
        Invoke-RestMethod -Uri "${BASE}/workflows/${runId}/actions/skip-optional-data" -Method Post -Body $skipBody -ContentType "application/json" -TimeoutSec 5
        Fail "expected 409 GATE_MISMATCH but got 2xx"
    } catch {
        if ($_.Exception.Response.StatusCode.value__ -eq 409) {
            Write-Step "409 returned as expected"
        } else {
            Fail "expected 409, got $($_.Exception.Response.StatusCode.value__)"
        }
    }

    # ── Status read-only ──
    Write-Host "`n--- Status Read-Only ---"
    $wfPath = Join-Path (Join-Path (Join-Path $projectRoot "runs") $runId) "workflow_state.json"
    $hashBefore = (Get-FileHash -Path $wfPath -Algorithm SHA256).Hash
    for ($j = 0; $j -lt 3; $j++) {
        Invoke-RestMethod -Uri "${BASE}/workflows/${runId}" -TimeoutSec 5 | Out-Null
    }
    $hashAfter = (Get-FileHash -Path $wfPath -Algorithm SHA256).Hash
    if ($hashBefore -ne $hashAfter) { Fail "workflow_state.json modified by GET" }
    else { Write-Step "file hash unchanged" }

    # ── CLI consistency ──
    Write-Host "`n--- CLI Consistency ---"
    $cliJson = & $venvPython cli.py workflow-status --run-id $runId --json 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) {
        Fail "CLI workflow-status exited with code $LASTEXITCODE"
    } else {
        try {
            $cli = $cliJson | ConvertFrom-Json
            if ($null -eq $cli) {
                Fail "CLI output is null"
            } else {
                $compareFields = @("run_id","workflow_status","current_stage","current_gate",
                                   "progress_percent","is_test_run","formal_complete","final","not_for_final_report")
                foreach ($f in $compareFields) {
                    $apiVal = $wf.$f
                    $cliVal = $cli.$f
                    if ($null -eq $apiVal -and $null -eq $cliVal) { continue }
                    if ("$apiVal" -ne "$cliVal") {
                        Fail "CLI mismatch: $f API='$apiVal' CLI='$cliVal'"
                    }
                }
                Write-Step "API and CLI states match"
            }
        } catch {
            Fail "CLI JSON parse failed: $_"
        }
    }

    # ── Artifacts ──
    Write-Host "`n--- Artifacts ---"
    $arts = Invoke-RestMethod -Uri "${BASE}/workflows/${runId}/artifacts" -TimeoutSec 5
    if (-not $arts.artifacts) { Fail "artifacts is null" }
    $realArts = @($arts.artifacts | Where-Object { $null -ne $_ })
    if ($realArts.Count -eq 0) { Fail "artifact list is empty" }
    Write-Step "$($realArts.Count) artifacts"

    # ── Path traversal ──
    Write-Host "`n--- Path Traversal ---"
    try {
        Invoke-RestMethod -Uri "${BASE}/workflows/${runId}/artifacts/../../../etc/passwd" -TimeoutSec 5
        Fail "path traversal not rejected"
    } catch {
        $sc = $_.Exception.Response.StatusCode.value__
        if ($sc -eq 400 -or $sc -eq 404) {
            Write-Step "path traversal rejected (status=$sc)"
        } else {
            Fail "unexpected status for path traversal: $sc"
        }
    }

} catch {
    # Catch-all for unexpected exceptions
    if ($_.Exception.Message -ne "HEALTH_FAILED") {
        Fail "Unhandled exception: $($_.Exception.Message)"
    }
} finally {
    # ── Shutdown ──
    Write-Host "`n=== Shutting down server ==="
    if ($proc -and $proc.Id) {
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        Write-Step "uvicorn stopped"
    } else {
        Write-Step "no uvicorn process to stop"
    }
    Start-Sleep -Seconds 1
}

# ── Result ──
if ($script:Failures.Count -eq 0) {
    Write-Host "`n[RESULT] PASS" -ForegroundColor Green
    exit 0
} else {
    Write-Host "`n[RESULT] FAIL ($($script:Failures.Count) failures)" -ForegroundColor Red
    foreach ($f in $script:Failures) { Write-Host "  - $f" -ForegroundColor Red }
    exit 1
}
