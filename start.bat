@echo off
echo AI Status Light - Starting...
echo.

:: Run from the desktop/ folder so "server:app" resolves
cd /d "%~dp0desktop"

:: Stop any server already on port 8000 (avoids "port in use" + a stale BLE link
:: that would keep the light from being discoverable by the new server)
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":8000" ^| findstr LISTENING') do taskkill /F /PID %%a >nul 2>&1

:: Start desktop server (forwards status over WiFi + BLE)
start "AI Status Light" /B python -m uvicorn server:app --host 0.0.0.0 --port 8000 --log-level warning

:: Wait for server to come up + BLE to connect
timeout /t 5 /nobreak >nul

:: Open dashboard
start http://localhost:8000/

echo Dashboard opened at http://localhost:8000/
echo Server is forwarding to the light at 10.10.165.149
echo (override with:  set AI_LED_ESP32_IP=^<ip^>  before launching)
echo.
echo Manual control:
echo   curl -X POST http://localhost:8000/api/set/working
echo   curl -X POST http://localhost:8000/api/set/done
echo   curl -X POST http://localhost:8000/api/set/idle
echo   curl -X POST http://localhost:8000/api/set/error
echo   curl -X POST http://localhost:8000/api/set/permission
echo   curl -X POST http://localhost:8000/api/set/thinking
