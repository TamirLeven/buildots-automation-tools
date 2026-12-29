"""Build the shareable single-file 'Name Classification Groups.bat'.

The .bat carries the PowerShell engine inside itself: cmd runs the header, then
extracts everything past it to a temp .ps1 and runs that. One file to send to a
colleague, and nothing at all to install - Windows PowerShell is already there.

Run after any change to name_classification_groups.ps1:
    python -I .claude/scripts/build_standalone_bat.py
"""

import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE = HERE / "name_classification_groups.ps1"
OUT = HERE.parent.parent / "Name Classification Groups.bat"

HEADER = r"""@echo off
setlocal enabledelayedexpansion
title Name Classification Groups

rem ===================================================================
rem  NAME CLASSIFICATION GROUPS - self-contained, safe to copy anywhere.
rem  Needs nothing installed: the engine below is PowerShell, which
rem  ships with Windows.
rem
rem  Everything after line __PYLINE__ is the engine. Rebuild with
rem  .claude/scripts/build_standalone_bat.py - never hand-edit it here.
rem ===================================================================

set "PATHFILE=%TEMP%\ncg_out_%RANDOM%.txt"
set "TMPPS=%TEMP%\ncg_engine_%RANDOM%.ps1"

where powershell >nul 2>&1
if errorlevel 1 (
  echo.
  echo   ERROR: Windows PowerShell was not found on this computer.
  echo   It normally lives in
  echo     %SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe
  echo.
  pause
  exit /b 9
)

rem ---- unpack the embedded engine -----------------------------------
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "Get-Content -LiteralPath '%~f0' -Encoding UTF8 | Select-Object -Skip __PYLINE__ | Set-Content -LiteralPath '%TMPPS%' -Encoding UTF8" >nul 2>&1

if not exist "%TMPPS%" (
  echo.
  echo   ERROR: could not unpack the engine to %TMPPS%
  echo   Check that you can write to your TEMP folder.
  echo.
  pause
  exit /b 8
)

cls
powershell -NoProfile -ExecutionPolicy Bypass -File "%TMPPS%" -ConfirmFirst -PromptForFiles -PathFile "%PATHFILE%" %*
set "RC=%ERRORLEVEL%"

echo.
if "%RC%"=="2" (
  echo  ####################################################################
  echo  #   NOT FINISHED - some groups are still unnamed.                  #
  echo  #   You are missing some of the project's CU / zone row configs.   #
  echo  #   Run this again with ALL of them, plus the classification.      #
  echo  #   A file was still saved so you can compare - do NOT upload it.  #
  echo  ####################################################################
) else if "%RC%"=="0" (
  echo   Done - see SAVED TO above for the file name.
) else if "%RC%"=="1" (
  echo   Stopped. Nothing was saved.
) else (
  echo   Something went wrong - see the message above. Nothing was saved.
)

if exist "%PATHFILE%" (
  set /p "OUTFILE="<"%PATHFILE%"
  if exist "!OUTFILE!" (
    echo.
    echo   Opening the folder with the file selected...
    explorer /select,"!OUTFILE!"
  )
  del "%PATHFILE%" >nul 2>&1
)
del "%TMPPS%" >nul 2>&1

echo.
pause
exit /b %RC%
"""


def main() -> int:
    engine = ENGINE.read_text(encoding="utf-8")
    try:
        engine.encode("ascii")
    except UnicodeEncodeError as exc:
        print(f"ERROR: the engine must be pure ASCII to embed safely: {exc}", file=sys.stderr)
        return 1

    header_lines = HEADER.splitlines()
    # Select-Object -Skip N drops the first N lines; the engine starts right after
    # the header, so N is exactly the header's line count.
    header = "\n".join(header_lines).replace("__PYLINE__", str(len(header_lines)))

    OUT.write_text(header + "\n" + engine, encoding="utf-8", newline="\r\n")
    print(f"Built {OUT}")
    print(f"  header lines : {len(header_lines)}")
    print(f"  engine lines : {len(engine.splitlines())}")
    print(f"  size         : {OUT.stat().st_size:,} bytes")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
