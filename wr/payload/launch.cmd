@echo off
rem Chay trong WinPE: tim phan vung dem roi giao cho engine.cmd.
title WinRescue
color 1F
echo.
echo   WinRescue - dang khoi dong moi truong cai dat, xin dung tat may...
wpeinit
set "JOB=@JOB@"
set "S="
for /L %%N in (1,1,30) do (
  if not defined S (
    for %%L in (C D E F G H I J K L M N O P Q R S T U V W Y Z) do if exist "%%L:\WRSETUP\%JOB%\engine.cmd" set "S=%%L:\WRSETUP\%JOB%"
    if not defined S ping -n 3 127.0.0.1 >nul
  )
)
if not defined S (
  echo.
  echo   KHONG TIM THAY PHAN VUNG DEM ^(thieu driver o dia?^).
  echo   Chua co gi bi xoa. Nhan phim bat ky de quay lai Windows cu.
  pause >nul
  wpeutil reboot
  exit /b 1
)
call "%S%\engine.cmd" PE
