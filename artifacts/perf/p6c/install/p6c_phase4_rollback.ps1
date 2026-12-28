. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_common.ps1"
$P = "4-rollback-4.2.2-to-4.1.2"
$data = "$UserRoot\data"
$Py = "$Repo\.venv\Scripts\python.exe"
$Rows = "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_db_rows.py"

$saved = $env:LOCALAPPDATA; $env:LOCALAPPDATA = $LocalApp
$env:QT_QPA_PLATFORM = "offscreen"; $env:NIKKI_SILENT_MODE = "true"; $env:NIKKI_AUTO_RESTART = "false"; $env:NIKKI_LOCAL_API = "false"; $env:NIKKI_SMOLLM = "false"; $env:NIKKI_LLM_API_KEY = ""
$running = Start-Process -FilePath "$InstallDir\Nikki.exe" -PassThru
$env:LOCALAPPDATA = $saved
foreach ($k in "QT_QPA_PLATFORM", "NIKKI_SILENT_MODE", "NIKKI_AUTO_RESTART", "NIKKI_LOCAL_API", "NIKKI_SMOLLM", "NIKKI_LLM_API_KEY") { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
Start-Sleep -Seconds 40
$rc = Invoke-Nikki @("--rollback-update", "--no-launch")
Write-Result $P "rollback-refused-while-running" ($rc -eq 1) "rc=$rc"
Get-CimInstance Win32_Process -Filter "ParentProcessId=$($running.Id)" | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Stop-Process -Id $running.Id -Force -ErrorAction SilentlyContinue
Start-Sleep -Seconds 3

'{"shell": true, "files": true, "changed_after_update": true}' | Set-Content -LiteralPath "$data\permissions.json" -Encoding ascii
$rc = Invoke-Nikki @("--rollback-update", "--restore-data", "--no-launch")
Write-Result $P "frozen-rollback-cli-rc" ($rc -eq 0) "rc=$rc"
$perm = Get-Content -LiteralPath "$data\permissions.json" -Raw
Write-Result $P "data-restored-from-pre-update-backup" ($perm -match '"shell": false') $perm.Trim()
Write-Result $P "newer-data-kept-beside" ([bool](Get-ChildItem -LiteralPath $data -Filter "permissions.json.pre_rollback.*"))
$m = Get-Content -LiteralPath "$data\update_pending.json" -Raw | ConvertFrom-Json
Write-Result $P "rollback-marker" ($m.kind -eq "rollback" -and $m.to_version -eq "4.1.1") "kind=$($m.kind) to=$($m.to_version)"
$rc = Invoke-Setup $OldSetup "$S\setup_rollback_old.log"
Write-Result $P "previous-installer-reinstalls(downgrade)" ($rc -eq 0 -and (Get-ItemProperty $AppIdKey).DisplayVersion -eq "4.1.2") "rc=$rc version=$((Get-ItemProperty $AppIdKey).DisplayVersion)"
$sc = Invoke-SelfCheck "after_rollback"
Write-Result $P "self-check-after-rollback" ($sc.rc -eq 0 -and $sc.report.ok) "app_version=$($sc.report.app_version) pending_update=$($sc.report.pending_update)"
$gui = Start-NikkiGui 75
Write-Result $P "old-gui-runs-on-rolled-back-data" (-not $gui.exited_early) ("exit=" + $gui.exit_code + " lock=" + $gui.lock_pid + " pid=" + $gui.pid)
$state = Get-Content -LiteralPath "$data\updater.json" -Raw | ConvertFrom-Json
Write-Result $P "rollback-settled-on-start" (-not (Test-Path -LiteralPath "$data\update_pending.json")) "last_update=$($state.last_update.status) running=$($state.last_update.running_version)"
$rows = & $Py -I $Rows count "$data\nikki.db"
$rows | Set-Content -LiteralPath "$S\db_rows_after_rollback.json" -Encoding utf8
Write-Result $P "db-user-rows-survive-rollback" ($rows -match '"integrity": "ok"' -and $rows -match '"p6c_seed_found": true') $rows

$seeded = @{}
Get-Content -LiteralPath "$S\seeded_hashes.tsv" -Encoding utf8 | ForEach-Object { $a = $_ -split "`t"; $seeded[$a[0]] = $a[1] }
$now = Get-TreeHashes $UserRoot $Skip
$diff = Compare-Hashes $seeded $now
$expected = @("changed:.env", "changed:data\secrets.json")
$unexpected = @($diff | Where-Object { $expected -notcontains $_ -and $_ -notlike "*data\journal\*.jsonl" })
Write-Result $P "user-files-match-seeded-state(except-keystore-migration)" ($unexpected.Count -eq 0) ("all diffs: " + ($diff -join ",") + " | unexpected: " + ($unexpected -join ","))
$env:NIKKI_DATA_DIR = "$S\pydata"
$k = & $Py -c "import sys; from pathlib import Path; from nikki.core import config; assert 'scratchpad' in str(config.DATA_DIR); from nikki.core import keystore; print(keystore.get_secret('NIKKI_LLM_API_KEY', path=Path(sys.argv[1]))=='sk-p6c-dummy-not-real')" "$data\secrets.json" 2>$null
Remove-Item Env:NIKKI_DATA_DIR
Write-Result $P "api-key-still-recoverable-after-rollback" ($k -eq "True") "decrypt matches=$k"
$native = Get-Content -LiteralPath "$data\crashes\native.log" -Raw -ErrorAction SilentlyContinue
Write-Result $P "no-crash-recorded" ($native -notmatch "Fatal|exception") ("native.log=" + ($native -replace "\s+", " ").Trim())
