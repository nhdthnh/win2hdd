@echo off
rem ---------------------------------------------------------------------
rem  Engine cai dat dung chung cho WinPE (tham so PE) va chay truc tiep.
rem  Nguyen tac: moi kiem tra phai dat TRUOC khi format. Dich cai va phan
rem  vung boot duoc nhan bang file dau vet, khong doan theo ky tu o dia.
rem ---------------------------------------------------------------------
setlocal EnableExtensions DisableDelayedExpansion
set "ENV=%~1"
set "STAGE=%~dp0"
set "STAGE=%STAGE:~0,-1%"
set "SDRV=%~d0"
call "%STAGE%\job.cmd"
set "LOG=%STAGE%\engine.log"
set "ALL=C D E F G H I J K L M N O P Q R S T U V W Y Z"
set "T="
set "B="
set "BMOUNT="
set "WIPED="
echo ==== %DATE% %TIME% job %JOB% env %ENV% >>"%LOG%"

call :step 1 "Kiem tra dich cai, phan vung boot va file nguon"
for %%L in (%ALL%) do if exist "%%L:\WRTARGET_%JOB%.tag" set "T=%%L:"
if not defined T call :fail "Khong nhan ra phan vung dich (BitLocker dang khoa hoac thieu driver o dia)" & goto :stop
if /i "%T%"=="%SDRV%" call :fail "Dich trung voi phan vung dem" & goto :stop
if "%BOOT_IS_TARGET%"=="1" (set "B=%T%") else call :findboot
if not defined B call :fail "Khong tim thay phan vung khoi dong" & goto :stop
set "IMG=%SDRV%%WIMREL%"
if not exist "%IMG%" call :fail "Khong thay file anh %IMG%" & goto :stop
if not exist "%STAGE%\scratch" mkdir "%STAGE%\scratch"
dism /English /Get-ImageInfo "/ImageFile:%IMG%" /Index:%WIMINDEX% >>"%LOG%" 2>&1
if errorlevel 1 call :fail "File anh hong hoac DISM khong doc duoc" & goto :stop
echo target=%T% boot=%B% img=%IMG% >>"%LOG%"

set "TRY=0"
:again
set /a TRY+=1
if /i "%MODE%"=="OLD" goto :keepold
call :step 2 "Format phan vung dich %T%"
set "WIPED=1"
format %T% /FS:NTFS /Q /Y /X /V:Windows >>"%LOG%" 2>&1
if errorlevel 1 (
  >"%STAGE%\fmt.txt" echo select volume %T%
  >>"%STAGE%\fmt.txt" echo format fs=ntfs quick label=Windows override
  diskpart /s "%STAGE%\fmt.txt" >>"%LOG%" 2>&1
  if errorlevel 1 call :fail "Khong format duoc %T%" & goto :stop
)
goto :apply

:keepold
rem Cai sach nhung khong format: chuyen Windows cu vao Windows.old (lay lai duoc file, tai khoan cu)
if %TRY% GTR 1 (
  call :step 2 "Xoa ban cai do dang tren %T%"
  for %%D in ("Windows" "Program Files" "Program Files (x86)" "ProgramData" "Users" "PerfLogs" "Recovery") do if exist "%T%\%%~D" rd /s /q "%T%\%%~D" >>"%LOG%" 2>&1
  goto :apply
)
call :step 2 "Chuyen Windows cu vao %T%\Windows.old"
set "OLD=%T%\Windows.old"
for /L %%N in (1,1,9) do if exist "%OLD%" if not exist "%T%\Windows.old.%%N" ren "%OLD%" "Windows.old.%%N" >>"%LOG%" 2>&1
if exist "%OLD%" call :fail "Da co qua nhieu thu muc Windows.old tren %T%" & goto :stop
mkdir "%OLD%" >>"%LOG%" 2>&1
call :moveold "Windows"
if exist "%T%\Windows\System32" (
  rd "%OLD%" >nul 2>&1
  call :fail "Khong chuyen duoc thu muc Windows cu"
  goto :stop
)
set "WIPED=1"
for %%D in ("Program Files" "Program Files (x86)" "ProgramData" "Users" "PerfLogs" "Recovery") do call :moveold "%%~D"
attrib +h "%OLD%\ProgramData" >nul 2>&1
rd "%T%\Documents and Settings" >nul 2>&1
for %%F in (pagefile.sys hiberfil.sys swapfile.sys) do del /f /q /a "%T%\%%F" >nul 2>&1
for %%D in ("Program Files" "ProgramData" "Users") do if exist "%T%\%%~D" call :fail "Khong chuyen duoc %%~D vao Windows.old" & goto :stop

:apply
call :step 3 "Bung Windows len %T% (lan %TRY%)"
dism /English /Apply-Image "/ImageFile:%IMG%" /Index:%WIMINDEX% /ApplyDir:%T%\ "/ScratchDir:%STAGE%\scratch" "/LogPath:%STAGE%\dism.log"
if errorlevel 1 (
  echo apply failed, try %TRY% >>"%LOG%"
  if %TRY% LSS 2 goto :again
  call :fail "Bung anh Windows that bai, xem dism.log"
  goto :stop
)
if not exist "%T%\Windows\System32\ntoskrnl.exe" call :fail "Anh sau khi bung khong co Windows" & goto :stop

