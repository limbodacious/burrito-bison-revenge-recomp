@echo off
setlocal
set "SWF=%~f1"
cd /d "%~dp0"
if "%~1"=="" (
  echo Drag your bbr_k.swf file onto Build.bat.
  goto :stop
)
set "OK=import sys,struct;sys.exit(not(sys.version_info>=(3,11) and struct.calcsize('P')==8))"
rem Use the Python already on this PC if it is new enough.
set "PY=py -3"
%PY% -c "%OK%" >nul 2>&1 && goto :build
set "PY=python"
%PY% -c "%OK%" >nul 2>&1 && goto :build
set "PY=pytool\tools\python.exe"
if exist "%PY%" goto :build
if not exist pytool mkdir pytool
echo Downloading a private copy of Python, nothing is installed...
"%SystemRoot%\System32\curl.exe" -sfL -o pytool\python.zip https://www.nuget.org/api/v2/package/python/3.13.17 || goto :nopython
"%SystemRoot%\System32\certutil.exe" -hashfile pytool\python.zip SHA256 | "%SystemRoot%\System32\findstr.exe" /i /x "dce409744b088f94c6e37ba41f8100c384c27e029e843237364c602d30d475e5" >nul || goto :nopython
"%SystemRoot%\System32\tar.exe" -xf pytool\python.zip -C pytool || goto :nopython
:build
set "MADE="
if exist build\game if not exist build\converting set "MADE=1"
if defined MADE (
  %PY% -I tools\build_win.py all || goto :stop
) else (
  %PY% -I tools\from_swf.py "%SWF%" || goto :stop
)
if not defined BBR_KEEP if exist pytool rmdir /s /q pytool
echo.
echo Done: build\win\app\BurritoBisonRevenge.exe
if not defined NOPAUSE (
  explorer build\win\app
  pause
)
exit /b 0
:nopython
echo Build stopped. Could not download or verify Python.
:stop
if not defined NOPAUSE pause
exit /b 1
