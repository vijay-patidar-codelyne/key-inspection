@echo off
cd /d "%~dp0"
where tesseract >nul 2>&1
if errorlevel 1 (
 echo Install Tesseract and add its installation folder to PATH first.
 pause
 exit /b 1
)
if not exist .venv\Scripts\python.exe py -3 -m venv .venv
if errorlevel 1 exit /b 1
.venv\Scripts\python.exe -m pip install -r requirements.txt
if errorlevel 1 exit /b 1
echo Open http://localhost:8000
 echo First-run credentials: data\initial_credentials.txt
.venv\Scripts\python.exe -m uvicorn app:app --host 0.0.0.0 --port 8000
