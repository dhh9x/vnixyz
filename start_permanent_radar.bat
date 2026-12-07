@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ======================================================================
echo   VN100 Bottom ^& Uptrend Radar - Khoi dong URL Co Dinh (Permanent)
echo ======================================================================
echo.
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" vn100_tool.py serve --permanent
) else (
    python vn100_tool.py serve --permanent
)
if errorlevel 1 (
    echo.
    echo [LOI] Khong khoi dong duoc server. Hay kiem tra Python va file .env.
)
pause
