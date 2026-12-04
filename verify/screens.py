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


# ------------------------------------------------------------------ blog-writer-2: 설정 화면(네이버 연결)
PORT2 = 5072
PNG1 = bytes.fromhex("89504e470d0a1a0a0000000d4948445200000001000000010806000000"
                     "1f15c4890000000d49444154789c6360f8cfc0f01f0005000201a5d1b4e30000000049454e44ae426082")


def serve_settings():
    """설정 화면을 가짜 상태로 띄운다. /__verify/<상태>로 진행 중·완료·실패(옛 쿠키) 상태를 바꾼다(검증용 주소, 제품 코드 아님)."""
    from verify.v16_check import box
    with box() as sb:
        app, m = sb.m.app.app, sb.m.app
        ok_items = [{"label": l, "key": k, "ok": True} for k, l in sb.m.publisher.CHECKS]
        states = {
            "idle": dict(naver_busy=False, naver_msg="", naver_result=None),
            "busy": dict(naver_busy=True, naver_msg="열린 크롬 창에서 네이버에 로그인해 주세요 ('로그인 상태 유지' 체크 권장). 최대 5분 기다립니다.", naver_result=None),
            "done": dict(naver_busy=False, naver_msg="점검 완료", naver_result={"login": True, "editor": True, "items": ok_items, "url": "", "error": ""}),
            "stale": dict(naver_busy=False, naver_msg="점검 완료", naver_result={"login": True, "editor": False, "items": [], "url": "",
                          "error": "네이버 로그인이 필요합니다. [⚙ 설정] → [네이버 로그인]으로 다시 로그인해 주세요."}),
        }

        # 재검증(1205): 완료·실패 상태는 손으로 만들지 않고 가짜 크롬으로 제품의 실제 흐름(/naver/test)을 돌려 만든다
        real = {"done": dict(), "stale": dict(cookie=True, session=False), "noeditor": dict(editor_ok=False)}

        def set_state(name):
            if name in real:
                for k, v in {**dict(cookie=True, session=True, editor_ok=True), **real[name]}.items():
                    setattr(sb.ch, k, v)
                sb.client.post("/naver/test")
                sb.wait()
                shot = sb.data / "naver_check.png"
                if shot.exists():  # 가짜 크롬 캡처는 그림이 아니어서 1점짜리 그림으로 바꿔 둔다
                    shot.write_bytes(PNG1)
                return "ok"
            m.state.update(states[name])
            (sb.data / "naver_check.png").unlink(missing_ok=True)
            return "ok"
        app.add_url_rule("/__verify/<name>", "verify_state", set_state)
        app.config["TESTING"] = False
        print(f"설정 화면: http://127.0.0.1:{PORT2}/settings  (끄려면 Ctrl+C)", flush=True)
        app.run(host="127.0.0.1", port=PORT2, debug=False, use_reloader=False)


def capture_settings():
    import json
    import urllib.request
    from playwright.sync_api import sync_playwright
    OUT.mkdir(parents=True, exist_ok=True)
    base = f"http://127.0.0.1:{PORT2}"
    over = {}
    with sync_playwright() as p:
        br = p.chromium.launch()
        for width, tag in ((1280, "PC"), (375, "휴대폰")):
            pg = br.new_page(viewport={"width": width, "height": 900})
            for name in ("busy", "done", "stale", "noeditor"):
                urllib.request.urlopen(f"{base}/__verify/{name}").read()
                pg.goto(f"{base}/settings?v={name}{width}#naver")
                pg.wait_for_timeout(300)
                over[f"{name}_{tag}"] = pg.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                pg.locator("#naver").screenshot(path=str(OUT / f"B2_설정_네이버_{name}_{tag}.png"))
            pg.close()
        br.close()
    urllib.request.urlopen(f"{base}/__verify/idle").read()
    print("가로 넘침(px, 0이면 정상):", json.dumps(over, ensure_ascii=False))


if __name__ == "__main__":
    {"serve": serve, "capture": capture, "serve_settings": serve_settings,
     "capture_settings": capture_settings}[sys.argv[1] if len(sys.argv) > 1 else "serve"]()
