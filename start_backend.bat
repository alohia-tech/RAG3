@echo off
REM Double-click to start the backend on port 8002 (frees the port first if needed).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_backend.ps1"
pause
