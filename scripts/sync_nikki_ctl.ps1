param(
    [switch]$CheckOnly,
    [switch]$SkipBuild,
    [string]$DistExe = "dist\Nikki_Slim\_internal\nikki-ctl.exe"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$NativeManifest = Join-Path $RepoRoot "native\Cargo.toml"
$ReleaseExe = Join-Path $RepoRoot "native\target\release\nikki-ctl.exe"
$TargetExe = if ([System.IO.Path]::IsPathRooted($DistExe)) { $DistExe } else { Join-Path $RepoRoot $DistExe }

Write-Host "=== Nikki Wave 5A / Phase 5D Binary Sync & Check ==="
Write-Host "Release exe : $ReleaseExe"
Write-Host "Dist exe    : $TargetExe"

$running = Get-Process -ErrorAction SilentlyContinue | Where-Object {
    $_.ProcessName -match "^nikki" -or $_.ProcessName -eq "nikki-ctl"
}
if ($running) {
    Write-Warning ("Running Nikki processes detected: " + (($running | ForEach-Object { "$($_.ProcessName)($($_.Id))" }) -join ", "))
    if (-not $CheckOnly) {
        throw "Close Nikki before rebuilding/copying nikki-ctl.exe (otherwise linking or copy hits Access Denied)."
    }
}

if (-not $CheckOnly -and -not $SkipBuild) {
    Write-Host "`n[1/4] Building release nikki-ctl.exe (compiles #[cfg(windows)] UIA patterns + Wave 5A)..."
    cargo build --release --manifest-path $NativeManifest -p nikki-ctl
    if ($LASTEXITCODE -ne 0) {
        throw "cargo build --release -p nikki-ctl failed with exit code $LASTEXITCODE"
    }
}

if (-not (Test-Path $ReleaseExe)) {
    Write-Warning "Release binary not found at $ReleaseExe."
    exit $(if ($CheckOnly) { 0 } else { 1 })
}

if (-not $CheckOnly) {
    Write-Host "[2/4] Copying release binary to $TargetExe..."
    $targetDir = Split-Path -Parent $TargetExe
    if (-not (Test-Path $targetDir)) {
        New-Item -ItemType Directory -Path $targetDir | Out-Null
    }
    Copy-Item -Path $ReleaseExe -Destination $TargetExe -Force
}

Write-Host "[3/4] Verifying SHA-256..."
$relHash = (Get-FileHash -Algorithm SHA256 -Path $ReleaseExe).Hash
Write-Host "  release SHA-256: $relHash"
if (Test-Path $TargetExe) {
    $distHash = (Get-FileHash -Algorithm SHA256 -Path $TargetExe).Hash
    Write-Host "  dist    SHA-256: $distHash"
    if ($relHash -ne $distHash) {
        Write-Warning "SHA-256 mismatch between release and dist nikki-ctl.exe!"
        if (-not $CheckOnly) { exit 2 }
    } else {
        Write-Host "  SHA-256 MATCH"
    }
} else {
    Write-Warning "Dist binary missing at $TargetExe"
}

Write-Host "[4/4] Probing sidecar ping features..."
$probeExe = if (Test-Path $TargetExe) { $TargetExe } else { $ReleaseExe }
$pingJson = '{"id":"sync-check","op":"ping","args":{}}' + "`n" + '{"id":"sync-bye","op":"shutdown","args":{}}' + "`n"
$respLines = $pingJson | & $probeExe
$firstLine = ($respLines | Where-Object { $_ -match '"sync-check"' } | Select-Object -First 1)
if (-not $firstLine) {
    throw "No ping response received from $probeExe"
}
$resp = $firstLine | ConvertFrom-Json
$features = @($resp.result.features)
Write-Host ("  version  : " + $resp.result.version)
Write-Host ("  features : " + ($features -join ", "))

$expected = @("read_text", "blank_frame_fallback", "lock_watchdog", "ime_helper", "clipboard_formats", "grid_table", "window_pattern", "text_selection")
$missing = @($expected | Where-Object { $features -notcontains $_ })
if ($missing.Count -gt 0) {
    Write-Warning ("Missing expected feature flag(s): " + ($missing -join ", "))
} else {
    Write-Host "  ALL EXPECTED FEATURES PRESENT"
}

Write-Host @"

Live Desktop Checklist (Issue 0.2):
  1. "open paint and draw a house" (Pencil selected, house drawn, single observe_and_capture)
  2. "open paint and draw a house in red" (Color 1 -> Red selected, house drawn)
  3. Paint -> Notepad -> return to SAME Paint (with 2 Paint windows open)
  4. Unlisted normal third-party app opens/clicks OK; regedit & password managers stay blocked
  5. Moving mouse during a task keeps it PAUSED until manual Resume
  6. Simple mode Pause/Resume + Past Tasks "Resume selected task"
  7. Terminal command output verification (Rust read_text)
  8. Save As (#32770) filename readback (Rust read_text)
"@
