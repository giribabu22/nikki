. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r5_common.ps1"
$P = "1-clean-install"
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
Write-Result $P "runner-not-elevated" (-not $admin) "IsInRole(Administrator)=$admin"
if (Test-Path -LiteralPath $InstallDir) { throw "install dir already exists" }
if (Test-Path $AppIdKey) { throw "test AppId already registered" }
New-Item -ItemType Directory -Force $LocalApp | Out-Null

$t0 = Get-Date
$rc = Invoke-Setup "$SetupDir\Nikki_P6R5_Test_Setup_4.1.1.exe" "$S\setup_install_A.log"
Write-Result $P "setup-exit-code" ($rc -eq 0) "rc=$rc in $([int]((Get-Date) - $t0).TotalSeconds)s"
Write-Result $P "exe-installed" (Test-Path -LiteralPath "$InstallDir\Nikki.exe")
Write-Result $P "runtime-installed" (Test-Path -LiteralPath "$InstallDir\_internal")
Write-Result $P "template-installed" ((Test-Path -LiteralPath "$InstallDir\.env.example") -and (Test-Path -LiteralPath "$InstallDir\_internal\.env.example"))
Write-Result $P "nested-package-data-installed" (Test-Path -LiteralPath "$InstallDir\_internal\p6r5pkg\data\keep.json")
foreach ($n in @("data\sub\planted_user.json", ".env.local", "_internal\.env", ".browser_profile\Cookies")) { Write-Result $P "decoy-not-shipped:$n" (-not (Test-Path -LiteralPath "$InstallDir\$n")) }
foreach ($n in @(".env", "data", ".browser_profile", "portable.txt")) {
    Write-Result $P "not-shipped:$n" (-not (Test-Path -LiteralPath "$InstallDir\$n"))
}
$reg = Get-ItemProperty $AppIdKey -ErrorAction SilentlyContinue
Write-Result $P "per-user-registration(HKCU)" ($null -ne $reg) "DisplayVersion=$($reg.DisplayVersion)"
$hklm = Test-Path "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{0F6E5D4C-3B2A-4190-8E7D-6C5B4A3F2E1D}_is1"
Write-Result $P "no-machine-registration(HKLM)" (-not $hklm)
$files = (Get-ChildItem -LiteralPath $InstallDir -Recurse -File -Force | Measure-Object -Property Length -Sum)
Write-Result $P "installed-size" $true ("{0} files, {1:N1} MB" -f $files.Count, ($files.Sum / 1MB))

$sc = Invoke-SelfCheck "after_install"
$r = $sc.report
Write-Result $P "self-check-rc" ($sc.rc -eq 0) "rc=$($sc.rc)"
Write-Result $P "self-check-frozen" ($r.frozen -eq $true)
Write-Result $P "self-check-not-elevated" ($r.elevated -eq $false) "elevated=$($r.elevated)"
Write-Result $P "writable-root=%LOCALAPPDATA%\Nikki" ($r.paths.writable_root -eq $UserRoot) $r.paths.writable_root
Write-Result $P "special-chars-in-exe-path" ($r.paths.has_space -and $r.paths.non_ascii) $r.paths.executable
Write-Result $P "required-modules" ($r.checks.required_modules.ok) ("missing=" + ($r.checks.required_modules.missing -join ","))
Write-Result $P "fresh-db-not-created-by-check" ($r.checks.database.present -eq $false) $r.checks.database.detail
Write-Result $P "template-found-in-bundle" ($r.template_present -eq $true)
$opt = ($r.optional_modules.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value)" }) -join " "
Write-Result $P "optional-modules(info)" $true $opt

New-Item -ItemType Directory -Force "$UserRoot\data" | Out-Null
foreach ($m in @("setup_done.json", "onboarding_done.json")) { '{"done": true, "at": "2026-12-24T00:00:00"}' | Set-Content -LiteralPath "$UserRoot\data\$m" -Encoding ascii }
'{"done": false, "notes": "skipped by user", "python": "test"}' | Set-Content -LiteralPath "$UserRoot\bootstrap_done.json" -Encoding ascii
$gui = Start-NikkiGui 75
Write-Result $P "gui-still-running-after-75s" (-not $gui.exited_early) ("exit=" + $gui.exit_code)
Write-Result $P "gui-holds-single-instance-lock" ($gui.lock_pid -eq "$($gui.pid)") "lock=$($gui.lock_pid) pid=$($gui.pid) children=$($gui.children -join ',')"
Write-Result $P "gui-created-db" (Test-Path -LiteralPath "$UserRoot\data\nikki.db")
$native = Get-Content -LiteralPath "$UserRoot\data\crashes\native.log" -Raw -ErrorAction SilentlyContinue; $dumps = @(Get-ChildItem -LiteralPath "$UserRoot\data\crashes" -ErrorAction SilentlyContinue | Where-Object Name -ne "native.log"); Write-Result $P "no-crash-recorded" (($native -notmatch "Fatal|exception") -and $dumps.Count -eq 0) ("native.log=" + ($native -replace "\s+", " ").Trim())
Write-Result $P "env-not-auto-created" (-not (Test-Path -LiteralPath "$UserRoot\.env")) "first run keeps defaults until Setup is saved"
$sc = Invoke-SelfCheck "after_first_start"
$schema = ($sc.report.checks.database.schema.PSObject.Properties | ForEach-Object { "$($_.Name)=$($_.Value.state)" }) -join " "
Write-Result $P "db-healthy-and-current-after-first-start" ($sc.rc -eq 0 -and $sc.report.checks.database.ok) $schema
