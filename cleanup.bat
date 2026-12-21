@echo off
REM Cleanup Script - Kill zombie processes and restart backend/frontend cleanly
REM Run this whenever you get port conflicts or stuck connections

echo.
echo ========================================
echo RAG3 Cleanup & Restart Script
echo ========================================
echo.

REM Kill all Python processes
echo [1/5] Killing all Python processes...
taskkill /F /IM python.exe >nul 2>&1
if errorlevel 0 (
    echo ✓ Python processes killed
) else (
    echo ✓ No Python processes found
)

REM Kill all Node processes
echo [2/5] Killing all Node processes...
taskkill /F /IM node.exe >nul 2>&1
if errorlevel 0 (
    echo ✓ Node processes killed
) else (
    echo ✓ No Node processes found
)

REM Wait for ports to be released
echo [3/5] Waiting 3 seconds for ports to release...
timeout /t 3 /nobreak

REM Clear npm cache
echo [4/5] Clearing npm cache...
cd /d c:\Users\dell\OneDrive\Desktop\RAG3\frontend
call npm cache clean --force >nul 2>&1
echo ✓ Cache cleared

REM Restart backend
echo [5/5] Starting backend on port 8002...
cd /d c:\Users\dell\OneDrive\Desktop\RAG3\backend
start "RAG3 Backend" cmd /k "venv\Scripts\activate && uvicorn app.main:app --host 0.0.0.0 --port 8002 --reload"

REM Wait for backend to start
timeout /t 3 /nobreak

REM Restart frontend
echo Starting frontend on port 5173...
cd /d c:\Users\dell\OneDrive\Desktop\RAG3\frontend
start "RAG3 Frontend" cmd /k "npm run dev"

echo.
echo ========================================
echo ✓ Cleanup Complete!
echo ========================================
echo.
echo Backend: http://localhost:8002
echo Frontend: http://localhost:5173
echo.
echo Monitor both windows above.
echo Close this window when both are running.
echo.
pause
