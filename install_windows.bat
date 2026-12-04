@echo off
chcp 65001 >nul
cd /d %~dp0
echo ============================================
echo   블로그 오토파일럿 설치
echo ============================================

rem ---- 1) 설치된 Python 찾기 (PATH 미등록이어도 찾음) ----
set "PY="
py -3 --version >nul 2>&1 && set "PY=py -3"
if not defined PY python --version >nul 2>&1 && set "PY=python"
if not defined PY call :findpy

rem ---- 2) 없으면 자동 설치 ----
if not defined PY (
  echo [0/4] Python이 없어서 자동으로 설치합니다... ^(2~5분^)
  winget install -e --id Python.Python.3.12 --scope user --silent --accept-package-agreements --accept-source-agreements
  call :findpy
)
if not defined PY (
  echo.
  echo [오류] Python 자동 설치에 실패했습니다. 직접 설치해 주세요:
  echo   1^) https://www.python.org/downloads/ 에서 "Download Python" 클릭
  echo   2^) 설치 첫 화면 아래 "Add python.exe to PATH" 체크 후 "Install Now"
  echo   3^) 설치가 끝나면 이 파일^(install_windows.bat^)을 다시 실행
  start "" https://www.python.org/downloads/
  pause
  exit /b
)
echo Python 확인: %PY%

echo [1/4] 프로그램 설치 중... (3~5분, 창을 닫지 마세요)
if not exist venv %PY% -m venv venv
venv\Scripts\python -m pip install -q --upgrade pip
venv\Scripts\pip install -q -r requirements.txt
if errorlevel 1 (
  echo [오류] 프로그램 설치 실패. 인터넷 연결을 확인하고 다시 실행하세요.
  pause
  exit /b
)
echo [2/4] 자동 발행용 크롬 설치 중...
venv\Scripts\python -m playwright install chromium
echo [3/4] 바탕화면 아이콘 만드는 중...
venv\Scripts\python make_shortcut.py
echo [4/4] 설치 완료! 프로그램을 시작합니다...
if not exist .env copy .env.example .env >nul
echo.
echo 잠시 후 열리는 화면에 API 키를 붙여넣으세요.
call start_windows.bat
exit /b

:findpy
for %%v in (313 312 311 310) do (
  if not defined PY if exist "%LOCALAPPDATA%\Programs\Python\Python%%v\python.exe" set "PY="%LOCALAPPDATA%\Programs\Python\Python%%v\python.exe""
  if not defined PY if exist "%ProgramFiles%\Python%%v\python.exe" set "PY="%ProgramFiles%\Python%%v\python.exe""
)
exit /b
