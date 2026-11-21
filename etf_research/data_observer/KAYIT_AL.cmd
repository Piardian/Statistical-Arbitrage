@echo off
setlocal
"%~dp0..\..\..\work\.venv\Scripts\python.exe" -B "%~dp0observe.py"
if errorlevel 1 (
  echo Veri gozlemi tamamlanamadi. Yukaridaki hatayi kontrol edin.
  pause
  exit /b 1
)
start "" "%~dp0RAPOR.html"
