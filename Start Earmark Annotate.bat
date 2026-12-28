@echo off
title Earmark Annotate
set "APM_DATA=%~dp0.home"
if exist "%~dp0tools\home.txt" set /p APM_DATA=<"%~dp0tools\home.txt"
set "APM_DATA=%APM_DATA:/=\%"
set "PYTHONDONTWRITEBYTECODE=1"
if not exist "%APM_DATA%\venv\Scripts\python.exe" (
  echo Python was not found in %APM_DATA%\venv. The file docs\DEVELOP.md shows how to set it up.
  pause
  exit /b 1
)
cd /d "%~dp0server"
"%APM_DATA%\venv\Scripts\python.exe" -m apm --open
if errorlevel 1 pause
