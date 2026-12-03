$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
if ($env:OS -ne 'Windows_NT') { throw 'Build this package on Windows.' }
python -m venv .venv-build
if ($LASTEXITCODE -ne 0) { throw 'Cannot create build environment.' }
$Python = Join-Path $PWD '.venv-build\Scripts\python.exe'
& $Python -m pip install -r requirements.txt 'pyinstaller==6.17.0'
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
# Both executables share the same support directory in the portable ZIP.
& $Python -m PyInstaller --noconfirm --clean --onedir --console --name AutoGC-worker --add-data 'play_templates.npz;.' --add-data 'tower_templates.npz;.' autoplay.py
if ($LASTEXITCODE -ne 0) { throw 'Worker build failed.' }
& $Python -m PyInstaller --noconfirm --clean --onedir --windowed --name AutoGC gui.py
if ($LASTEXITCODE -ne 0) { throw 'GUI build failed.' }
Copy-Item dist\AutoGC-worker\AutoGC-worker.exe dist\AutoGC\
Copy-Item dist\AutoGC-worker\_internal\* dist\AutoGC\_internal\ -Recurse -Force
& dist\AutoGC\AutoGC-worker.exe --help
if ($LASTEXITCODE -ne 0) { throw 'Packaged worker smoke test failed.' }
Compress-Archive -Path dist\AutoGC -DestinationPath dist\AutoGC-Windows.zip -Force
Write-Host 'Ready: dist\AutoGC-Windows.zip'
