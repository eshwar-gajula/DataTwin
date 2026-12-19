@echo off
setlocal
cd /d "%~dp0"

echo Setting up the full DataTwin workbench...
where python >nul 2>&1 || goto :missing_python
where node >nul 2>&1 || goto :missing_node
where npm.cmd >nul 2>&1 || goto :missing_node
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)" || goto :missing_python
node -e "const [a,b]=process.versions.node.split('.').map(Number); process.exit(a>20 || (a===20 && b>=19) ? 0 : 1)" || goto :missing_node

if not exist ".venv\Scripts\python.exe" (
  python -m venv .venv || goto :failed
)
".venv\Scripts\python.exe" -m pip install -e "backend[dev]" || goto :failed
call npm.cmd ci || goto :failed
call npm.cmd run build || goto :failed
echo.
echo Setup completed. Run start_datatwin.bat to open the full workbench.
pause
exit /b 0

:missing_python
echo Python 3.12 or newer is required on PATH.
goto :failed
:missing_node
echo Node.js 20.19 or newer with npm is required on PATH.
goto :failed
:failed
echo.
echo Setup could not complete. Review the error above and run setup.bat again.
pause
exit /b 1
