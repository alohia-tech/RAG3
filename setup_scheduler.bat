@echo off
REM RAG3 - Setup Automatic Preflight Check (Every 3 Hours)
REM Run this once to schedule preflight.sh

echo ╔══════════════════════════════════════════════════════╗
echo ║   RAG3 Automatic Scheduler Setup (Every 3 Hours)    ║
echo ╚══════════════════════════════════════════════════════╝
echo.

REM Get project directory
set PROJECT_DIR=%~dp0
set SCRIPT_PATH=%PROJECT_DIR%run_preflight.bat

echo Project directory: %PROJECT_DIR%
echo Script path: %SCRIPT_PATH%
echo.

REM Create wrapper batch file
echo Creating wrapper script...
(
echo @echo off
echo cd /d "%PROJECT_DIR%"
echo bash preflight.sh
echo if errorlevel 1 (
echo     echo.
echo     echo ════════════════════════════════════════════════
echo     echo PREFLIGHT CHECK FAILED!
echo     echo Fix the issues above before running the app
echo     echo ════════════════════════════════════════════════
echo     echo.
echo     pause
echo ) else (
echo     echo.
echo     echo ════════════════════════════════════════════════
echo     echo ✓ ALL CHECKS PASSED - APP IS READY
echo     echo ════════════════════════════════════════════════
echo     echo.
echo )
) > "%SCRIPT_PATH%"

if errorlevel 1 (
    echo ✗ Failed to create wrapper script
    exit /b 1
)

echo ✓ Wrapper script created: %SCRIPT_PATH%
echo.

REM Create scheduled task
echo Creating Windows Task Scheduler task...
echo (This will run preflight.sh every 3 hours)
echo.

REM Task name
set TASK_NAME=RAG3-Preflight-Check

REM Create task to run every 3 hours
powershell -NoProfile -Command ^
  "$action = New-ScheduledTaskAction -Execute '%SCRIPT_PATH%'; " ^
  "$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Hours 3) -RepetitionDuration (New-TimeSpan -Days 365); " ^
  "Register-ScheduledTask -TaskName '%TASK_NAME%' -Action $action -Trigger $trigger -RunLevel Highest -Force | Out-Null; " ^
  "Write-Host 'Task created: %TASK_NAME%'"

if errorlevel 1 (
    echo.
    echo ✗ Failed to create scheduled task
    echo.
    echo Note: This requires Administrator privileges.
    echo Please run this script as Administrator.
    echo.
    pause
    exit /b 1
)

echo.
echo ✓ Scheduled task created!
echo.
echo ╔══════════════════════════════════════════════════════╗
echo ║   SETUP COMPLETE                                     ║
echo ╚══════════════════════════════════════════════════════╝
echo.
echo ✓ Task name: %TASK_NAME%
echo ✓ Schedule: Every 3 hours
echo ✓ Script: %SCRIPT_PATH%
echo.
echo The preflight check will now run automatically every 3 hours.
echo.
echo To view the task:
echo   - Open Task Scheduler (taskschd.msc)
echo   - Look for: %TASK_NAME%
echo.
echo To disable the task:
echo   - Task Scheduler ^> Disable "%TASK_NAME%"
echo.
echo To remove the task:
echo   - Task Scheduler ^> Delete "%TASK_NAME%"
echo   OR: schtasks /delete /tn "%TASK_NAME%" /f
echo.
pause
