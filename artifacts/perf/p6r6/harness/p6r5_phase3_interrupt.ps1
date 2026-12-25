. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r5_common.ps1"
$P = "3-interrupted-install"
$skip = @("*.log", "*.log.*", "data\nikki.db-wal", "data\nikki.db-shm", "data\nikki.lock")
$before = Get-TreeHashes $UserRoot $skip
$full = (Get-ChildItem -LiteralPath "$Bundle\_internal" -Recurse -File -Force).Count
$exe = "$SetupDir\Nikki_P6R5_Test_Setup_4.1.1.exe"
$setupArgs = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CURRENTUSER", "/DIR=`"$InstallDir`"", "/LOG=`"$S\setup_interrupted.log`"")
$proc = Start-Process -FilePath $exe -ArgumentList $setupArgs -PassThru
$killedAt = -1; $sawDelete = $false
$deadline = (Get-Date).AddSeconds(240)
while ((Get-Date) -lt $deadline -and -not $proc.HasExited) {
    $n = if (Test-Path -LiteralPath "$InstallDir\_internal") { (Get-ChildItem -LiteralPath "$InstallDir\_internal" -Recurse -File -Force -ErrorAction SilentlyContinue).Count } else { 0 }
    if ($n -lt $full * 0.5) { $sawDelete = $true }
    if ($sawDelete -and $n -ge [int]($full * 0.15) -and $n -lt [int]($full * 0.8)) {
        $kids = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($proc.Id)" | Select-Object -ExpandProperty ProcessId)
        foreach ($k in $kids) { Stop-Process -Id $k -Force -ErrorAction SilentlyContinue }
        Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        $killedAt = $n
        break
    }
    Start-Sleep -Milliseconds 150
}
Start-Sleep -Seconds 2
Get-CimInstance Win32_Process | Where-Object { $_.Name -like "Nikki_P6R5_Test_Setup*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Write-Result $P "installer-killed-mid-copy" ($killedAt -gt 0) "killed with $killedAt of $full runtime files in place"
$left = (Get-ChildItem -LiteralPath "$InstallDir\_internal" -Recurse -File -Force -ErrorAction SilentlyContinue).Count
Write-Result $P "install-left-partial(expected)" ($left -lt $full) "$left of $full runtime files"
$sc = Invoke-SelfCheck "after_interrupt"
Write-Result $P "broken-install-does-not-report-healthy" (-not ($sc.rc -eq 0 -and $sc.report.ok)) "rc=$($sc.rc)"
$mid = Get-TreeHashes $UserRoot $skip
$diff = Compare-Hashes $before $mid
Write-Result $P "user-data-intact-after-kill" ($diff.Count -eq 0) ($diff -join ",")

$t0 = Get-Date
$rc = Invoke-Setup $exe "$S\setup_repair.log"
Write-Result $P "rerun-setup-repairs" ($rc -eq 0) "rc=$rc in $([int]((Get-Date) - $t0).TotalSeconds)s"
$now = (Get-ChildItem -LiteralPath "$InstallDir\_internal" -Recurse -File -Force).Count
Write-Result $P "runtime-complete-after-repair" ($now -eq $full) "$now of $full"
$sc = Invoke-SelfCheck "after_repair"
Write-Result $P "self-check-after-repair" ($sc.rc -eq 0 -and $sc.report.ok) "rc=$($sc.rc)"
$after = Get-TreeHashes $UserRoot $skip
$diff = Compare-Hashes $before $after
Write-Result $P "user-data-intact-after-repair" ($diff.Count -eq 0) ($diff -join ",")
