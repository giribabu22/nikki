param(
    [Parameter(Mandatory = $true)][string]$OldSetup,
    [Parameter(Mandatory = $true)][string]$NewSetup,
    [Parameter(Mandatory = $true)][string]$OldVersion,
    [Parameter(Mandatory = $true)][string]$NewVersion,
    [Parameter(Mandatory = $true)][string]$OutDir
)
$ErrorActionPreference = "Stop"
if ($env:GITHUB_ACTIONS -ne "true") { throw "The install matrix installs the real Nikki and only runs on a clean GitHub Actions runner." }

$Repo = (Resolve-Path "$PSScriptRoot\..\..").Path
$Helper = "$Repo\scripts\ci\p6_ci_helper.py"
$UserRoot = "$env:LOCALAPPDATA\Nikki"
$Data = "$UserRoot\data"
$AppIdKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{D1A2E3B4-5C6D-7E8F-9A0B-1C2D3E4F5A6C}_is1"
$AppIdKeyLM = "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{D1A2E3B4-5C6D-7E8F-9A0B-1C2D3E4F5A6C}_is1"
$Results = "$OutDir\results.tsv"
$Skip = @("*.log", "*.log.*", "data\nikki.db", "data\nikki.db-wal", "data\nikki.db-shm", "data\nikki.lock",
          "data\backups\*", "data\crashes\*", "data\updater.json", "data\update_pending.json", "data\logs\*",
          "data\debug\*", "data\*.corrupt.*", "data\history\*", "data\journal\*.jsonl", "data\*.pre_rollback.*",
          "cache\*", "packages\*", "bootstrap.log", "data\conversation*.jsonl", "data\digests\*", "data\nikki-self-check*")
New-Item -ItemType Directory -Force $OutDir | Out-Null
Set-Content -LiteralPath $Results -Value "phase`tcheck`tresult`tdetail" -Encoding utf8
$script:Fails = 0

function Write-Result([string]$phase, [string]$check, $ok, [string]$detail = "") {
    if (-not $ok) { $script:Fails++ }
    $line = "{0}`t{1}`t{2}`t{3}" -f $phase, $check, $(if ($ok) { "PASS" } else { "FAIL" }), ($detail -replace "[`r`n`t]+", " ")
    Add-Content -LiteralPath $Results -Value $line -Encoding utf8
    Write-Host $line
    if (-not $ok -and $env:GITHUB_ACTIONS) { Write-Host "::error::$($line -replace "`t", " | ")" }
}

function Invoke-Helper([string[]]$argv) {
    $out = & python -I $Helper @argv
    if ($LASTEXITCODE -ne 0) { throw "helper $($argv[0]) failed rc=$LASTEXITCODE" }
    return ($out | Select-Object -Last 1 | ConvertFrom-Json)
}

function Get-InstallDir {
    $reg = Get-ItemProperty $AppIdKey -ErrorAction SilentlyContinue
    if ($null -eq $reg) { return $null }
    return $reg.InstallLocation.TrimEnd('\')
}

function Get-DisplayVersion { (Get-ItemProperty $AppIdKey -ErrorAction SilentlyContinue).DisplayVersion }

function Get-TreeHashes([string]$root) {
    $map = @{}
    if (-not (Test-Path -LiteralPath $root)) { return $map }
    Get-ChildItem -LiteralPath $root -Recurse -File -Force | ForEach-Object {
        $rel = $_.FullName.Substring($root.Length).TrimStart('\')
        $drop = $false
        foreach ($p in $Skip) { if ($rel -like $p) { $drop = $true } }
        if (-not $drop) { $map[$rel] = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }
    }
    return $map
}

function Compare-Hashes($a, $b) {
    $diff = @()
    foreach ($k in $a.Keys) { if (-not $b.ContainsKey($k)) { $diff += "missing:$k" } elseif ($a[$k] -ne $b[$k]) { $diff += "changed:$k" } }
    return $diff
}

function Invoke-Setup([string]$exe, [string]$name) {
    $p = Start-Process -FilePath $exe -ArgumentList @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/LOG=`"$OutDir\setup_$name.log`"") -PassThru -Wait
    return $p.ExitCode
}

function Invoke-Uninstall([string]$name) {
    $dir = Get-InstallDir
    $p = Start-Process -FilePath "$dir\unins000.exe" -ArgumentList @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=`"$OutDir\uninstall_$name.log`"") -PassThru -Wait
    $deadline = (Get-Date).AddSeconds(180)
    while ((Get-Date) -lt $deadline -and ((Test-Path -LiteralPath "$dir\Nikki.exe") -or (Test-Path $AppIdKey))) { Start-Sleep -Seconds 1 }
    return @{ rc = $p.ExitCode; dir = $dir }
}

