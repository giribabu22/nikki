$ErrorActionPreference = "Stop"
$Repo = "C:\Users\durga\Desktop\my-world\nikki"
$S = "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c"
$Bundle = "$S\build\dist\Nikki_Slim"
$SetupDir = "$S\setup"
$OldSetup = "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r5\setup\Nikki_P6R5_Test_Setup_4.1.2.exe"
$NewSetup = "$SetupDir\Nikki_P6C_Test_Setup_4.2.2.exe"
$InstallDir = "$S\Install Root (P6 C) ü & co\Nikki Test"
$LocalApp = "$S\Local App Data (test user)"
$UserRoot = "$LocalApp\Nikki"
$AppIdKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{0F6E5D4C-3B2A-4190-8E7D-6C5B4A3F2E1D}_is1"
$Iscc = "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe"
$Results = "$S\results.log"
$Skip = @("*.log", "*.log.*", "data\nikki.db", "data\nikki.db-wal", "data\nikki.db-shm", "data\nikki.lock", "data\backups\*", "data\crashes\*", "data\updater.json", "data\update_pending.json", "data\logs\*", "data\debug\*", "data\*.corrupt.*")

function Write-Result([string]$phase, [string]$check, $ok, [string]$detail = "") {
    $line = "{0}`t{1}`t{2}`t{3}" -f $phase, $check, $(if ($ok) { "PASS" } else { "FAIL" }), $detail
    Add-Content -Path $Results -Value $line -Encoding utf8
    $line
}

function Get-TreeHashes([string]$root, [string[]]$skip = @()) {
    $map = @{}
    if (-not (Test-Path -LiteralPath $root)) { return $map }
    Get-ChildItem -LiteralPath $root -Recurse -File -Force | ForEach-Object {
        $rel = $_.FullName.Substring($root.Length).TrimStart('\')
        $drop = $false
        foreach ($p in $skip) { if ($rel -like $p) { $drop = $true } }
        if (-not $drop) { $map[$rel] = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }
    }
    return $map
}

function Compare-Hashes($a, $b) {
    $diff = @()
    foreach ($k in $a.Keys) { if (-not $b.ContainsKey($k)) { $diff += "missing:$k" } elseif ($a[$k] -ne $b[$k]) { $diff += "changed:$k" } }
    return $diff
}

function Invoke-Setup([string]$exe, [string]$log, [string[]]$extra = @()) {
    $setupArgs = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/DIR=`"$InstallDir`"", "/LOG=`"$log`"") + $extra
    $p = Start-Process -FilePath $exe -ArgumentList $setupArgs -PassThru -Wait
    return $p.ExitCode
}

function Invoke-Nikki([string[]]$argv, [int]$timeoutSec = 120) {
    $saved = $env:LOCALAPPDATA
    try {
        $env:LOCALAPPDATA = $LocalApp
        Remove-Item Env:NIKKI_DATA_DIR -ErrorAction SilentlyContinue
        Remove-Item Env:NIKKI_WRITABLE_ROOT -ErrorAction SilentlyContinue
        $p = Start-Process -FilePath "$InstallDir\Nikki.exe" -ArgumentList $argv -PassThru
        if (-not $p.WaitForExit($timeoutSec * 1000)) { Stop-Process -Id $p.Id -Force; return -999 }
        return $p.ExitCode
    } finally { $env:LOCALAPPDATA = $saved }
}

function Invoke-SelfCheck([string]$name) {
    $out = "$S\selfcheck_$name.json"
    Remove-Item -LiteralPath $out -ErrorAction SilentlyContinue
    $rc = Invoke-Nikki @("--self-check", "--self-check-out", "`"$out`"")
    $json = if (Test-Path -LiteralPath $out) { Get-Content -LiteralPath $out -Raw -Encoding utf8 | ConvertFrom-Json } else { $null }
    return @{ rc = $rc; report = $json; path = $out }
}

$GuiEnv = @{
    QT_QPA_PLATFORM = "offscreen"; NIKKI_SILENT_MODE = "true"; NIKKI_AUTO_RESTART = "false"; NIKKI_DEBUG = "true"
    HF_HUB_OFFLINE = "1"; NIKKI_PROACTIVE_VISION = "false"; NIKKI_WAKE_WORD = "false"; NIKKI_CRASH_REPORTS = "false"
    NIKKI_PERFORMANCE_PROFILE = "low"; NIKKI_LLM_BACKEND = "cloud"; NIKKI_LLM_API_KEY = ""; NIKKI_LLM_BASE_URL = ""
    NIKKI_AI_FIRST = "false"; NIKKI_SMOLLM = "false"; NIKKI_STT_DEVICE = "cpu"; NIKKI_OPEN_APP = "false"
    NIKKI_UI_AUTOMATION = "false"; NIKKI_APP_AWARENESS = "false"; NIKKI_ACTIVITY_INSIGHTS = "false"
    NIKKI_EMBED_RECALL = "false"; NIKKI_LOCAL_API = "false"; NIKKI_PASSIVE_MEMORY = "false"
    NIKKI_PRESENCE_SCAN = "false"; NIKKI_VOICE_INTERRUPT = "false"; NIKKI_CONVERSATION_MODE = "false"
}

function Start-NikkiGui([int]$seconds) {
    $saved = @{}
    foreach ($k in $GuiEnv.Keys + @("LOCALAPPDATA")) { $saved[$k] = [Environment]::GetEnvironmentVariable($k) }
    try {
        foreach ($k in $GuiEnv.Keys) { [Environment]::SetEnvironmentVariable($k, $GuiEnv[$k]) }
        $env:LOCALAPPDATA = $LocalApp
        Remove-Item Env:NIKKI_DATA_DIR -ErrorAction SilentlyContinue
        Remove-Item Env:NIKKI_WRITABLE_ROOT -ErrorAction SilentlyContinue
        $p = Start-Process -FilePath "$InstallDir\Nikki.exe" -PassThru
    } finally {
        foreach ($k in $saved.Keys) { [Environment]::SetEnvironmentVariable($k, $saved[$k]) }
    }
    $exited = $p.WaitForExit($seconds * 1000)
    $info = @{ pid = $p.Id; exited_early = $exited; exit_code = $(if ($exited) { $p.ExitCode } else { $null }) }
    $lock = "$UserRoot\data\nikki.lock"
    $info.lock_pid = if (Test-Path -LiteralPath $lock) { (Get-Content -LiteralPath $lock -Raw).Trim() } else { "" }
    $info.children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($p.Id)" | Select-Object -ExpandProperty ProcessId)
    if (-not $exited) {
        foreach ($c in $info.children) { Stop-Process -Id $c -Force -ErrorAction SilentlyContinue }
        Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
        Start-Sleep -Seconds 2
    }
    return $info
}
