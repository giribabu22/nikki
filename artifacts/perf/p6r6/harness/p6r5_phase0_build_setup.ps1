. "C:\Users\durga\AppData\Local\Temp\claude\s\185630680465\scratchpad\p6r5_common.ps1"
New-Item -ItemType Directory -Force $SetupDir | Out-Null
$src = Get-Content -LiteralPath "$Repo\packaging\installer_slim.iss" -Raw -Encoding utf8
$t = $src.Replace('#define MyAppName "Nikki"', '#define MyAppName "Nikki P6R5 Test"')
$t = $t.Replace('AppId={{D1A2E3B4-5C6D-7E8F-9A0B-1C2D3E4F5A6C}', 'AppId={{0F6E5D4C-3B2A-4190-8E7D-6C5B4A3F2E1D}')
$t = $t.Replace('Source: "..\dist\Nikki_Slim\*"', "Source: `"$Bundle\*`"")
$t = $t.Replace('OutputDir=..\dist', "OutputDir=$SetupDir")
$t = $t.Replace('SetupIconFile=..\nikki\assets\nikki.ico', "SetupIconFile=$Repo\nikki\assets\nikki.ico")
$t = $t.Replace('Compression=lzma2/ultra64', 'Compression=lzma2/fast')
$t = $t.Replace('OutputBaseFilename=Nikki_Slim_Setup', 'OutputBaseFilename=Nikki_P6R5_Test_Setup_{#MyAppVersion}')
$t = [regex]::Replace($t, '(?ms)^\[Tasks\].*?(?=^\[)', '')
$t = [regex]::Replace($t, '(?ms)^\[Icons\].*?(?=^\[)', '')
$t = [regex]::Replace($t, '(?ms)^\[Run\].*\z', '')
foreach ($must in @('PrivilegesRequired=lowest', 'DefaultDirName={localappdata}\Programs\{#MyAppName}', '[InstallDelete]', 'Name: "{app}\_internal"', 'Excludes: ".env,.env.local,.env.*.local,.env.*.tmp,.env.bak,\.browser_profile-agent,\.browser_profile-agent\*,\portable.txt,\data,\data\*,\.browser_profile,\.browser_profile\*"', 'CloseApplications=yes')) {
    if (-not $t.Contains($must)) { throw "test script lost: $must" }
}
$iss = "$SetupDir\nikki_p6r5_test.iss"
[IO.File]::WriteAllText($iss, $t, (New-Object Text.UTF8Encoding($true)))
foreach ($ver in @("4.1.1", "4.1.2")) {
    $t0 = Get-Date
    & $Iscc "/DMyAppVersion=$ver" "/Q" $iss
    "ISCC $ver rc=$LASTEXITCODE elapsed=$([int]((Get-Date) - $t0).TotalSeconds)s"
}
Get-ChildItem $SetupDir -Filter *.exe | ForEach-Object { "{0}`t{1:N1} MB`t{2}" -f $_.Name, ($_.Length / 1MB), (Get-FileHash $_.FullName).Hash }
