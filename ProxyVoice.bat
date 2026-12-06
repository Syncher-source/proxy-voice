@echo off
rem Proxy Voice launcher.
rem First run: installs a private Python with the AI libraries into engine\python
rem (about 3.6 GB, nothing outside this folder). Then starts the app without a console.
cd /d "%~dp0"

rem Windows limits file paths to 260 characters, and the AI libraries go up to about
rem 150 characters deep inside this folder. Tested: works up to about 130, fails at 140.
set "PV_DIR=%~dp0"
if not "%PV_DIR:~110,1%"=="" goto too_long

if not exist "engine\python\pythonw.exe" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "engine\setup.ps1"
    if errorlevel 1 (
        pause
        exit /b 1
    )
)
start "" "engine\python\pythonw.exe" "proxy_voice.py"
exit /b 0

:too_long
echo.
echo Proxy Voice cannot run from this folder: its path is too long for Windows.
echo.
echo   %PV_DIR%
echo.
echo Move the Proxy Voice folder to a short path (at most 110 characters),
echo for example C:\ProxyVoice, and start ProxyVoice.bat from there.
echo.
pause
exit /b 1
