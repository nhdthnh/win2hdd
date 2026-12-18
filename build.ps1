# Đóng gói dist\WinRescue.exe (một file, portable, tự xin quyền admin)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
if (-not (Test-Path .venv)) { python -m venv .venv }
& .venv\Scripts\python.exe -m pip install -q -r requirements.txt
if ($LASTEXITCODE) { throw 'pip lỗi' }
& .venv\Scripts\python.exe -m wr.icons
& .venv\Scripts\pyinstaller.exe --noconfirm --clean --onefile --windowed --uac-admin --name WinRescue --icon app.ico `
    --add-data 'wr\payload;wr\payload' --add-data 'wr\apps.json;wr' --add-data 'app.ico;.' `
    --collect-data customtkinter --collect-data certifi --exclude-module numpy main.py
if ($LASTEXITCODE) { throw 'PyInstaller lỗi' }
Get-Item dist\WinRescue.exe | Select-Object Name, Length
