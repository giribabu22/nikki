. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_common.ps1"
$P = "2-upgrade-4.1.2-to-4.2.2"
$data = "$UserRoot\data"
$Py = "$Repo\.venv\Scripts\python.exe"
$Rows = "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_db_rows.py"
$before = Get-TreeHashes $UserRoot $Skip
"stale" | Set-Content -LiteralPath "$InstallDir\_internal\p6c_stale_from_old_build.dll" -Encoding ascii

$out = & $Py "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_update_flow.py" $data $NewSetup $OldSetup $InstallDir
$flow = $out | Select-Object -Last 1 | ConvertFrom-Json
Write-Result $P "start_update-backup-verified" ($flow.backup_files -ge 5 -and $flow.backup_has_db) "$($flow.backup_files) files in $([IO.Path]::GetFileName($flow.backup_dir)); has nikki.db=$($flow.backup_has_db)"
Write-Result $P "backup-excludes-secrets" ($flow.backup_has_secrets -eq $false)
Write-Result $P "marker-written-before-installer" ($flow.marker -eq $true)
Write-Result $P "real-installer-ran" ((Get-ItemProperty $AppIdKey).DisplayVersion -eq "4.2.2") (Get-ItemProperty $AppIdKey).DisplayVersion
Write-Result $P "stale-runtime-file-removed" (-not (Test-Path -LiteralPath "$InstallDir\_internal\p6c_stale_from_old_build.dll"))
foreach ($n in @(".env", "data", ".browser_profile")) { Write-Result $P "not-shipped:$n" (-not (Test-Path -LiteralPath "$InstallDir\$n")) }
$mid = Get-TreeHashes $UserRoot $Skip
$diff = Compare-Hashes $before $mid
Write-Result $P "user-data-.env-secrets-profile-byte-identical-after-install" ($diff.Count -eq 0) ($diff -join ",")

$sc = Invoke-SelfCheck "new_after_upgrade"
Write-Result $P "self-check-after-upgrade" ($sc.rc -eq 0 -and $sc.report.ok) "app_version=$($sc.report.app_version) pending_update=$($sc.report.pending_update)"
Write-Result $P "self-check-never-prints-secret" (-not ((Get-Content -LiteralPath $sc.path -Raw) -match "sk-p6c-dummy"))
Write-Result $P ".env-parsed" ($sc.report.env_file.keys -eq 3) "keys=$($sc.report.env_file.keys)"

$gui = Start-NikkiGui 100
$state = Get-Content -LiteralPath "$data\updater.json" -Raw | ConvertFrom-Json
Write-Result $P "new-gui-ran-100s" (-not $gui.exited_early) ("exit=" + $gui.exit_code + " lock=" + $gui.lock_pid + " pid=" + $gui.pid)
Write-Result $P "frozen-start-settles-applied" ($state.last_update.status -eq "applied" -and -not (Test-Path -LiteralPath "$data\update_pending.json")) "status=$($state.last_update.status) running=$($state.last_update.running_version)"
Write-Result $P "rollback-point-recorded" ($state.previous_version -eq "4.1.1" -and $state.previous_backup -eq $flow.backup_dir) "previous=$($state.previous_version)"
$premig = @(Get-ChildItem -LiteralPath "$data\backups\db" -Filter "nikki-pre-migrate-*" -ErrorAction SilentlyContinue)
$good = @(Get-ChildItem -LiteralPath "$data\backups\db" -Filter "nikki-last-good-*" -ErrorAction SilentlyContinue)
Write-Result $P "pre-migration-snapshot(info)" $true "$($premig.Count) file(s): $($premig.Name -join ',')"
Write-Result $P "F-01-last-good-snapshot-written" ($good.Count -ge 1) "$($good.Count) file(s): $($good.Name -join ',')"
$rows = & $Py -I $Rows count "$data\nikki.db"
$rows | Set-Content -LiteralPath "$S\db_rows_after_upgrade.json" -Encoding utf8
Write-Result $P "db-user-rows-survive-and-migrated" ($rows -match '"integrity": "ok"' -and $rows -match '"p6c_seed_found": true') $rows
$after = Get-TreeHashes $UserRoot $Skip
$diff = Compare-Hashes $before $after
Write-Result $P "user-files-byte-identical-after-new-version-ran" ($diff.Count -eq 0) ($diff -join ",")
$log = Get-ChildItem -LiteralPath "$data" -Recurse -Filter "*.log" -ErrorAction SilentlyContinue | ForEach-Object { Get-Content -LiteralPath $_.FullName -Raw -ErrorAction SilentlyContinue }
$bg = ([regex]::Matches(($log -join "`n"), "background_step_failed")).Count
Write-Result $P "no-background-step-failures(F-09 probe)" ($bg -eq 0) "background_step_failed=$bg"
$native = Get-Content -LiteralPath "$data\crashes\native.log" -Raw -ErrorAction SilentlyContinue
Write-Result $P "no-crash-recorded" ($native -notmatch "Fatal|exception") ("native.log=" + ($native -replace "\s+", " ").Trim())
