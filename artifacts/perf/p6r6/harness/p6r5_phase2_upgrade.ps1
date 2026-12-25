. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r5_common.ps1"
$P = "2-upgrade"
New-Item -ItemType Directory -Force "$UserRoot\data\memory", "$UserRoot\data\journal", "$UserRoot\.browser_profile" | Out-Null
"NIKKI_OWNER_NAME=Test User`nNIKKI_LLM_API_KEY=sk-p6r5-dummy-not-real`n" | Set-Content -LiteralPath "$UserRoot\.env" -Encoding utf8
'{"k": "dummy-dpapi-blob"}' | Set-Content -LiteralPath "$UserRoot\data\secrets.json" -Encoding ascii
'{"shell": false, "files": true}' | Set-Content -LiteralPath "$UserRoot\data\permissions.json" -Encoding ascii
'{"event": "remember the blue mug"}' | Set-Content -LiteralPath "$UserRoot\data\memory\events.jsonl" -Encoding ascii
"dear diary ü" | Set-Content -LiteralPath "$UserRoot\data\journal\2026-12-24.md" -Encoding utf8
"cookie" | Set-Content -LiteralPath "$UserRoot\.browser_profile\Cookies" -Encoding ascii
$skip = @("*.log", "*.log.*", "data\nikki.db-wal", "data\nikki.db-shm", "data\nikki.lock")
$before = Get-TreeHashes $UserRoot $skip
Write-Result $P "user-files-seeded" ($before.Count -ge 8) "$($before.Count) files"

"stale" | Set-Content -LiteralPath "$InstallDir\_internal\p6r5_stale_from_old_build.dll" -Encoding ascii
New-Item -ItemType Directory -Force "$InstallDir\data" | Out-Null
"NIKKI_OWNER_NAME=Legacy" | Set-Content -LiteralPath "$InstallDir\.env" -Encoding ascii
'{"legacy": true}' | Set-Content -LiteralPath "$InstallDir\data\legacy.json" -Encoding ascii
$legacyBefore = @{ env = (Get-FileHash -LiteralPath "$InstallDir\.env").Hash; data = (Get-FileHash -LiteralPath "$InstallDir\data\legacy.json").Hash }

$t0 = Get-Date
$rc = Invoke-Setup "$SetupDir\Nikki_P6R5_Test_Setup_4.1.2.exe" "$S\setup_upgrade_B.log"
Write-Result $P "setup-exit-code" ($rc -eq 0) "rc=$rc in $([int]((Get-Date) - $t0).TotalSeconds)s"
Write-Result $P "registration-version-updated" ((Get-ItemProperty $AppIdKey).DisplayVersion -eq "4.1.2") (Get-ItemProperty $AppIdKey).DisplayVersion
Write-Result $P "stale-runtime-file-removed" (-not (Test-Path -LiteralPath "$InstallDir\_internal\p6r5_stale_from_old_build.dll"))
Write-Result $P "legacy-.env-beside-exe-untouched" ((Get-FileHash -LiteralPath "$InstallDir\.env").Hash -eq $legacyBefore.env)
Write-Result $P "legacy-data-beside-exe-untouched" ((Get-FileHash -LiteralPath "$InstallDir\data\legacy.json").Hash -eq $legacyBefore.data)
Remove-Item -LiteralPath "$InstallDir\.env" -Force
Remove-Item -LiteralPath "$InstallDir\data" -Recurse -Force

$after = Get-TreeHashes $UserRoot $skip
$diff = Compare-Hashes $before $after
Write-Result $P "user-data-.env-secrets-profile-byte-identical" ($diff.Count -eq 0) ($diff -join ",")
$sc = Invoke-SelfCheck "after_upgrade"
Write-Result $P "self-check-after-upgrade" ($sc.rc -eq 0 -and $sc.report.ok) "writable_root=$($sc.report.paths.writable_root)"
Write-Result $P "self-check-never-prints-secret" (-not ((Get-Content -LiteralPath $sc.path -Raw) -match "sk-p6r5-dummy"))
Write-Result $P ".env-parsed" ($sc.report.env_file.keys -eq 2) "keys=$($sc.report.env_file.keys) unparsed=$($sc.report.env_file.unparsed_lines -join ',')"
