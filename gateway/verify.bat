@echo off
rem ================================================================
rem  Dreemar CMS — 交付包一键自检
rem
rem  双击运行，或在命令行执行：
rem      gateway\verify.bat
rem
rem  退出码 0 = 环境就绪，可以启动 start_all.bat
rem ================================================================
setlocal
cd /d %~dp0

echo.
echo ================================================================
echo   Dreemar CMS - Delivery Package Self-Check
echo ================================================================

if exist .venv\Scripts\python.exe (
    set PY=.venv\Scripts\python.exe
    echo   Using: .venv\Scripts\python.exe
) else (
    set PY=python
    echo   No .venv found, using system python.
    echo   Create it with:  python -m venv .venv
    echo                    .venv\Scripts\pip install -r cms\requirements.txt
    echo                    pip install paho-mqtt
    echo.
)

%PY% verify.py
set RC=%errorlevel%

echo.
if "%RC%"=="0" (
    echo   RESULT: PASS - ready to start.
    echo   Run:  start_all.bat
) else (
    echo   RESULT: FAIL - fix the FAIL items above, then run this again.
)
echo.
pause
exit /b %RC%
