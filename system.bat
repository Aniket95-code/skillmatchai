@echo off
setlocal
title SkillMatch AI - System Launcher

set "ROOT_DIR=%~dp0"
set "BACKEND_DIR=%ROOT_DIR%skillmatchai-backend"
set "FRONTEND_DIR=%ROOT_DIR%skillmatchai"

echo ==================================================
echo   Starting SkillMatch AI (Backend + Frontend)
echo ==================================================
echo.

if not exist "%BACKEND_DIR%\main.py" (
    echo [ERROR] Backend directory not found at "%BACKEND_DIR%"
    pause
    exit /b 1
)

if not exist "%FRONTEND_DIR%\package.json" (
    echo [ERROR] Frontend directory not found at "%FRONTEND_DIR%"
    pause
    exit /b 1
)

echo [1/2] Launching Backend (FastAPI on http://localhost:8000)...
if exist "%BACKEND_DIR%\.venv\Scripts\activate.bat" (
    start "SkillMatch Backend (Port 8000)" cmd /k "cd /d "%BACKEND_DIR%" && call .venv\Scripts\activate.bat && python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload"
) else (
    start "SkillMatch Backend (Port 8000)" cmd /k "cd /d "%BACKEND_DIR%" && python -m uvicorn main:app --host 0.0.0.0 --port 8000 --reload"
)

echo [2/2] Launching Frontend (Next.js on http://localhost:4028)...
start "SkillMatch Frontend (Port 4028)" cmd /k "cd /d "%FRONTEND_DIR%" && npm run dev"

echo.
echo Both services are starting in separate windows:
echo   - Frontend : http://localhost:4028
echo   - Backend  : http://localhost:8000 (Docs: http://localhost:8000/docs)
echo   - Ollama   : Ensure Ollama is running for phi3:latest backup (http://localhost:11434)
echo.
endlocal
