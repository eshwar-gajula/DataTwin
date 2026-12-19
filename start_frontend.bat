@echo off
setlocal
cd /d "%~dp0"

where npm >nul 2>&1
if errorlevel 1 goto missing_npm

if exist "%~dp0node_modules\.bin\vite.cmd" goto run_frontend
if exist "%~dp0frontend\node_modules\.bin\vite.cmd" goto run_frontend
goto missing_frontend_dependencies

:run_frontend
echo Starting DataTwin frontend at http://127.0.0.1:5173
echo The backend should be running at http://127.0.0.1:8010.
echo Press Ctrl+C to stop the frontend.
call npm --prefix "%~dp0frontend" run dev -- --host 127.0.0.1
goto :eof

:missing_npm
echo [ERROR] Node.js and npm were not found on PATH.
echo Install the project Node.js version, reopen this window, and try again.
pause
exit /b 1

:missing_frontend_dependencies
echo [ERROR] Frontend dependencies were not found.
echo Run npm ci from the DataTwin project folder, then start this script again.
pause
exit /b 1
