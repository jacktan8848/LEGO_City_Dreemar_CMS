@echo off
rem ================================================================
rem  Dreemar CMS v2 (enterprise teaching-platform UI) — launcher
rem  Self-contained: uses this folder's own .venv and database.
rem  Gateway (..\tlr_gateway.py) is launched read-only from the
rem  shared gateway folder; CMS listens on 5001 so it can run side
rem  by side with the original CMS on 5000.
rem ================================================================
cd /d %~dp0
set CMS_PORT=5001

echo.
echo  Running pre-flight checks (CMS v2 on port %CMS_PORT%)...
.venv\Scripts\python.exe preflight.py
if errorlevel 1 (
    echo.
    echo  Pre-flight FAILED - fix the FAIL items above and try again.
    pause
    exit /b 1
)

echo.
echo  Starting TLR Gateway on port 8080...
start "TLR Gateway (8080)" cmd /k .venv\Scripts\python.exe ..\tlr_gateway.py

rem Give the gateway a moment to bind its port
timeout /t 2 /nobreak >nul

echo  Starting Dreemar CMS v2 on port %CMS_PORT%...
start "Dreemar CMS v2 (%CMS_PORT%)" cmd /k .venv\Scripts\python.exe app.py

echo.
echo  Both services are starting in their own windows.
echo  Open:  http://localhost:%CMS_PORT%   (login: admin / dreemar2026)
echo  Close those windows to stop them.
echo.
pause
