@echo off
REM Double-click to start the padel app on Windows.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
start "" http://localhost:8081
python -m padel.main
pause
