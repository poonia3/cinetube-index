@echo off
setlocal EnableExtensions

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"
set "VENV_DIR=%SCRIPT_DIR%\.venv"
set "VENV_SCRIPTS=%VENV_DIR%\Scripts"
set "PATH=%VENV_SCRIPTS%;%PATH%"

set "OPEN_BROWSER=1"
if /I "%~1"=="--no-open" set "OPEN_BROWSER=0"
if /I "%~1"=="--help" goto :help
if /I "%~1"=="-h" goto :help

pushd "%SCRIPT_DIR%"

REM 1. Find Python 3.11+
set "PY_CMD="
where python >nul 2>&1 && set "PY_CMD=python"
if not defined PY_CMD (
  where py >nul 2>&1 && set "PY_CMD=py -3"
)
if not defined PY_CMD (
  echo Error: Python 3.11+ was not found on PATH. Install it from https://www.python.org/downloads/
  popd
  exit /b 1
)

REM 2. Bootstrap Python virtual environment if missing
if not exist "%VENV_SCRIPTS%\uvicorn.exe" (
  echo Setting up Python virtual environment in .venv...
  %PY_CMD% -m venv "%VENV_DIR%" || (popd & exit /b 1)
  "%VENV_SCRIPTS%\python.exe" -m pip install --upgrade pip || (popd & exit /b 1)
  "%VENV_SCRIPTS%\pip.exe" install -e "%SCRIPT_DIR%" || (popd & exit /b 1)
)

REM 3. Ensure Node.js and npm exist (install locally via nodeenv if missing)
where node >nul 2>&1
if errorlevel 1 (
  echo Node.js not found on PATH; provisioning local Node.js LTS inside .venv via nodeenv...
  "%VENV_SCRIPTS%\pip.exe" install nodeenv || (popd & exit /b 1)
  "%VENV_SCRIPTS%\nodeenv.exe" -p --node=lts || (popd & exit /b 1)
)

REM 4. Install frontend dependencies if missing
if not exist "%SCRIPT_DIR%\frontend\node_modules" (
  echo Installing frontend dependencies...
  pushd "%SCRIPT_DIR%\frontend"
  call npm install || (popd & popd & exit /b 1)
  popd
)

REM 5. Copy .env.example -> .env on first run
if not exist "%SCRIPT_DIR%\.env" (
  if exist "%SCRIPT_DIR%\.env.example" (
    echo Creating .env from .env.example...
    copy /Y "%SCRIPT_DIR%\.env.example" "%SCRIPT_DIR%\.env" >nul
  )
)

REM 6. Seed demo database if no database exists yet
if not exist "%SCRIPT_DIR%\data\youtube_movies.db" (
  echo Database not found; seeding demo catalog...
  "%VENV_SCRIPTS%\python.exe" -m backend.cli seed-demo || (popd & exit /b 1)
)

echo Starting FastAPI backend on http://127.0.0.1:8000 ...
start "CineTube Backend (8000)" /D "%SCRIPT_DIR%" cmd /k ""%VENV_SCRIPTS%\uvicorn.exe" backend.main:app --host 127.0.0.1 --port 8000"

echo Starting Vite frontend on http://127.0.0.1:5173 ...
start "CineTube Frontend (5173)" /D "%SCRIPT_DIR%\frontend" cmd /k "set PATH=%VENV_SCRIPTS%;%PATH% && node node_modules\vite\bin\vite.js --host 127.0.0.1 --port 5173"

echo Waiting for servers to start...
timeout /t 4 /nobreak >nul

echo.
echo CineTube Index is running!
echo   GUI: http://127.0.0.1:5173
echo   API: http://127.0.0.1:8000/docs
echo   Close the "CineTube Backend" and "CineTube Frontend" windows to stop the servers.
echo.

if "%OPEN_BROWSER%"=="1" (
  start "" "http://127.0.0.1:5173"
)

popd
exit /b 0

:help
echo Usage: start.bat [--no-open]
echo   Bootstraps dependencies on first run, starts FastAPI (:8000) and Vite (:5173), and opens the GUI.
exit /b 0
