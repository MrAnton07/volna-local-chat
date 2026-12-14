@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "VENV=.venv"
if exist "..\..\work\.volna" (
  set "VOLNA_HOME=%~dp0..\..\work"
  set "VENV=..\..\work\venv"
)
if not exist "%VENV%\Scripts\python.exe" (
  python -m venv "%VENV%" || goto failed
)
"%VENV%\Scripts\python.exe" -c "import fastapi, streamlit, httpx, uvicorn, sqlalchemy, tokenizers" >nul 2>nul
if errorlevel 1 (
  "%VENV%\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
)
"%VENV%\Scripts\python.exe" run.py %*
if errorlevel 1 goto failed
exit /b 0
:failed
echo Please check the error above and README.md.
pause
exit /b 1


