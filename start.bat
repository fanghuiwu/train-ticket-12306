@echo off
chcp 65001 > nul 2>&1
title EEE

echo ========================================
echo   EEE 12306 - Starting...
echo ========================================
echo.

echo [1/2] Starting Backend (FastAPI :8000)...
cd /d "%~dp0backend"
start "EEE-Backend" cmd /k "cd /d %~dp0backend && python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"

echo [2/2] Starting Frontend (Vite :5173)...
cd /d "%~dp0train-ticket"
start "EEE-Frontend" cmd /k "cd /d %~dp0train-ticket && npm run dev"

echo.
echo ========================================
echo   Backend:  http://localhost:8000
echo   Frontend: http://localhost:5173
echo   API Docs: http://localhost:8000/docs
echo ========================================

timeout /t 3 /nobreak > nul 2>&1
start "" http://localhost:5173

echo Done. Press any key to close...
pause > nul
