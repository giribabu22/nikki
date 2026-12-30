<#
.SYNOPSIS
    Build Nikki for Windows with selectable release name, git branch, size profile, and format.
.EXAMPLE
    .\scripts\release\build_windows.ps1
    .\scripts\release\build_windows.ps1 -ReleaseName "v5.0.0-win" -Branch "main" -Profile slim -Format inno -Rebuild
    .\scripts\release\build_windows.ps1 -ReleaseName "v5.0.0-lite" -Profile ultra-slim -Format zip
#>
[CmdletBinding()]
param(
    [string]$ReleaseName = "",
    [string]$Branch = "",
    [ValidateSet("", "slim", "ultra-slim", "full")]
    [string]$Profile = "",
    [ValidateSet("", "inno", "zip", "pyinstaller", "msix", "check")]
    [string]$Format = "",
    [switch]$Rebuild,
    [switch]$SkipGitCheckout
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
Set-Location $Root

function Select-Python {
    $venvPy = Join-Path $Root ".venv\Scripts\python.exe"
    if (Test-Path $venvPy) { return $venvPy }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw "Python not found. Activate .venv or install Python 3.11+."
}

function Prompt-IfEmpty {
    param([string]$Current, [string]$PromptText, [string]$Default)
    if ($Current -ne "") { return $Current }
    $answer = Read-Host "$PromptText [$Default]"
    if ([string]::IsNullOrWhiteSpace($answer)) { return $Default }
    return $answer.Trim()
}

$CurrentBranch = (git rev-parse --abbrev-ref HEAD).Trim()
$DefaultVersion = "v5.0.0"
$VersionFile = Join-Path $Root "nikki\core\version.py"
if (Test-Path $VersionFile) {
    $match = Select-String -Path $VersionFile -Pattern 'APP_VERSION\s*=\s*"([^"]+)"' | Select-Object -First 1
    if ($match) { $DefaultVersion = "v$($match.Matches.Groups[1].Value)" }
}

Write-Host "=== Nikki Windows Build Script ===" -ForegroundColor Cyan
$ReleaseName = Prompt-IfEmpty $ReleaseName "Release name" $DefaultVersion
$Branch = Prompt-IfEmpty $Branch "Git branch to build from" $CurrentBranch
$Profile = Prompt-IfEmpty $Profile "Bundle profile (slim / ultra-slim / full)" "slim"
$Format = Prompt-IfEmpty $Format "Build format (inno / zip / pyinstaller / msix / check)" "inno"

if (-not $SkipGitCheckout -and $Branch -ne $CurrentBranch) {
    $dirty = git status --porcelain
    if ($dirty) {
        throw "Working tree has uncommitted changes. Commit/stash them or pass -SkipGitCheckout to build the current tree."
    }
    Write-Host "Switching to branch '$Branch'..." -ForegroundColor Yellow
    git checkout $Branch
    if ($LASTEXITCODE -ne 0) { throw "git checkout $Branch failed." }
}

$Python = Select-Python
$ArgsList = @("scripts/build_package.py", "--format", $Format)

if ($Profile -eq "slim" -or $Profile -eq "ultra-slim") {
    $ArgsList += "--slim"
}
if ($Profile -eq "ultra-slim") {
    $env:NIKKI_ULTRA_SLIM = "1"
    Write-Host "Ultra-slim enabled: opengl32sw.dll will be excluded (requires hardware OpenGL drivers)." -ForegroundColor Yellow
} else {
    Remove-Item Env:NIKKI_ULTRA_SLIM -ErrorAction SilentlyContinue
}
if ($Rebuild) {
    $ArgsList += "--rebuild"
}
if ($Format -ne "check" -and $Format -ne "pyinstaller") {
    $ArgsList += @("--release-name", $ReleaseName)
}

Write-Host ""
Write-Host "Build Summary:" -ForegroundColor Green
Write-Host "  Release : $ReleaseName"
Write-Host "  Branch  : $Branch"
Write-Host "  Profile : $Profile"
Write-Host "  Format  : $Format"
Write-Host "  Command : $Python $($ArgsList -join ' ')"
Write-Host ""

& $Python @ArgsList
exit $LASTEXITCODE
