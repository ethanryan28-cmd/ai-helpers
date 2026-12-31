@echo off
rem Double-click to start the command center on this PC.
rem Phone/iPad: install Tailscale on PC + phone, then run:  start-hub.cmd tailscale
cd /d "%~dp0"
set HOST=127.0.0.1
if /I "%1"=="tailscale" (
  for /f "usebackq delims=" %%i in (`tailscale ip -4 2^>nul`) do set HOST=%%i
)
echo.
echo  Command center: http://%HOST%:8787   (token is in hub\.token)
echo  Keep this window open. Ctrl+C to stop.
echo.
python hub\server.py --host %HOST% --port 8787
pause
