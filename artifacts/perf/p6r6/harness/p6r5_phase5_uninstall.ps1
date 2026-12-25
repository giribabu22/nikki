. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r5_common.ps1"
$P = "5-uninstall"
$skip = @("*.log", "*.log.*", "data\nikki.db-wal", "data\nikki.db-shm", "data\nikki.lock")
$before = Get-TreeHashes $UserRoot $skip
$proc = Start-Process -FilePath "$InstallDir\unins000.exe" -ArgumentList @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART") -PassThru -Wait
$deadline = (Get-Date).AddSeconds(180)
while ((Get-Date) -lt $deadline -and ((Test-Path -LiteralPath "$InstallDir\Nikki.exe") -or (Test-Path $AppIdKey))) { Start-Sleep -Seconds 1 }
Write-Result $P "uninstaller-rc" ($proc.ExitCode -eq 0) "rc=$($proc.ExitCode)"
Write-Result $P "program-files-removed" (-not (Test-Path -LiteralPath "$InstallDir\Nikki.exe") -and -not (Test-Path -LiteralPath "$InstallDir\_internal"))
Write-Result $P "registration-removed" (-not (Test-Path $AppIdKey))
$after = Get-TreeHashes $UserRoot $skip
$diff = Compare-Hashes $before $after
Write-Result $P "user-data-.env-secrets-kept-after-uninstall" ($diff.Count -eq 0 -and $after.Count -eq $before.Count) "$($after.Count) files kept; $($diff -join ',')"
$leftover = if (Test-Path -LiteralPath $InstallDir) { @(Get-ChildItem -LiteralPath $InstallDir -Recurse -Force | ForEach-Object { $_.FullName.Substring($InstallDir.Length) }) } else { @() }
Write-Result $P "install-dir-leftovers(info)" $true ($leftover -join ",")
