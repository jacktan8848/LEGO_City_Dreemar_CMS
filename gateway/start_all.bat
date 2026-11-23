@echo off
rem ================================================================
rem  Dreemar AR Lego City — event-day launcher
rem  Runs the pre-flight check, then starts the TLR gateway (:8080)
rem  and the CMS (:5000), each in its own console window.
rem ================================================================
cd /d %~dp0

echo.
cms\.venv\Scripts\python.exe cms\preflight.py
if errorlevel 1 (
    echo.
    echo  Pre-flight FAILED - fix the FAIL items above and run this again.
    echo.
    pause
    exit /b 1
)

echo.
echo  Starting TLR Gateway on port 8080...
start "TLR Gateway (8080)" cmd /k cms\.venv\Scripts\python.exe tlr_gateway.py

rem Give the gateway a moment to bind its port
timeout /t 2 /nobreak >nul

echo  Starting Dreemar CMS on port 5000...
start "Dreemar CMS (5000)" cmd /k cms\.venv\Scripts\python.exe cms\app.py

echo.
echo  Both services are starting in their own windows.
echo  Close those windows to stop them. Login: admin (see runbook).
echo.
pause
