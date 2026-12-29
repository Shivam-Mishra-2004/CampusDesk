@echo off
setlocal
cd /d "%~dp0"
echo Starting CampusDesk...
python -m pip install -r requirements.txt
if errorlevel 1 (
  echo.
  echo Could not install requirements. Make sure Python and pip are installed.
  pause
  exit /b 1
)
echo.
echo CampusDesk is starting. Keep this window open while using the site.
echo Open http://localhost:8000 in your browser.
echo Close this window to stop the server.
echo.
set PORT=8000
start "" /min cmd /c "timeout /t 4 /nobreak >nul & start http://localhost:8000"
python app.py
pause