function Invoke-Nikki([string[]]$argv, [int]$timeoutSec = 180) {
    $p = Start-Process -FilePath "$(Get-InstallDir)\Nikki.exe" -ArgumentList $argv -PassThru
    if (-not $p.WaitForExit($timeoutSec * 1000)) { & taskkill.exe /T /F /PID $p.Id | Out-Null; Start-Sleep -Seconds 3; return -999 }
    return $p.ExitCode
}

function Invoke-SelfCheck([string]$name) {
    $out = "$OutDir\selfcheck_$name.json"
    $rc = Invoke-Nikki @("--self-check", "--self-check-out", "`"$out`"")
    $json = if (Test-Path -LiteralPath $out) { Get-Content -LiteralPath $out -Raw -Encoding utf8 | ConvertFrom-Json } else { $null }
    return @{ rc = $rc; report = $json; path = $out }
}

$GuiEnv = @{
    QT_QPA_PLATFORM = "offscreen"; NIKKI_SILENT_MODE = "true"; NIKKI_AUTO_RESTART = "false"; NIKKI_DEBUG = "true"
    HF_HUB_OFFLINE = "1"; NIKKI_PROACTIVE_VISION = "false"; NIKKI_WAKE_WORD = "false"; NIKKI_CRASH_REPORTS = "false"
    NIKKI_PERFORMANCE_PROFILE = "low"; NIKKI_LLM_BACKEND = "cloud"; NIKKI_LLM_BASE_URL = ""
    NIKKI_AI_FIRST = "false"; NIKKI_SMOLLM = "false"; NIKKI_STT_DEVICE = "cpu"; NIKKI_OPEN_APP = "false"
    NIKKI_UI_AUTOMATION = "false"; NIKKI_APP_AWARENESS = "false"; NIKKI_ACTIVITY_INSIGHTS = "false"
    NIKKI_EMBED_RECALL = "false"; NIKKI_LOCAL_API = "false"; NIKKI_PASSIVE_MEMORY = "false"
    NIKKI_PRESENCE_SCAN = "false"; NIKKI_VOICE_INTERRUPT = "false"; NIKKI_CONVERSATION_MODE = "false"
}

function Start-NikkiGui([int]$seconds) {
    $saved = @{}
    foreach ($k in $GuiEnv.Keys) { $saved[$k] = [Environment]::GetEnvironmentVariable($k) }
    try {
        foreach ($k in $GuiEnv.Keys) { [Environment]::SetEnvironmentVariable($k, $GuiEnv[$k]) }
        $p = Start-Process -FilePath "$(Get-InstallDir)\Nikki.exe" -PassThru
    } finally {
        foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k]) }
    }
    $exited = $p.WaitForExit($seconds * 1000)
    $info = @{ pid = $p.Id; exited_early = $exited; exit_code = $(if ($exited) { $p.ExitCode } else { $null }) }
    if (-not $exited) {
        Get-CimInstance Win32_Process -Filter "ParentProcessId=$($p.Id)" | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
        Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 3
    }
    return $info
}

function Get-LogText { (Get-ChildItem -LiteralPath $Data -Recurse -Filter "*.log" -ErrorAction SilentlyContinue | ForEach-Object { Get-Content -LiteralPath $_.FullName -Raw -ErrorAction SilentlyContinue }) -join "`n" }

function Skip-FirstRun {
    New-Item -ItemType Directory -Force $Data | Out-Null
    foreach ($m in @("setup_done.json", "onboarding_done.json")) { '{"done": true, "at": "2026-12-26T00:00:00"}' | Set-Content -LiteralPath "$Data\$m" -Encoding ascii }
    '{"done": false, "notes": "skipped by ci", "python": "ci"}' | Set-Content -LiteralPath "$UserRoot\bootstrap_done.json" -Encoding ascii
}

$P = "0-preflight"
$os = Get-CimInstance Win32_OperatingSystem
Write-Result $P "runner-os(info)" $true "$($os.Caption) $($os.Version) build $($os.BuildNumber)"
Write-Result $P "no-nikki-installed-hkcu" (-not (Test-Path $AppIdKey))
Write-Result $P "no-nikki-installed-hklm" (-not (Test-Path $AppIdKeyLM))
Write-Result $P "no-user-data-folder" (-not (Test-Path -LiteralPath $UserRoot)) $UserRoot
foreach ($s in @($OldSetup, $NewSetup)) { Write-Result $P "setup-present:$([IO.Path]::GetFileName($s))" (Test-Path -LiteralPath $s) ("sha256=" + (Get-FileHash -LiteralPath $s).Hash) }

$P = "1-fresh-install-$NewVersion"
$rc = Invoke-Setup $NewSetup "fresh_new"
Write-Result $P "setup-rc" ($rc -eq 0) "rc=$rc"
Write-Result $P "registered-version" ((Get-DisplayVersion) -eq $NewVersion) "DisplayVersion=$(Get-DisplayVersion) dir=$(Get-InstallDir)"
foreach ($n in @(".env", "data", ".browser_profile", "portable.txt")) { Write-Result $P "not-shipped:$n" (-not (Test-Path -LiteralPath "$(Get-InstallDir)\$n")) }
$sc = Invoke-SelfCheck "fresh_new_before_start"
Write-Result $P "self-check" ($sc.rc -eq 0 -and $sc.report.app_version -eq $NewVersion) "rc=$($sc.rc) app_version=$($sc.report.app_version) root=$($sc.report.paths.writable_root)"
Skip-FirstRun
$gui = Start-NikkiGui 90
Write-Result $P "gui-ran-90s" (-not $gui.exited_early) ("exit=" + $gui.exit_code)
Write-Result $P "db-created" (Test-Path -LiteralPath "$Data\nikki.db")
$sc = Invoke-SelfCheck "fresh_new_after_start"
$schema = ($sc.report.checks.database.schema.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value.state)" }) -join " "
Write-Result $P "db-schema-current" ($sc.report.checks.database.ok -and $schema -notmatch "pending|drift|newer") $schema
$rows = Invoke-Helper @("count", "$Data\nikki.db")
Write-Result $P "reminders-has-retry_anchor" $rows.reminders_has_retry_anchor ($rows | ConvertTo-Json -Compress)
Write-Result $P "no-background-step-failures" (([regex]::Matches((Get-LogText), "background_step_failed")).Count -eq 0)
$un = Invoke-Uninstall "fresh_new"
Write-Result $P "uninstall-rc" ($un.rc -eq 0) "rc=$($un.rc)"
Write-Result $P "uninstall-removed-program" (-not (Test-Path -LiteralPath "$($un.dir)\Nikki.exe") -and -not (Test-Path $AppIdKey))
Write-Result $P "uninstall-kept-db" (Test-Path -LiteralPath "$Data\nikki.db")
Remove-Item -LiteralPath $UserRoot -Recurse -Force
Write-Result $P "reset-to-clean(info)" (-not (Test-Path -LiteralPath $UserRoot))

$P = "2-install-old-$OldVersion"
$rc = Invoke-Setup $OldSetup "install_old"
Write-Result $P "setup-rc" ($rc -eq 0) "rc=$rc"
Write-Result $P "registered-version" ((Get-DisplayVersion) -eq $OldVersion) "DisplayVersion=$(Get-DisplayVersion)"
Skip-FirstRun
$gui = Start-NikkiGui 90
Write-Result $P "old-gui-ran-90s" (-not $gui.exited_early) ("exit=" + $gui.exit_code)
Write-Result $P "old-db-created" (Test-Path -LiteralPath "$Data\nikki.db")
$key = (Invoke-Helper @("key")).key
New-Item -ItemType Directory -Force "$Data\memory", "$Data\journal", "$UserRoot\.browser_profile" | Out-Null
"NIKKI_OWNER_NAME=CI User`nNIKKI_LLM_API_KEY=$key`nNIKKI_HUD_PINNED=true`nNIKKI_UI_APPS=notepad,explorer`n" | Set-Content -LiteralPath "$UserRoot\.env" -Encoding utf8
'{"shell": false, "files": true}' | Set-Content -LiteralPath "$Data\permissions.json" -Encoding ascii
'{"event": "remember the blue mug"}' | Set-Content -LiteralPath "$Data\memory\events.jsonl" -Encoding ascii
"dear diary $([char]0x00FC)" | Set-Content -LiteralPath "$Data\journal\2026-12-26.md" -Encoding utf8
"cookie" | Set-Content -LiteralPath "$UserRoot\.browser_profile\Cookies" -Encoding ascii
$seeded = Invoke-Helper @("seed", "$Data\nikki.db")
Write-Result $P "db-seeded(memories,episodic,3 reminders)" ($seeded.seed_found -and $seeded.reminders_seeded_intact) ($seeded | ConvertTo-Json -Compress)
$drift = Invoke-Helper @("drift", "$Data\nikki.db")
Write-Result $P "F-09-drift-recreated(retry_anchor dropped)" ($drift.dropped_retry_anchor -and -not $drift.reminders_has_retry_anchor) ($drift | ConvertTo-Json -Compress)
$seedHashes = Get-TreeHashes $UserRoot
$seedHashes.GetEnumerator() | Sort-Object Name | ForEach-Object { "$($_.Name)`t$($_.Value)" } | Set-Content -LiteralPath "$OutDir\seeded_hashes.tsv" -Encoding utf8
Write-Result $P "user-files-seeded" ($seedHashes.Count -ge 6) "$($seedHashes.Count) files"

$P = "3-upgrade-$OldVersion-to-$NewVersion"
$flow = Invoke-Helper @("update", $Data, $NewSetup, $OldSetup, $OldVersion, $NewVersion)
Write-Result $P "backup-verified-with-db" ($flow.backup_files -ge 5 -and $flow.backup_has_db) "$($flow.backup_files) files"
Write-Result $P "backup-excludes-secrets" ($flow.backup_has_secrets -eq $false)
Write-Result $P "pending-marker-written" ($flow.marker -eq $true)
Write-Result $P "installer-upgraded" ((Get-DisplayVersion) -eq $NewVersion) "DisplayVersion=$(Get-DisplayVersion)"
$mid = Get-TreeHashes $UserRoot
$diff = Compare-Hashes $seedHashes $mid
Write-Result $P "installer-left-user-files-byte-identical" ($diff.Count -eq 0) ($diff -join ",")
$drift = Invoke-Helper @("drift", "$Data\nikki.db")
Write-Result $P "F-09-drift-recreated-after-backup-repaired-it" (-not $drift.reminders_has_retry_anchor)
$sc = Invoke-SelfCheck "after_upgrade_before_start"
Write-Result $P "self-check" ($sc.rc -eq 0 -and $sc.report.app_version -eq $NewVersion) "app_version=$($sc.report.app_version)"
Write-Result $P "self-check-shows-F-09-drift-before-start" ($sc.report.checks.database.schema.reminders.state -eq "drift") "reminders=$($sc.report.checks.database.schema.reminders.state)"
Write-Result $P "self-check-never-prints-secret" (-not ((Get-Content -LiteralPath $sc.path -Raw) -match [regex]::Escape($key)))
$gui = Start-NikkiGui 120
Write-Result $P "new-gui-ran-120s" (-not $gui.exited_early) ("exit=" + $gui.exit_code)
$state = Get-Content -LiteralPath "$Data\updater.json" -Raw | ConvertFrom-Json
Write-Result $P "update-settled-applied" ($state.last_update.status -eq "applied" -and -not (Test-Path -LiteralPath "$Data\update_pending.json")) "status=$($state.last_update.status)"
Write-Result $P "rollback-point-recorded" ($state.previous_version -eq $OldVersion) "previous=$($state.previous_version)"
$rows = Invoke-Helper @("count", "$Data\nikki.db")
$rows | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath "$OutDir\db_after_upgrade.json" -Encoding utf8
Write-Result $P "db-rows-preserved" ($rows.integrity -eq "ok" -and $rows.seed_found -and $rows.reminders_seeded_intact) ($rows | ConvertTo-Json -Compress -Depth 5)
Write-Result $P "F-09-retry_anchor-repaired-by-frozen-app" $rows.reminders_has_retry_anchor
Write-Result $P "pending-reminder-still-pending" ($rows.reminders."p6ci-pending".status -eq "pending")
Write-Result $P "completed-reminder-still-acknowledged" ($rows.reminders."p6ci-done".status -eq "acknowledged")
Write-Result $P "recurring-reminder-still-pending" ($rows.reminders."p6ci-recurring".status -eq "pending")
$sc = Invoke-SelfCheck "after_upgrade_after_start"
$schema = ($sc.report.checks.database.schema.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value.state)" }) -join " "
Write-Result $P "db-schema-current-after-start" ($schema -notmatch "pending|drift|newer") $schema
$log = Get-LogText
Write-Result $P "no-background-step-failures" (([regex]::Matches($log, "background_step_failed")).Count -eq 0)
Write-Result $P "no-retry_anchor-errors" ($log -notmatch "(?i)(KeyError[^\r\n]*retry_anchor|no such column[^\r\n]*retry_anchor|ERROR[^\r\n]*retry_anchor)")
$native = Get-Content -LiteralPath "$Data\crashes\native.log" -Raw -ErrorAction SilentlyContinue
Write-Result $P "no-crash-recorded" ($native -notmatch "Fatal|exception") ("native.log=" + ($native -replace "\s+", " ").Trim())
$envNow = Get-Content -LiteralPath "$UserRoot\.env" -Raw
Write-Result $P "key-moved-out-of-.env" ($envNow -match "(?m)^NIKKI_LLM_API_KEY=\s*$" -and -not $envNow.Contains($key))
Write-Result $P "other-.env-settings-kept" ($envNow -match "(?m)^NIKKI_OWNER_NAME=CI User" -and $envNow -match "(?m)^NIKKI_HUD_PINNED=true" -and $envNow -match "(?m)^NIKKI_UI_APPS=notepad,explorer")
$sec = Invoke-Helper @("secret", "$Data\secrets.json")
Write-Result $P "key-encrypted-and-decrypts" ($sec.store_exists -and $sec.decrypts_to_synthetic -and -not $sec.store_has_plaintext) ($sec | ConvertTo-Json -Compress)
$scan = Invoke-Helper @("scan", $UserRoot)
Write-Result $P "key-in-no-log-or-data-file" ($scan.files_with_secret.Count -eq 0) "scanned=$($scan.scanned) hits=$($scan.files_with_secret -join ',')"
Write-Result $P "migration-logged-by-name-only" ($log -match "Moved NIKKI_LLM_API_KEY")
$afterUpgrade = Get-TreeHashes $UserRoot

$P = "4-rollback-$NewVersion-to-$OldVersion"
$saved = $env:QT_QPA_PLATFORM; $env:QT_QPA_PLATFORM = "offscreen"; $env:NIKKI_SILENT_MODE = "true"; $env:NIKKI_LOCAL_API = "false"; $env:NIKKI_SMOLLM = "false"
$running = Start-Process -FilePath "$(Get-InstallDir)\Nikki.exe" -PassThru
$env:QT_QPA_PLATFORM = $saved; Remove-Item Env:NIKKI_SILENT_MODE, Env:NIKKI_LOCAL_API, Env:NIKKI_SMOLLM -ErrorAction SilentlyContinue
Start-Sleep -Seconds 45
$rc = Invoke-Nikki @("--rollback-update", "--no-launch")
Write-Result $P "rollback-refused-while-running" ($rc -eq 1) "rc=$rc"
Get-CimInstance Win32_Process -Filter "ParentProcessId=$($running.Id)" | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Stop-Process -Id $running.Id -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3
'{"shell": true, "files": true, "changed_after_update": true}' | Set-Content -LiteralPath "$Data\permissions.json" -Encoding ascii
$rc = Invoke-Nikki @("--rollback-update", "--restore-data", "--no-launch")
Write-Result $P "rollback-cli-rc" ($rc -eq 0) "rc=$rc"
$perm = Get-Content -LiteralPath "$Data\permissions.json" -Raw
Write-Result $P "data-restored-from-pre-update-backup" ($perm -match '"shell": false') $perm.Trim()
Write-Result $P "newer-data-kept-beside" ([bool](Get-ChildItem -LiteralPath $Data -Filter "permissions.json.pre_rollback.*"))
$rc = Invoke-Setup $OldSetup "rollback_old"
Write-Result $P "old-installer-downgrades" ($rc -eq 0 -and (Get-DisplayVersion) -eq $OldVersion) "rc=$rc version=$(Get-DisplayVersion)"
$oldKnowsUpdates = [version]$OldVersion -ge [version]"4.2.0"
if ($oldKnowsUpdates) {
    $sc = Invoke-SelfCheck "after_rollback"
    Write-Result $P "self-check-after-rollback" ($sc.rc -eq 0 -and $sc.report.app_version -eq $OldVersion) "app_version=$($sc.report.app_version)"
} else {
    Write-Result $P "self-check-after-rollback(info)" $true "$OldVersion has no --self-check"
}
$gui = Start-NikkiGui 90
Write-Result $P "old-gui-runs-on-rolled-back-data" (-not $gui.exited_early) ("exit=" + $gui.exit_code)
if ($oldKnowsUpdates) { Write-Result $P "rollback-settled" (-not (Test-Path -LiteralPath "$Data\update_pending.json")) }
$rows = Invoke-Helper @("count", "$Data\nikki.db")
$rows | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath "$OutDir\db_after_rollback.json" -Encoding utf8
Write-Result $P "db-rows-preserved" ($rows.integrity -eq "ok" -and $rows.seed_found -and $rows.reminders_seeded_intact) ($rows | ConvertTo-Json -Compress -Depth 5)
$sec = Invoke-Helper @("secret", "$Data\secrets.json")
Write-Result $P "key-still-decrypts-after-rollback" $sec.decrypts_to_synthetic
$envNow = Get-Content -LiteralPath "$UserRoot\.env" -Raw
Write-Result $P ".env-settings-kept-after-rollback" ($envNow -match "(?m)^NIKKI_OWNER_NAME=CI User" -and $envNow -match "(?m)^NIKKI_UI_APPS=notepad,explorer")
$native = Get-Content -LiteralPath "$Data\crashes\native.log" -Raw -ErrorAction SilentlyContinue
Write-Result $P "no-crash-recorded" ($native -notmatch "Fatal|exception") ("native.log=" + ($native -replace "\s+", " ").Trim())

$P = "5-reinstall-$NewVersion"
$before = Get-TreeHashes $UserRoot
$rc = Invoke-Setup $NewSetup "reinstall_new"
Write-Result $P "manual-upgrade-rc" ($rc -eq 0 -and (Get-DisplayVersion) -eq $NewVersion) "rc=$rc version=$(Get-DisplayVersion)"
$diff = Compare-Hashes $before (Get-TreeHashes $UserRoot)
Write-Result $P "installer-left-user-files-byte-identical" ($diff.Count -eq 0) ($diff -join ",")
$rc = Invoke-Setup $NewSetup "repair_same_version"
Write-Result $P "same-version-repair-rc" ($rc -eq 0 -and (Get-DisplayVersion) -eq $NewVersion) "rc=$rc"
$diff = Compare-Hashes $before (Get-TreeHashes $UserRoot)
Write-Result $P "repair-left-user-files-byte-identical" ($diff.Count -eq 0) ($diff -join ",")
$sc = Invoke-SelfCheck "after_reinstall"
Write-Result $P "self-check-after-reinstall" ($sc.rc -eq 0 -and $sc.report.app_version -eq $NewVersion) "app_version=$($sc.report.app_version)"
$gui = Start-NikkiGui 60
Write-Result $P "gui-ran-60s" (-not $gui.exited_early) ("exit=" + $gui.exit_code)
Write-Result $P "rollback-marker-settled" (-not (Test-Path -LiteralPath "$Data\update_pending.json"))
$rows = Invoke-Helper @("count", "$Data\nikki.db")
Write-Result $P "db-rows-preserved" ($rows.integrity -eq "ok" -and $rows.seed_found -and $rows.reminders_seeded_intact -and $rows.reminders_has_retry_anchor) ($rows | ConvertTo-Json -Compress -Depth 5)
Write-Result $P "key-still-decrypts" (Invoke-Helper @("secret", "$Data\secrets.json")).decrypts_to_synthetic

$P = "6-uninstall"
$before = Get-TreeHashes $UserRoot
$un = Invoke-Uninstall "final"
Write-Result $P "uninstaller-rc" ($un.rc -eq 0) "rc=$($un.rc)"
Write-Result $P "program-files-removed" (-not (Test-Path -LiteralPath "$($un.dir)\Nikki.exe") -and -not (Test-Path -LiteralPath "$($un.dir)\_internal"))
Write-Result $P "registration-removed" (-not (Test-Path $AppIdKey))
$after = Get-TreeHashes $UserRoot
$diff = Compare-Hashes $before $after
Write-Result $P "user-data-.env-secrets-kept" ($diff.Count -eq 0 -and $after.Count -eq $before.Count) "$($after.Count) files kept; $($diff -join ',')"
$rows = Invoke-Helper @("count", "$Data\nikki.db")
Write-Result $P "db-kept-after-uninstall" ($rows.seed_found -and $rows.reminders_seeded_intact)
$left = if (Test-Path -LiteralPath $un.dir) { @(Get-ChildItem -LiteralPath $un.dir -Recurse -Force | ForEach-Object { $_.FullName.Substring($un.dir.Length) }) } else { @() }
Write-Result $P "install-dir-leftovers(info)" $true ($left -join ",")

$total = (Get-Content -LiteralPath $Results | Measure-Object).Count - 1
"SUMMARY`t$($total - $script:Fails) of $total checks passed, $script:Fails failed" | Tee-Object -FilePath "$OutDir\summary.txt"
if ($script:Fails -gt 0) { exit 1 }
