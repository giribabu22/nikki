. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_common.ps1"
$P = "1-clean-install-4.1.2"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Result $P "runner-not-elevated" (-not $admin) "IsInRole(Administrator)=$admin"
if (Test-Path -LiteralPath $InstallDir) { throw "install dir already exists" }
if (Test-Path $AppIdKey) { throw "test AppId already registered" }
New-Item -ItemType Directory -Force $LocalApp | Out-Null

$t0 = Get-Date
$rc = Invoke-Setup $OldSetup "$S\setup_install_old.log"
Write-Result $P "setup-exit-code" ($rc -eq 0) "rc=$rc in $([int]((Get-Date) - $t0).TotalSeconds)s"
Write-Result $P "exe-installed" (Test-Path -LiteralPath "$InstallDir\Nikki.exe")
$reg = Get-ItemProperty $AppIdKey -ErrorAction SilentlyContinue
Write-Result $P "per-user-registration(HKCU)" ($null -ne $reg -and $reg.DisplayVersion -eq "4.1.2") "DisplayVersion=$($reg.DisplayVersion)"
foreach ($n in @(".env", "data", ".browser_profile", "portable.txt")) { Write-Result $P "not-shipped:$n" (-not (Test-Path -LiteralPath "$InstallDir\$n")) }

$sc = Invoke-SelfCheck "old_after_install"
Write-Result $P "self-check-rc" ($sc.rc -eq 0) "rc=$($sc.rc) app_version=$($sc.report.app_version)"
Write-Result $P "writable-root=%LOCALAPPDATA%\Nikki" ($sc.report.paths.writable_root -eq $UserRoot) $sc.report.paths.writable_root

New-Item -ItemType Directory -Force "$UserRoot\data" | Out-Null
foreach ($m in @("setup_done.json", "onboarding_done.json")) { '{"done": true, "at": "2026-12-26T00:00:00"}' | Set-Content -LiteralPath "$UserRoot\data\$m" -Encoding ascii }
'{"done": false, "notes": "skipped by user", "python": "test"}' | Set-Content -LiteralPath "$UserRoot\bootstrap_done.json" -Encoding ascii
$gui = Start-NikkiGui 75
Write-Result $P "old-gui-ran-75s" (-not $gui.exited_early) ("exit=" + $gui.exit_code)
Write-Result $P "old-gui-created-db" (Test-Path -LiteralPath "$UserRoot\data\nikki.db")
$sc = Invoke-SelfCheck "old_after_first_start"
$schema = ($sc.report.checks.database.schema.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value.state)" }) -join " "
Write-Result $P "old-db-healthy" ($sc.rc -eq 0 -and $sc.report.checks.database.ok) $schema

New-Item -ItemType Directory -Force "$UserRoot\data\memory", "$UserRoot\data\journal", "$UserRoot\.browser_profile" | Out-Null
"NIKKI_OWNER_NAME=Test User`nNIKKI_LLM_API_KEY=sk-p6c-dummy-not-real`nNIKKI_HUD_PINNED=true`n" | Set-Content -LiteralPath "$UserRoot\.env" -Encoding utf8
'{"k": "dummy-dpapi-blob"}' | Set-Content -LiteralPath "$UserRoot\data\secrets.json" -Encoding ascii
'{"shell": false, "files": true}' | Set-Content -LiteralPath "$UserRoot\data\permissions.json" -Encoding ascii
'{"event": "remember the blue mug"}' | Set-Content -LiteralPath "$UserRoot\data\memory\events.jsonl" -Encoding ascii
"dear diary ü" | Set-Content -LiteralPath "$UserRoot\data\journal\2026-12-26.md" -Encoding utf8
"cookie" | Set-Content -LiteralPath "$UserRoot\.browser_profile\Cookies" -Encoding ascii
& "$Repo\.venv\Scripts\python.exe" -I "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_db_rows.py" seed "$UserRoot\data\nikki.db" | Out-Null
$rows = & "$Repo\.venv\Scripts\python.exe" -I "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_db_rows.py" count "$UserRoot\data\nikki.db"
$rows | Set-Content -LiteralPath "$S\db_rows_seeded.json" -Encoding utf8
Write-Result $P "user-db-rows-seeded" ($rows -match '"p6c_seed_found": true') $rows
$before = Get-TreeHashes $UserRoot $Skip
$before.GetEnumerator() | Sort-Object Name | ForEach-Object { "$($_.Name)`t$($_.Value)" } | Set-Content -LiteralPath "$S\seeded_hashes.tsv" -Encoding utf8
Write-Result $P "user-files-seeded" ($before.Count -ge 8) "$($before.Count) files"
