@echo off
rem FormProof live demo, shared on the company network: other PCs open http://<this PC IP>:8765/?ui=pro^&video (browser only, no install)
rem Same as start_demo.bat (pre-check, video / live demo tabs) + LAN access. First time only: run app\setup.bat.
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
rem Windows firewall: allow inbound TCP 8765 (works only when run as administrator; otherwise Windows asks once - choose Allow)
netsh advfirewall firewall show rule name="FormProof 8765" >nul 2>&1 || netsh advfirewall firewall add rule name="FormProof 8765" dir=in action=allow protocol=TCP localport=8765 >nul 2>&1
"%PYEXE%" app\server.py --share --no-fill --open "?ui=pro&video" %*
pause
