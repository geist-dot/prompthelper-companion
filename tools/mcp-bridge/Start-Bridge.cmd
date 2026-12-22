@echo off
setlocal
cd /d "%~dp0" || exit /b 1

if not exist ".env" (
    copy /y ".env.example" ".env" >nul || goto failed
    echo Fill in .env, save it, then run Start-Bridge.cmd again.
    start "" notepad.exe "%CD%\.env"
    pause
    exit /b 0
)

if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto failed
)
".venv\Scripts\python.exe" -c "import dotenv, starlette, uvicorn" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
)

if exist "cloudflared.yml" (
    ".venv\Scripts\python.exe" bridge.py --tunnel-config cloudflared.yml
) else (
    echo Starting MCP bridge with the existing .env settings.
    ".venv\Scripts\python.exe" bridge.py
)
if errorlevel 1 goto failed
exit /b 0

:failed
echo Bridge startup failed. See the message above.
pause
exit /b 1
