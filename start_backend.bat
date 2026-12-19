@echo off
setlocal
cd /d "%~dp0"

set "DATATWIN_PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%DATATWIN_PYTHON%" goto missing_python

"%DATATWIN_PYTHON%" -c "import fastapi, sqlalchemy, uvicorn" >nul 2>&1
if errorlevel 1 goto missing_backend_dependencies

echo Starting DataTwin backend at http://127.0.0.1:8010
echo Press Ctrl+C to stop the backend.
"%DATATWIN_PYTHON%" -m uvicorn datatwin.main:app --app-dir "%~dp0backend\src" --reload --host 127.0.0.1 --port 8010
goto :eof

:missing_python
echo [ERROR] The project Python environment was not found at .venv\Scripts\python.exe.
echo Create and install it with:
echo   py -m venv .venv
echo   .venv\Scripts\python.exe -m pip install -e "backend[dev]"
pause
exit /b 1

:missing_backend_dependencies
echo [ERROR] DataTwin backend dependencies are missing from the project .venv.
echo Install them with: .venv\Scripts\python.exe -m pip install -e "backend[dev]"
pause
exit /b 1
