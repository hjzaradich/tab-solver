# Builds dist\TabSolver\TabSolver.exe with PyInstaller and checks it with both self-tests.
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# PyInstaller's work folder is outside the repo (OneDrive would lock and sync it).
$ErrorActionPreference = "Stop"

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$dist = Join-Path $repo "dist"
$app = Join-Path $dist "TabSolver"
$exe = Join-Path $app "TabSolver.exe"
$work = Join-Path $env:LOCALAPPDATA "TabSolver-build\work"

function Invoke-Native {
    # Runs a native command and stops the script when it fails ($ErrorActionPreference does not cover exit codes).
    param([string]$What, [scriptblock]$Command)
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)" }
}

function Install-IfMissing {
    param([string]$Module, [string]$Requirement)
    & python -c "import $Module" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Invoke-Native "pip install $Requirement" { python -m pip install $Requirement }
    }
}

function Invoke-SelfTest {
    # Runs the exe with a self-test flag, waits, and returns the JSON it wrote (as an object).
    param([string]$Flag, [string[]]$Extra = @())
    $out = Join-Path ([IO.Path]::GetTempPath()) ("tabsolver-selftest-" + [guid]::NewGuid().ToString("N") + ".json")
    try {
        $proc = Start-Process -FilePath $exe -ArgumentList (@($Flag, $out) + $Extra) -Wait -PassThru
        if (-not (Test-Path $out)) { throw "$Flag wrote no result (exit code $($proc.ExitCode))" }
        $text = Get-Content $out -Raw -Encoding UTF8
        Write-Host "--- TabSolver.exe $Flag (exit code $($proc.ExitCode)) ---"
        Write-Host $text
        if ($proc.ExitCode -ne 0) { throw "$Flag exited with code $($proc.ExitCode)" }
        return ($text | ConvertFrom-Json)
    } finally {
        Remove-Item $out -ErrorAction SilentlyContinue
    }
}

Install-IfMissing "webview" "pywebview>=6"
Install-IfMissing "PyInstaller" "pyinstaller>=6"

# Only the app folder is removed; nothing else is ever deleted.
if (Test-Path $app) { Remove-Item $app -Recurse -Force }

Invoke-Native "PyInstaller" {
    python -m PyInstaller (Join-Path $repo "packaging\TabSolver.spec") --noconfirm --distpath $dist --workpath $work
}
if (-not (Test-Path $exe)) { throw "the build did not produce $exe" }

# The second run passes a file argument too, to prove "Open with" arguments still parse.
$sample = Join-Path $repo "src\tabapp\samples\study.musicxml"
$head = Invoke-SelfTest "--selftest" @($sample)
$window = Invoke-SelfTest "--window-selftest"

if (-not ($head.ok -and $head.frozen -and $head.webview)) { throw "--selftest did not report ok, frozen and webview all true" }
if (-not $window.ok) { throw "--window-selftest did not report ok" }

$exeMb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
$folderMb = [math]::Round(((Get-ChildItem $app -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB, 1)
Write-Host ""
Write-Host "Built $exe"
Write-Host "TabSolver.exe: $exeMb MB; dist\TabSolver in total: $folderMb MB"
Write-Host "Both self-tests passed."
