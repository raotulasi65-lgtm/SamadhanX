@echo off
title SAMADHANX Portal Server
echo ===================================================
echo   Starting SAMADHANX Grievance Redressal Platform
echo   Portal URL: http://127.0.0.1:8000
echo   API Docs  : http://127.0.0.1:8000/docs
echo ===================================================
echo.

if exist ".venv\Scripts\activate.bat" (
    call .venv\Scripts\activate.bat
) else (
    echo [WARN] .venv not found. Using system Python. Run setup.bat first if needed.
)

if not exist "samadhanx.db" (
    echo Initializing database and seeding fictional demo data...
    python scripts\init_db.py
    python scripts\seed_db.py
)

echo Opening browser shortly...
start "" "http://127.0.0.1:8000"
uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
pause
