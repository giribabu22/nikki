$Repo = "C:\Users\durga\Desktop\my-world\nikki"
$S = "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r5"
$Out = "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r6"
Set-Location $Repo
$t0 = Get-Date
cmd /c ".venv\Scripts\python.exe -m PyInstaller packaging\nikki_slim.spec --noconfirm --distpath ""$S\build\dist"" --workpath ""$S\build\work"" > ""$Out\pyinstaller_final.log"" 2>&1"
"PYI_RC=$LASTEXITCODE elapsed=$([int]((Get-Date) - $t0).TotalSeconds)s"
if ($LASTEXITCODE -ne 0) { exit 1 }
$py = @"
import sys
from pathlib import Path
sys.path.insert(0, r'$Repo\scripts')
import build_package as b
d = Path(r'$S\build\dist\Nikki_Slim')
b.populate_bundle_extras(d, slim=True, portable=False, root=Path(r'$Repo'))
errs = b.audit_slim_bundle(d)
total = sum(f.stat().st_size for f in d.rglob('*') if f.is_file())
print('audit_errors', errs, 'files', sum(1 for f in d.rglob('*') if f.is_file()), 'MB', round(total / 2**20, 1))
"@
$py | Set-Content -Encoding utf8 "$Out\populate_audit.py"
cmd /c ".venv\Scripts\python.exe ""$Out\populate_audit.py"" 2>&1"
$B = "$S\build\dist\Nikki_Slim"
New-Item -ItemType Directory -Force "$B\data\sub", "$B\.browser_profile", "$B\_internal\p6r5pkg\data" | Out-Null
'{"planted": "user"}' | Set-Content -LiteralPath "$B\data\sub\planted_user.json" -Encoding ascii
"NIKKI_LLM_API_KEY=planted" | Set-Content -LiteralPath "$B\.env" -Encoding ascii
"NIKKI_X=planted" | Set-Content -LiteralPath "$B\.env.local" -Encoding ascii
"NIKKI_X=planted" | Set-Content -LiteralPath "$B\_internal\.env" -Encoding ascii
"planted" | Set-Content -LiteralPath "$B\.browser_profile\Cookies" -Encoding ascii
'{"keep": true}' | Set-Content -LiteralPath "$B\_internal\p6r5pkg\data\keep.json" -Encoding ascii
"decoys planted"
(Get-Item "$B\Nikki.exe").LastWriteTime
