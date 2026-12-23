@echo off
title SAMADHANX Setup
echo ===================================================
echo   SAMADHANX - Local Windows Setup Script
echo ===================================================
echo.

where python >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python 3.10 or 3.11+ from https://www.python.org/downloads/
    echo Make sure to check "Add Python to PATH" during installation.
    pause
    exit /b 1
)

echo [1/5] Creating virtual environment (.venv)...
if not exist ".venv" (
    python -m venv .venv
)
call .venv\Scripts\activate.bat

echo [2/5] Upgrading pip...
python -m pip install --upgrade pip

echo [3/5] Installing dependencies from requirements.txt...
pip install -r requirements.txt

echo [4/5] Copying .env.example to .env if missing...
if not exist ".env" (
    copy .env.example .env >nul
)

echo [5/5] Initializing database and seeding demo data...
python scripts\init_db.py
python scripts\seed_db.py

echo.
echo ===================================================
echo   Setup Complete! Run "run.bat" to start SAMADHANX.
echo ===================================================
pause
