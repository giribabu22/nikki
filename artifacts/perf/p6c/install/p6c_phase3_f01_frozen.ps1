. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_common.ps1"
$P = "3-F01-frozen-corruption"
$data = "$UserRoot\data"
$Py = "$Repo\.venv\Scripts\python.exe"
$Rows = "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6c_db_rows.py"
Write-Result "2-upgrade-4.1.2-to-4.2.2" "explain:.env+secrets.json-change-is-keystore-migration" $true "4.2.2 start moved NIKKI_LLM_API_KEY from .env into DPAPI secrets.json (keystore.migrate_env_key, since 3da1a417); decrypts to the original value; journal jsonl is the session journal"
foreach ($f in @("nikki.db-wal", "nikki.db-shm")) { Remove-Item -LiteralPath "$data\$f" -ErrorAction SilentlyContinue }
$bytes = [IO.File]::ReadAllBytes("$data\nikki.db")
$size = $bytes.Length
for ($i = 0; $i -lt 4096 -and $i -lt $size; $i++) { $bytes[$i] = 0x5A }
[IO.File]::WriteAllBytes("$data\nikki.db", $bytes)
$probe = & $Py -I -c "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]);
try:
    c.execute('select count(*) from sqlite_master').fetchone(); print('readable')
except Exception as e:
    print('corrupt:', e)" "$data\nikki.db"
Write-Result $P "db-corrupted-for-test" ($probe -match "corrupt") "$probe ($size bytes)"
$gui = Start-NikkiGui 45
$corrupt = @(Get-ChildItem -LiteralPath $data -Filter "nikki.db.corrupt.*" -ErrorAction SilentlyContinue)
Write-Result $P "corrupt-file-preserved-not-deleted" ($corrupt.Count -ge 1 -and $corrupt[0].Length -eq $size) "$($corrupt.Name -join ',')"
$rows = & $Py -I $Rows count "$data\nikki.db"
Write-Result $P "db-restored-from-last-good-and-user-rows-present" ($rows -match '"integrity": "ok"' -and $rows -match '"p6c_seed_found": true') $rows
$log = (Get-ChildItem -LiteralPath $data -Recurse -Filter "*.log" -ErrorAction SilentlyContinue | ForEach-Object { Get-Content -LiteralPath $_.FullName -Raw -ErrorAction SilentlyContinue }) -join "`n"
$m = [regex]::Match($log, "[^\r\n]*(restored her last good copy|db_recover|recovered her memory)[^\r\n]*")
Write-Result $P "user-notice-logged" ($m.Success) ($m.Value.Trim())
Write-Result $P "app-kept-running-after-recovery" (-not $gui.exited_early) "exit=$($gui.exit_code)"
$sc = Invoke-SelfCheck "after_f01_recovery"
Write-Result $P "self-check-after-recovery" ($sc.rc -eq 0 -and $sc.report.checks.database.ok) $sc.report.checks.database.detail
