. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r5_common.ps1"
$P = "4-inapp-update-rollback"
$data = "$UserRoot\data"
$A = "$SetupDir\Nikki_P6R5_Test_Setup_4.1.1.exe"
$B = "$SetupDir\Nikki_P6R5_Test_Setup_4.1.2.exe"
$out = & "$Repo\.venv\Scripts\python.exe" "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r5_update_flow.py" $data $B $A $InstallDir
$flow = $out | Select-Object -Last 1 | ConvertFrom-Json
Write-Result $P "start_update-backup-verified" ($flow.backup_files -ge 5) "$($flow.backup_files) files in $([IO.Path]::GetFileName($flow.backup_dir))"
Write-Result $P "backup-excludes-secrets" ($flow.backup_has_secrets -eq $false)
Write-Result $P "marker-written-before-installer" ($flow.marker -eq $true)
Write-Result $P "real-installer-ran" ((Get-ItemProperty $AppIdKey).DisplayVersion -eq "4.1.2") (Get-ItemProperty $AppIdKey).DisplayVersion

$gui = Start-NikkiGui 60
$state = Get-Content -LiteralPath "$data\updater.json" -Raw | ConvertFrom-Json
Write-Result $P "frozen-start-settles-applied" ($state.last_update.status -eq "applied" -and -not (Test-Path -LiteralPath "$data\update_pending.json")) "status=$($state.last_update.status) running=$($state.last_update.running_version)"
Write-Result $P "rollback-point-recorded" ($state.previous_version -eq "4.1.0" -and $state.previous_backup -eq $flow.backup_dir) "previous=$($state.previous_version)"
Write-Result $P "gui-ran" (-not $gui.exited_early) "exit=$($gui.exit_code)"

$marker = @{ schema = "nikki-update/1"; kind = "update"; from_version = "4.1.1"; to_version = "4.2.0"; installer = "$B"; sha256 = ""; backup_dir = ""; started_at = "2026-12-24T01:00:00" } | ConvertTo-Json
[IO.File]::WriteAllText("$data\update_pending.json", $marker, (New-Object Text.UTF8Encoding($false)))
$gui = Start-NikkiGui 60
$state = Get-Content -LiteralPath "$data\updater.json" -Raw | ConvertFrom-Json
Write-Result $P "frozen-start-detects-unfinished-update" ($state.last_update.status -eq "not_applied") "status=$($state.last_update.status)"
Write-Result $P "unfinished-update-keeps-rollback-point" ($state.previous_version -eq "4.1.0")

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
Write-Result $P "rollback-marker" ($m.kind -eq "rollback" -and $m.to_version -eq "4.1.0") "to=$($m.to_version)"
$rc = Invoke-Setup $A "$S\setup_rollback_A.log"
Write-Result $P "previous-installer-reinstalls(downgrade)" ($rc -eq 0 -and (Get-ItemProperty $AppIdKey).DisplayVersion -eq "4.1.1") "rc=$rc version=$((Get-ItemProperty $AppIdKey).DisplayVersion)"
$sc = Invoke-SelfCheck "after_rollback"
Write-Result $P "self-check-after-rollback" ($sc.rc -eq 0 -and $sc.report.ok) "pending_update=$($sc.report.pending_update)"
