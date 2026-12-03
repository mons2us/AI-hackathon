@echo off
rem FormProof live demo (same screen as final demo video v35): pre-check, then open http://localhost:8765/?ui=pro^&video
rem First time only: run app\setup.bat. Shorter animation: start_demo.bat --open "?ui=pro&video&optscale=0.6"
chcp 65001 >nul
cd /d "%~dp0.."
set PYTHONUTF8=1
set "PYEXE=python"
if exist ".venv\Scripts\python.exe" set "PYEXE=.venv\Scripts\python.exe"
"%PYEXE%" app\demo_check.py
if errorlevel 1 (
  echo.
  echo [CHECK FAILED] Fix the items above and run again. Press any key to start anyway.
  pause
)
"%PYEXE%" app\server.py --no-fill --open "?ui=pro&video" %*
pause
