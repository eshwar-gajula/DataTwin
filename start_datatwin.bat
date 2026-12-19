@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto :setup_required
if not exist "frontend\dist\index.html" goto :setup_required
echo DataTwin is starting at http://127.0.0.1:8010
echo Keep this window open while using the workbench.
".venv\Scripts\python.exe" -m uvicorn datatwin.main:app --app-dir backend/src --host 127.0.0.1 --port 8010
if errorlevel 1 goto :failed
exit /b 0

:setup_required
echo Run setup.bat first to install dependencies and build the interface.
goto :failed
:failed
pause
exit /b 1
