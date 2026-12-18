@echo off
title JobPilot
cd /d "%~dp0"
echo.
echo   ===============================
echo     JobPilot - starting up...
echo   ===============================
echo.

where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 (
  echo   Python 3.11 or newer is not installed.
  echo   1. Go to https://www.python.org/downloads/ and install Python 3.12 or newer.
  echo   2. IMPORTANT: tick "Add python.exe to PATH" on the first installer screen.
  echo   3. Then double-click this file again.
  start https://www.python.org/downloads/
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo   First-time setup: this takes 2-5 minutes, only once.
  %PY% -m venv .venv || (echo Could not create the virtual environment. & pause & exit /b 1)
)
rem Reinstall packages when an update changed requirements.txt
if exist ".venv\.installed" fc /b requirements.txt ".venv\.installed" >nul 2>nul || del ".venv\.installed" >nul 2>nul
if not exist ".venv\.installed" (
  ".venv\Scripts\python.exe" -m pip install --upgrade pip -q
  ".venv\Scripts\python.exe" -m pip install -r requirements.txt -q || (echo Install failed - check your internet connection. & pause & exit /b 1)
  ".venv\Scripts\python.exe" -m playwright install chromium || (echo Browser download failed - check your internet connection. & pause & exit /b 1)
  copy /y requirements.txt ".venv\.installed" >nul
)

rem ---------------- Free local AI (Ollama): install once, then make sure it is running ----------------
set "OLLAMA_DIR=%LOCALAPPDATA%\Programs\Ollama"
where ollama >nul 2>nul && goto ollama_installed
if exist "%OLLAMA_DIR%\ollama.exe" goto ollama_installed
echo   Installing free local AI (Ollama) - one time, about 1-2 minutes...
where winget >nul 2>nul && winget install --id Ollama.Ollama -e --silent --accept-package-agreements --accept-source-agreements >nul 2>nul
if exist "%OLLAMA_DIR%\ollama.exe" goto ollama_installed
echo   Downloading the Ollama installer from ollama.com...
powershell -NoProfile -ExecutionPolicy Bypass -Command "Invoke-WebRequest -UseBasicParsing 'https://ollama.com/download/OllamaSetup.exe' -OutFile \"$env:TEMP\OllamaSetup.exe\""
if exist "%TEMP%\OllamaSetup.exe" "%TEMP%\OllamaSetup.exe" /VERYSILENT /NORESTART /SUPPRESSMSGBOXES
if exist "%OLLAMA_DIR%\ollama.exe" goto ollama_installed
echo   Could not install Ollama automatically. JobPilot still works with built-in rules;
echo   you can install it later from https://ollama.com/download
goto start_app

:ollama_installed
set "PATH=%PATH%;%OLLAMA_DIR%"
powershell -NoProfile -Command "try { Invoke-WebRequest -UseBasicParsing http://127.0.0.1:11434/api/version -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"
if errorlevel 1 (
  if exist "%OLLAMA_DIR%\ollama app.exe" (start "" "%OLLAMA_DIR%\ollama app.exe") else (start "Ollama" /min ollama serve)
)
echo   Free local AI is installed. On first run JobPilot downloads the AI model in the background (a few GB).

:start_app
".venv\Scripts\python.exe" -m app.main
pause
