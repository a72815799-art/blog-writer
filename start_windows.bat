@echo off
chcp 65001 >nul
cd /d %~dp0
if not exist venv (
  call install_windows.bat
  exit /b
)
rem 이미 켜져 있는 이전 버전 프로그램 종료 (언어 설정과 무관한 방식)
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 5000,5050 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }" >nul 2>&1
echo 블로그 오토파일럿 실행 중입니다. 이 창을 닫으면 프로그램이 종료됩니다.
venv\Scripts\python app.py
pause
