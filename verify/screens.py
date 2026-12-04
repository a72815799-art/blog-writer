"""점검표 화면 캡처용: 가짜 부품(가짜 Claude·가짜 네이버·임시 claude-settings)으로 대시보드를 띄운다.

돌리는 법(verify 작업트리 맨 위에서):
    C:\\projects\\blog-writer\\venv\\Scripts\\python.exe verify\\screens.py serve      # http://127.0.0.1:5071
    C:\\projects\\blog-writer\\venv\\Scripts\\python.exe verify\\screens.py capture    # 위가 켜진 상태에서 PC·휴대폰 폭 캡처
캡처: docs/verify/캡처/*.png — 모두 지어낸 자료, 키·로그인·개인정보 없음.
진짜 Claude API·네이버·원격 push는 부르지 않는다(sandbox의 가짜·덫 그대로).
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

PORT = 5071
OUT = ROOT / "docs" / "verify" / "캡처"


def serve():
    from verify import fakes
    from verify.sandbox import Sandbox
    with Sandbox() as sb:
        # 1) 긴 글·표·링크·이모지 초안 + 총괄 승인 파일 있음(승인하면 가짜 네이버 임시저장)
        a = sb.make_draft("종이배-접기")
        sb.approval("종이배-접기")
        # 2) [직접 경험 추가] 남은 초안(승인 막힘)
        sb.claude.article = fakes.make_article(placeholder=True, title="종이학 접기 | 가상 안내 🕊")
        b = sb.make_draft("종이학-접기")
        # 3) 승인 파일 없는 초안
        sb.claude.article = fakes.make_article(title="딱지 접기 | 가상 안내")
        c = sb.make_draft("딱지-접기")
        print("글:", a and a["id"], b and b["id"], c and c["id"])
        print(f"대시보드: http://127.0.0.1:{PORT}  (끄려면 Ctrl+C)")
        sb.m.app.app.config["TESTING"] = False
        sb.m.app.app.run(host="127.0.0.1", port=PORT, debug=False, use_reloader=False)


def capture():
    import json
    import urllib.request
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    base = f"http://127.0.0.1:{PORT}"
    html = urllib.request.urlopen(base + "/").read().decode("utf-8")
    import re
    ids = list(dict.fromkeys(re.findall(r'href="/post/([0-9a-f]{6,})"', html)))
    shots = {"S0_목록": "/"}
    for i, pid in enumerate(ids, 1):
        shots[f"S9_글화면_{i}"] = f"/post/{pid}"
    with sync_playwright() as p:
        br = p.chromium.launch()
        for width, tag in ((1280, "PC"), (375, "휴대폰")):
            pg = br.new_page(viewport={"width": width, "height": 900})
            for name, path in shots.items():
                pg.goto(base + path)
                pg.screenshot(path=str(OUT / f"{name}_{tag}.png"), full_page=False)
            pg.close()
        br.close()
    print(json.dumps(sorted(x.name for x in OUT.glob("*.png")), ensure_ascii=False))


if __name__ == "__main__":
    {"serve": serve, "capture": capture}[sys.argv[1] if len(sys.argv) > 1 else "serve"]()