call :step 4 "Nap driver da sao luu"
if exist "%STAGE%\drivers\*" (
  dism /English /Image:%T%\ /Add-Driver "/Driver:%STAGE%\drivers" /Recurse "/ScratchDir:%STAGE%\scratch" "/LogPath:%STAGE%\dism.log"
  if errorlevel 1 echo WARN: mot so driver khong nap duoc >>"%LOG%"
)

call :step 5 "Chep cau hinh tu dong va phan mem"
if not exist "%T%\Windows\Panther" mkdir "%T%\Windows\Panther"
copy /y "%STAGE%\unattend.xml" "%T%\Windows\Panther\unattend.xml" >>"%LOG%" 2>&1
if errorlevel 1 call :fail "Khong chep duoc unattend.xml" & goto :stop
if exist "%STAGE%\post" (
  xcopy "%STAGE%\post" "%T%\WRPOST" /E /I /H /Y /Q >>"%LOG%" 2>&1
  if errorlevel 1 echo WARN: chep bo phan mem bi loi >>"%LOG%"
)

call :step 6 "Tao file khoi dong %FW%"
if "%FW%"=="UEFI" (set "STORE=%B%\EFI\Microsoft\Boot\BCD") else set "STORE=%B%\Boot\BCD"
for %%G in (%OLD_ENTRIES%) do bcdedit /store "%STORE%" /delete %%G /f >>"%LOG%" 2>&1
set "BCDTRY=0"
:bcd
set /a BCDTRY+=1
bcdboot %T%\Windows /s %B% /f %FW% >>"%LOG%" 2>&1
if errorlevel 1 (
  if %BCDTRY% LSS 2 (
    attrib -h -s -r "%STORE%" >nul 2>&1
    ren "%STORE%" BCD.wrold >>"%LOG%" 2>&1
    goto :bcd
  )
  call :fail "bcdboot that bai"
  goto :stop
)
if "%FW%"=="BIOS" bootsect /nt60 %B% >>"%LOG%" 2>&1

call :step 7 "Don dep"
rem Xoa thong tin nhay cam khoi phan vung dem
del /f /q "%STAGE%\unattend.xml" >nul 2>&1
if exist "%T%\WRPOST\config.json" rd /s /q "%STAGE%\post" >nul 2>&1
del /f /q "%B%\WRBOOT_%JOB%.tag" >nul 2>&1
del /f /q "%T%\WRTARGET_%JOB%.tag" >nul 2>&1
if defined BMOUNT mountvol %B% /D >nul 2>&1
echo ok>"%STAGE%\done.tag"
echo [[DONE]]
echo ==== DONE %TIME% >>"%LOG%"
if /i not "%ENV%"=="PE" exit /b 0
echo.
echo   HOAN TAT. May se khoi dong vao Windows moi sau vai giay...
ping -n 6 127.0.0.1 >nul
wpeutil reboot
exit /b 0

:step
echo.
echo [[STEP %~1]] %~2
echo ---- step %~1 %TIME% %~2 >>"%LOG%"
exit /b 0

:moveold
if not exist "%T%\%~1" exit /b 0
attrib -h -s -r "%T%\%~1" >nul 2>&1
move "%T%\%~1" "%OLD%\%~1" >>"%LOG%" 2>&1
exit /b 0

:findboot
for %%L in (%ALL%) do if exist "%%L:\WRBOOT_%JOB%.tag" set "B=%%L:"
if defined B exit /b 0
set "FREE="
for %%L in (S T U V W R Q P O N M L K) do if not defined FREE call :isfree %%L
if not defined FREE exit /b 1
for /f "tokens=1" %%V in ('mountvol ^| find "\\?\Volume"') do if not defined B call :tryvol "%%V"
exit /b 0

:isfree
mountvol %1: /L >nul 2>&1 && exit /b 0
if not exist %1:\ set "FREE=%1:"
exit /b 0

:tryvol
mountvol %FREE% %~1 >nul 2>&1 || exit /b 1
if exist "%FREE%\WRBOOT_%JOB%.tag" (
  set "B=%FREE%"
  set "BMOUNT=1"
) else mountvol %FREE% /D >nul 2>&1
exit /b 0

:fail
echo.
echo [[FAIL]] %~1
echo FAIL: %~1 >>"%LOG%"
exit /b 0

:stop
if defined BMOUNT mountvol %B% /D >nul 2>&1
if /i not "%ENV%"=="PE" exit /b 1
echo.
if not defined WIPED (
  echo   CHUA CO DU LIEU NAO BI XOA. Nhan phim bat ky de quay lai Windows cu.
  pause >nul
  wpeutil reboot
  exit /b 1
)
rem Dat lai dau vet dich de co the chay lai engine bang tay
>"%T%\WRTARGET_%JOB%.tag" echo retry
if /i "%MODE%"=="OLD" (echo   Windows cu da nam trong %T%\Windows.old, file cua ban van con.) else echo   Phan vung dich da bi format nen Windows cu khong con.
echo   Nhat ky: %LOG%
echo   Cua so lenh duoc giu lai. De thu lai, go:  "%STAGE%\engine.cmd" PE
cmd /k
exit /b 1
