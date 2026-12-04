#!/bin/bash
cd "$(dirname "$0")"
if [ ! -d venv ]; then
  echo "블로그 오토파일럿 설치 중... (3~5분)"
  python3 -m venv venv && venv/bin/pip install -q -r requirements.txt && venv/bin/python -m playwright install chromium
  venv/bin/python make_shortcut.py
fi
[ -f .env ] || { cp .env.example .env; echo ".env 파일에 API 키를 넣고 다시 실행하세요"; open -e .env; exit; }
[ "$1" = "login" ] && { venv/bin/python publisher.py login; exit; }
venv/bin/python app.py
