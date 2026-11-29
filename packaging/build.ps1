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

function Test-PythonModule {
    # True when python can find the module. find_spec writes nothing to stderr, which matters:
    # in Windows PowerShell 5.1 any stderr output from a native command is an error under "Stop".
    param([string]$Module)
    & python -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('$Module') else 1)"
    return ($LASTEXITCODE -eq 0)
}

function Install-IfMissing {
    param([string]$Module, [string]$Requirement)
    if (-not (Test-PythonModule $Module)) {
        Invoke-Native "pip install $Requirement" { python -m pip install $Requirement }
    }
}

function Invoke-SelfTest {
    # Runs the exe with a self-test flag, waits (up to $TimeoutSeconds), and returns the JSON it wrote.
    param([string]$Flag, [int]$TimeoutSeconds, [string[]]$Extra = @())
    $out = Join-Path ([IO.Path]::GetTempPath()) ("tabsolver-selftest-" + [guid]::NewGuid().ToString("N") + ".json")
    try {
        # Start-Process does not quote array elements, so each argument is quoted here (paths may hold spaces).
        $argText = (@($Flag, $out) + $Extra | ForEach-Object { '"' + $_ + '"' }) -join " "
        $proc = Start-Process -FilePath $exe -ArgumentList $argText -PassThru
        if (-not $proc.WaitForExit($TimeoutSeconds * 1000)) {
            & taskkill /PID $proc.Id /T /F | Out-Null
            throw "$Flag did not finish within $TimeoutSeconds seconds; it was stopped"
        }
        $proc.WaitForExit()  # lets ExitCode settle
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

# The licences travel with the app: Tab Solver's own, and the notices of everything inside
# this build (generated from PyInstaller's lists, so they always match the build).
Copy-Item (Join-Path $repo "LICENSE") (Join-Path $app "LICENSE.txt")
$notices = Join-Path $app "THIRD-PARTY-NOTICES.txt"
Invoke-Native "third-party notices" {
    python (Join-Path $repo "packaging\third_party_notices.py") (Join-Path $work "TabSolver") $notices
}
if (-not (Test-Path $notices)) { throw "the build did not produce $notices" }

# The second run passes a file argument too, to prove "Open with" arguments still parse.
$sample = Join-Path $repo "src\tabapp\samples\study.musicxml"
$head = Invoke-SelfTest "--selftest" 120 @($sample)
$window = Invoke-SelfTest "--window-selftest" 180

if (-not ($head.ok -and $head.frozen -and $head.webview)) { throw "--selftest did not report ok, frozen and webview all true" }
if (-not $window.ok) { throw "--window-selftest did not report ok" }

$exeMb = [math]::Round((Get-Item $exe).Length / 1MB, 1)
$folderMb = [math]::Round(((Get-ChildItem $app -Recurse -File | Measure-Object Length -Sum).Sum) / 1MB, 1)
Write-Host ""
Write-Host "Built $exe"
Write-Host "TabSolver.exe: $exeMb MB; dist\TabSolver in total: $folderMb MB"
Write-Host "Both self-tests passed."
