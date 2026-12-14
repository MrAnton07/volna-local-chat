@echo off
setlocal
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHON=%~dp0.venv\Scripts\python.exe"
if exist "%~dp0..\..\work\.volna" set "PYTHON=%~dp0..\..\work\venv\Scripts\python.exe"
if not exist "%PYTHON%" set "PYTHON=python"
if not defined DB_PATH set "DB_PATH=%~dp0data\chat.db"
"%PYTHON%" "%~dp0chat.py" %*
