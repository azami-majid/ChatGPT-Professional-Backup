# Build a relocatable onedir EXE; run on Windows with Python 3.11/3.12 x64 installed.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
function Check-Exit { if ($LASTEXITCODE -ne 0) { throw "Command failed: $LASTEXITCODE" } }
if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv .build-venv; Check-Exit }
elseif (Get-Command python -ErrorAction SilentlyContinue) { & python -m venv .build-venv; Check-Exit }
else { throw "Install Python 3.11 or 3.12 x64 from python.org first." }
$Python = Join-Path $PSScriptRoot '.build-venv\Scripts\python.exe'
& $Python -m pip install -r requirements.txt 'pyinstaller>=6,<7'; Check-Exit
$env:REQUIRE_BROWSER_TESTS = "1"
& $Python -m unittest -v tests; Check-Exit
Remove-Item Env:REQUIRE_BROWSER_TESTS
& $Python -m PyInstaller --noconfirm --clean --onedir --windowed --name 'ChatGPTProfessionalBackup' --collect-all playwright --collect-all markdown_it app.py; Check-Exit
Copy-Item README-FA.txt,TEST-REPORT.txt -Destination 'dist\ChatGPTProfessionalBackup' -Force
$Output = Join-Path $PSScriptRoot 'dist\ChatGPTProfessionalBackup'
Write-Host "Portable folder: $Output" -ForegroundColor Green
Write-Host 'Keep the entire folder, including _internal. Microsoft Edge or Chrome must be installed.'
