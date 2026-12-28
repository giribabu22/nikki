. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_common.ps1"
$P = "5-manual-reupgrade-and-uninstall"
$Py = "$Repo\.venv\Scripts\python.exe"
$Rows = "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_db_rows.py"
$before = Get-TreeHashes $UserRoot $Skip
$rc = Invoke-Setup $NewSetup "$S\setup_manual_reupgrade.log"
Write-Result $P "manual-upgrade-rc" ($rc -eq 0 -and (Get-ItemProperty $AppIdKey).DisplayVersion -eq "4.2.2") "rc=$rc version=$((Get-ItemProperty $AppIdKey).DisplayVersion)"
$sc = Invoke-SelfCheck "after_manual_reupgrade"
Write-Result $P "self-check-after-manual-upgrade" ($sc.rc -eq 0 -and $sc.report.ok) "app_version=$($sc.report.app_version)"
$mid = Get-TreeHashes $UserRoot $Skip
$diff = Compare-Hashes $before $mid
Write-Result $P "installer-leaves-user-files-byte-identical" ($diff.Count -eq 0) ($diff -join ",")
$before = $mid
$proc = Start-Process -FilePath "$InstallDir\unins000.exe" -ArgumentList @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART") -PassThru -Wait
$deadline = (Get-Date).AddSeconds(180)
while ((Get-Date) -lt $deadline -and ((Test-Path -LiteralPath "$InstallDir\Nikki.exe") -or (Test-Path $AppIdKey))) { Start-Sleep -Seconds 1 }
Write-Result $P "uninstaller-rc" ($proc.ExitCode -eq 0) "rc=$($proc.ExitCode)"
Write-Result $P "program-files-removed" (-not (Test-Path -LiteralPath "$InstallDir\Nikki.exe") -and -not (Test-Path -LiteralPath "$InstallDir\_internal"))
Write-Result $P "registration-removed" (-not (Test-Path $AppIdKey))
$after = Get-TreeHashes $UserRoot $Skip
$diff = Compare-Hashes $before $after
Write-Result $P "user-data-.env-secrets-kept-after-uninstall" ($diff.Count -eq 0 -and $after.Count -eq $before.Count) "$($after.Count) files kept; $($diff -join ',')"
$rows = & $Py -I $Rows count "$UserRoot\data\nikki.db"
Write-Result $P "db-kept-after-uninstall" ($rows -match '"p6c_seed_found": true') $rows
$leftover = if (Test-Path -LiteralPath $InstallDir) { @(Get-ChildItem -LiteralPath $InstallDir -Recurse -Force | ForEach-Object { $_.FullName.Substring($InstallDir.Length) }) } else { @() }
Write-Result $P "install-dir-leftovers(info)" $true ($leftover -join ",")
