@echo off
rem Chi dang ky tac vu ngam roi thoat; phan cai dat chay trong post.ps1 -Worker
powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0post.ps1"
