@echo off
setlocal

rem Drag ActivitiesDefinitions.json (or a config .zip) onto this file in Explorer.
rem The fixed copy is written to the Downloads folder; the original is never changed.

set "SCRIPT=%~dp0.claude\scripts\fix_activity_order.py"
set "PY=python"
if not exist "%PY%" set "PY=py"

set "DOWNLOADS=%USERPROFILE%\Downloads"
if not exist "%DOWNLOADS%\" set "DOWNLOADS="

if not exist "%SCRIPT%" (
    echo.
    echo   ERROR: cannot find the worker script at:
    echo   %SCRIPT%
    echo.
    pause
    exit /b 1
)

if "%~1"=="" (
    echo.
    echo   Fix Activity Order
    echo   ------------------
    echo   Drag an ActivitiesDefinitions.json file - or a whole config .zip -
    echo   onto this .bat file in Explorer.
    echo.
    echo   You get a "_ordered" copy in your Downloads folder.
    echo   The original is never modified.
    echo.
    pause
    exit /b 1
)

echo.
echo   Fix Activity Order
echo   ------------------

:next
if "%~1"=="" goto done
echo.
if exist "%~1\*" (
    rem a dropped folder is fixed in place
    "%PY%" -I "%SCRIPT%" "%~1" --brief
) else if defined DOWNLOADS (
    "%PY%" -I "%SCRIPT%" "%~1" -o "%DOWNLOADS%\%~n1_ordered%~x1" --brief
) else (
    "%PY%" -I "%SCRIPT%" "%~1" --brief
)
if errorlevel 1 (
    echo.
    echo   ^>^> FAILED on %~nx1
)
shift
goto next

:done
echo.
echo   Done.
echo.
pause
