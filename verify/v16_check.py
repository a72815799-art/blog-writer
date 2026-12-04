"""blog-writer-2(v1.6 합치기) 검증: 네이버 연결 테스트·로그인 대기·버전 표시·업데이터 빠짐·승인 우회 0.

돌리는 법(verify 작업트리 맨 위 폴더에서):
    C:\\projects\\blog-writer\\venv\\Scripts\\python.exe verify\\v16_check.py
결과: 화면 표(V3~V11) + docs/verify/결과_v16_<날짜>.md

진짜 네이버·크롬·Claude API는 부르지 않는다. 임시 폴더(sandbox) + 가짜 크롬(FakeChrome) + 덫.
가짜 크롬은 로그인 쿠키, '쿠키는 있는데 네이버가 로그인 화면으로 보냄', 로그인 대기 중 사용자가 로그인함,
창 닫힘, 에디터 없음, 점검 중 로그인 화면으로 바뀜을 흉내 내고, 같은 순간 열린 크롬 수와 글 쓰기 동작을 센다.
"""
import contextlib
import datetime
import re
import sys
import threading
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from verify import fakes  # noqa: E402
from verify.sandbox import Sandbox  # noqa: E402

REAL_SLEEP = fakes.REAL_SLEEP
LOGIN_URL = "nidlogin"


# ------------------------------------------------------------------ 가짜 크롬
class FakeChrome:
    """publisher.sync_playwright 자리. 크롬(같은 로그인 폴더)을 몇 개 동시에 열었는지, 글을 썼는지 센다."""

    def __init__(self, publisher, cookie=True, session=True, login_after=None, editor_ok=True,
                 close_on_editor=False, redirect_mid=False, hold=0.0, write_url=None):
        self.publisher, self.SEL = publisher, publisher.SEL
        self.cookie, self.session = cookie, session          # 쿠키가 있나 / 네이버가 실제로 로그인으로 보나
        self.login_after = login_after                      # 로그인 화면이 열린 뒤 쿠키 확인 n번째에 사용자가 로그인
        self.editor_ok, self.close_on_editor, self.redirect_mid, self.hold = editor_ok, close_on_editor, redirect_mid, hold
        self.write_url = write_url                          # 글쓰기 주소가 다른 모양으로 바뀌어 열릴 때(예: PostWriteForm.naver)
        self.lock = threading.Lock()
        self.opened = self.cur = self.max_cur = self.login_pages = self.polls_after_login_page = 0
        self.w = {"제목입력": 0, "본문붙여넣기": 0, "사진": 0, "임시저장": 0, "발행": 0, "발행확인": 0}
        self.shots, self.urls = [], []

    def reset_counts(self):
        self.opened = self.max_cur = self.login_pages = 0
        self.w = {k: 0 for k in self.w}
        self.shots, self.urls = [], []

    def writes(self):
        return sum(self.w.values())

    # sync_playwright() → with → p.chromium.launch_persistent_context
    @contextlib.contextmanager
    def __call__(self):
        opened = []
        self._opened_here = opened
        try:
            yield _P(self, opened)
        finally:
            for c in opened:  # 진짜 playwright도 with 문을 나가면 브라우저를 닫는다
                c.close()


class _P:
    def __init__(self, ch, opened):
        self.ch, self.opened = ch, opened
        self.chromium = self

    def launch_persistent_context(self, *a, **kw):
        ch = self.ch
        with ch.lock:
            ch.opened += 1
            ch.cur += 1
            ch.max_cur = max(ch.max_cur, ch.cur)
        c = _Ctx(ch)
        self.opened.append(c)
        if ch.hold:
            REAL_SLEEP(ch.hold)
        return c


class _Ctx:
    def __init__(self, ch):
        self.ch, self.closed = ch, False
        self.pages = [_Page(ch)]

    def grant_permissions(self, *a, **kw):
        pass

    def new_page(self):
        return self.pages[0]

    def cookies(self):
        ch = self.ch
        if ch.login_pages and ch.login_after is not None:
            ch.polls_after_login_page += 1
            if ch.polls_after_login_page >= ch.login_after:
                ch.cookie = ch.session = True
        return [{"name": "NID_AUT", "value": "fake-cookie"}] if ch.cookie else []

    def clear_cookies(self):
        self.ch.cookie = False

    def close(self):
        if not self.closed:
            self.closed = True
            with self.ch.lock:
                self.ch.cur -= 1


class _El:
    def __init__(self, page, sel):
        self.page, self.sel = page, sel

    def click(self):
        self.page.click(self.sel)


class _KB:
    def __init__(self, page):
        self.page = page

    def type(self, text, delay=0):
        if self.page.last == self.page.ch.SEL["title"]:
            self.page.ch.w["제목입력"] += 1

    def press(self, key):
        if key.endswith("+V"):
            self.page.ch.w["본문붙여넣기"] += 1


class _Page:
    def __init__(self, ch):
        self.ch, self.url, self.frames, self.last = ch, "about:blank", [], None
        self.keyboard = _KB(self)
        self.checks = 0

    def goto(self, url, **kw):
        ch = self.ch
        ch.urls.append(url)
        if LOGIN_URL in url:
            ch.login_pages += 1
            ch.polls_after_login_page = 0
        if "postwrite" in url:
            if ch.close_on_editor:
                raise RuntimeError("Target page, context or browser has been closed")
            if not ch.session:
                url = "https://nid.naver.com/nidlogin.login?url=postwrite"
                ch.login_pages += 1
            elif ch.write_url:
                url = ch.write_url
        self.url = url

    def query_selector(self, sel):
        if sel == self.ch.SEL["content_root"] and self.ch.editor_ok and "postwrite" in self.url.lower():
            return object()
        return None

    def query_selector_all(self, sel):
        return []

    def wait_for_selector(self, sel, timeout=0, state=None):
        ch = self.ch
        if ch.redirect_mid and sel in (ch.SEL["title"], ch.SEL["body"]):
            self.checks += 1
            if self.checks >= 2:  # 점검 도중 네이버가 로그인 화면으로 보냄
                self.url = "https://nid.naver.com/nidlogin.login"
        if sel in (ch.SEL["popup_cancel"], ch.SEL["help_close"], ch.SEL["tag_input"]):
            raise ch.publisher.PWTimeout("가짜: 팝업 없음")
        return _El(self, sel)

    def click(self, sel):
        ch, S = self.ch, self.ch.SEL
        self.last = sel
        if sel == S["save_btn"]:
            ch.w["임시저장"] += 1
        elif sel == S["publish_btn"]:
            ch.w["발행"] += 1
        elif sel == S["confirm_btn"]:
            ch.w["발행확인"] += 1
        elif sel == S["image_btn"]:
            ch.w["사진"] += 1

    def evaluate(self, js, args=None):
        pass

    def expect_file_chooser(self, timeout=0):
        self.ch.w["사진"] += 1
        raise RuntimeError("가짜: 사진 올리기 없음")

    def screenshot(self, path=None, **kw):
        self.ch.shots.append((self.url, path))
        Path(path).write_bytes(b"\x89PNG fake")


# ------------------------------------------------------------------ 상자(sandbox + 가짜 크롬)
@contextlib.contextmanager
def box(**chrome):
    with Sandbox() as sb:
        m = sb.m
        ch = FakeChrome(m.publisher, **chrome)
        P = lambda o, n, v: sb.stack.enter_context(mock.patch.object(o, n, v))
        P(m.publisher, "sync_playwright", ch)
        P(m.app, "DATA", sb.data)
        P(m.app, "DIAG_SHOT", sb.data / "naver_check.png")
        P(m.app, "state", {"topics_busy": False, "naver_busy": False, "naver_msg": "", "naver_result": None})
        P(m.app, "publish_lock", threading.Lock())
        errs = []
        old_hook = threading.excepthook
        threading.excepthook = lambda a: errs.append(repr(a.exc_value))
        sb.ch, sb.thread_errs = ch, errs
        try:
            yield sb
        finally:
            sb.wait()
            threading.excepthook = old_hook


def settings_html(sb):
    r = sb.client.get("/settings")
    return r.status_code, r.get_data(as_text=True)


def naver_card(html):
    i = html.find('id="naver"')
    return html[i:html.find("</div>\n\n<div", i)] if i >= 0 else ""


def row(html, label):
    m = re.search(re.escape(label) + r"</td><td>([^<]*)</td>", html)
    return m.group(1).strip() if m else None


def lock_free(sb):
    ok = sb.m.app.publish_lock.acquire(blocking=False)
    if ok:
        sb.m.app.publish_lock.release()
    return ok


def ready_post(sb, name="종이배-접기"):
    p = sb.make_draft(name)
    sb.approval(name)
    return p


R = []


def rec(id_, ok, detail):
    R.append((id_, ok, detail))
    print(f"[{id_}] {'✅' if ok else '❌'} {detail}", flush=True)


# ------------------------------------------------------------------ V3 승인 우회 0
def V3():
    m_rows, ok = [], True
    # (가) 승인 파일 없음 → 대시보드 [승인] (로그인 풀림)
    with box(cookie=False, session=False) as sb:
        p = sb.make_draft("종이배-접기")
        sb.approve(p["id"])
        st = sb.post(p["id"])["status"]
        log = sb.log_text(p["id"])
        a = (sb.ch.opened, sb.ch.login_pages, "승인 거부" in log, st)
        m_rows.append(f"승인 파일 없음: 크롬 {a[0]}·로그인 화면 {a[1]}·거부 문구 {a[2]}·상태 {a[3]}")
        ok &= a[0] == 0 and a[1] == 0 and a[2]
    # (나) 승인 파일만, 대시보드 승인 없음 → publish 직접(mode draft·publish 둘 다)
    for mode in ("draft", "publish"):
        with box(cookie=False, session=False) as sb:
            p = ready_post(sb)
            post = sb.post(p["id"])
            try:
                sb.m.publisher.publish(post, mode, log=lambda s: None)
                err = ""
            except Exception as e:
                err = str(e)
            a = (sb.ch.opened, sb.ch.login_pages, "승인 거부" in err)
            m_rows.append(f"대시보드 승인 없음({mode}): 크롬 {a[0]}·로그인 화면 {a[1]}·거부 {a[2]}")
            ok &= a == (0, 0, True)
    # (다) 둘 다 승인 뒤 본문 바뀜
    with box(cookie=False, session=False) as sb:
        p = ready_post(sb)
        post = sb.post(p["id"])
        post["dashboard_approved"] = sb.m.store.now()
        post["dashboard_approved_hash"] = sb.m.bridge.content_hash(post)
        post["body"] += "\n\n승인 뒤 몰래 덧붙인 문장(지어낸 것)."
        try:
            sb.m.publisher.publish(post, "draft", log=lambda s: None)
            err = ""
        except Exception as e:
            err = str(e)
        a = (sb.ch.opened, sb.ch.login_pages, "승인 거부" in err)
        m_rows.append(f"승인 뒤 본문 바뀜: 크롬 {a[0]}·로그인 화면 {a[1]}·거부 {a[2]}")
        ok &= a == (0, 0, True)
    # 코드 읽기: publish의 첫 실행문이 guard
    import ast
    src = (ROOT / "publisher.py").read_text("utf-8")
    fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "publish")
    body = [s for s in fn.body if not (isinstance(s, ast.Expr) and isinstance(getattr(s, "value", None), ast.Constant))]
    first = ast.unparse(body[1]) if len(body) > 1 else ""   # body[0] = 'import ieum_bridge'
    guard_first = isinstance(body[0], ast.Import) and "ieum_bridge.guard(" in first
    m_rows.append(f"publish 첫 실행문 guard: {guard_first} ({first[:50]})")
    ok &= guard_first
    rec("V3", ok, " / ".join(m_rows))


# ------------------------------------------------------------------ V4 연결 테스트·로그인은 글을 안 씀
def V4():
    rows, ok = [], True
    for label, kw, kind in (("로그인됨+연결 테스트", {}, "test"),
                            ("로그인 대기 중 로그인+연결 테스트", dict(cookie=False, session=False, login_after=3), "test"),
                            ("로그인됨+[네이버 로그인]", {}, "login"),
                            ("로그인 풀림+[네이버 로그인]→로그인함", dict(cookie=False, session=False, login_after=3), "login")):
        with box(**kw) as sb:
            sb.client.post(f"/naver/{kind}")
            sb.wait()
            res = sb.m.app.state["naver_result"] or {}
            items = res.get("items", [])
            rows.append(f"{label}: 쓰기 {sb.ch.w} · 점검 {sum(i['ok'] for i in items)}/{len(items)} · 메시지 '{sb.m.app.state['naver_msg']}'")
            ok &= sb.ch.writes() == 0
            if kind == "test":
                ok &= len(items) == 5 and all(i["ok"] for i in items)
            else:
                ok &= "완료" in sb.m.app.state["naver_msg"]
    rec("V4", ok, " / ".join(rows))


# ------------------------------------------------------------------ V5 크롬 하나만
def V5():
    rows, ok = [], True
    with box(hold=0.4) as sb:  # (가) 연결 테스트 두 번 빨리
        sb.client.post("/naver/test"); sb.client.post("/naver/test")
        sb.wait()
        rows.append(f"테스트 2번 빨리: 크롬 {sb.ch.opened}개, 동시 최대 {sb.ch.max_cur}")
        ok &= sb.ch.opened == 1 and sb.ch.max_cur == 1
    with box(hold=0.4) as sb:  # (나) 로그인 + 테스트
        sb.client.post("/naver/login"); sb.client.post("/naver/test")
        sb.wait()
        rows.append(f"로그인+테스트: 크롬 {sb.ch.opened}개, 동시 최대 {sb.ch.max_cur}")
        ok &= sb.ch.opened == 1 and sb.ch.max_cur == 1
    with box(hold=0.4) as sb:  # (다) 테스트 진행 중 글 승인 → 테스트 뒤 차례로
        p = ready_post(sb)
        sb.ch.reset_counts()
        sb.client.post("/naver/test")
        sb.approve(p["id"], wait=False)
        sb.wait()
        st = sb.post(p["id"])["status"]
        rows.append(f"테스트 중 승인: 크롬 {sb.ch.opened}개(차례로), 동시 최대 {sb.ch.max_cur}, 글 상태 {st}, 임시저장 {sb.ch.w['임시저장']}·발행 {sb.ch.w['발행']}")
        ok &= sb.ch.max_cur == 1 and sb.ch.opened == 2 and st == "saved" and sb.ch.w["임시저장"] == 1 and sb.ch.w["발행"] == 0
    with box(hold=0.4) as sb:  # (라) 승인(임시저장) 진행 중 테스트 → 무시 또는 차례
        p = ready_post(sb)
        sb.ch.reset_counts()
        sb.approve(p["id"], wait=False)
        REAL_SLEEP(0.15)
        sb.client.post("/naver/test")
        sb.wait()
        st = sb.post(p["id"])["status"]
        rows.append(f"승인 중 테스트: 크롬 {sb.ch.opened}개, 동시 최대 {sb.ch.max_cur}, 글 상태 {st}")
        ok &= sb.ch.max_cur == 1 and st == "saved"
    rec("V5", ok, " / ".join(rows))


# ------------------------------------------------------------------ V6 실패 뒤 잠금 풀림 / V7 캡처
def V6_V7():
    rows6, rows7, ok6, ok7 = [], [], True, True
    fails = {
        "5분 로그인 시간 초과": dict(cookie=False, session=False),
        "크롬 창 닫힘": dict(close_on_editor=True),
        "에디터 못 찾음": dict(editor_ok=False),
        "점검 중 로그인 화면으로 바뀜": dict(redirect_mid=True),
    }
    for label, kw in fails.items():
        with box() as sb:
            # 먼저 성공 1번(이전 캡처를 남겨 둠)
            sb.client.post("/naver/test"); sb.wait()
            had_prev = (sb.data / "naver_check.png").exists()
            for k, v in kw.items():
                setattr(sb.ch, k, v)
            sb.ch.reset_counts()
            sb.client.post("/naver/test"); sb.wait()
            free, busy = lock_free(sb), sb.m.app.state["naver_busy"]
            code, html = settings_html(sb)
            card = naver_card(html)
            shot_file = (sb.data / "naver_check.png").exists()
            shows_img = "/naver/shot" in card
            # 다시 누르기(정상으로 돌려 놓고)
            for k, v in dict(cookie=True, session=True, editor_ok=True, close_on_editor=False, redirect_mid=False).items():
                setattr(sb.ch, k, v)
            n0 = sb.ch.opened
            sb.client.post("/naver/test"); sb.wait()
            again = sb.ch.opened == n0 + 1 and (sb.m.app.state["naver_result"] or {}).get("editor") is True
            rows6.append(f"{label}: 잠금 풀림 {free}·⏳ {('⏳' in card)}·다시 누르면 다시 됨 {again}·안내 '{sb.m.app.state['naver_msg']}'")
            ok6 &= free and not busy and "⏳" not in card and again and code == 200
            rows7.append(f"{label}: 이전 캡처 있었음 {had_prev} → 실패 뒤 캡처 파일 {shot_file}·화면에 사진 {shows_img}")
            ok7 &= had_prev and not shot_file and not shows_img
    # 작업 시작 실패 / publisher 불러오기 실패
    with box() as sb:
        def boom(*a):
            raise RuntimeError("가짜: 스레드 시작 실패")
        with mock.patch.object(sb.m.app, "bg", boom):
            r = sb.client.post("/naver/test")
        free = lock_free(sb)
        sb.client.post("/naver/test"); sb.wait()
        again = sb.ch.opened == 1
        rows6.append(f"작업 시작 실패: 응답 {r.status_code}·잠금 풀림 {free}·다시 됨 {again}")
        ok6 &= r.status_code in (302, 303) and free and again and not sb.m.app.state["naver_busy"]
    with box() as sb:
        with mock.patch.dict(sys.modules, {"publisher": None}):
            sb.client.post("/naver/test"); sb.wait()
        free, msg = lock_free(sb), sb.m.app.state["naver_msg"]
        sb.client.post("/naver/test"); sb.wait()
        again = sb.ch.opened == 1
        rows6.append(f"publisher 불러오기 실패: 잠금 풀림 {free}·안내 '{msg[:40]}'·다시 됨 {again}")
        ok6 &= free and again and msg.startswith("오류")
    # 성공 때 캡처 1장, 글쓰기 화면에서만
    with box() as sb:
        sb.client.post("/naver/test"); sb.wait()
        shots = sb.ch.shots
        inside = all(str(p).startswith(str(sb.data)) for _, p in shots)
        rows7.append(f"성공: 캡처 {len(shots)}장, 찍은 화면 {[u.split('/')[-1] for u, _ in shots]}, 임시 data 안 {inside}")
        ok7 &= len(shots) == 1 and "postwrite" in shots[0][0] and inside
        r = sb.client.get("/naver/shot")
        ok7 &= r.status_code == 200
    rec("V6", ok6, " / ".join(rows6))
    rec("V7", ok7, " / ".join(rows7))


# ------------------------------------------------------------------ V8 옛 쿠키
def V8():
    rows, ok = [], True
    with box(cookie=True, session=False) as sb:  # [네이버 로그인], 사용자는 로그인 안 함
        sb.client.post("/naver/login"); sb.wait()
        msg = sb.m.app.state["naver_msg"]
        rows.append(f"[네이버 로그인]·로그인 안 함: '{msg}'·로그인 화면 {sb.ch.login_pages}번")
        ok &= "완료" not in msg and sb.ch.login_pages >= 1
    with box(cookie=True, session=False, login_after=3) as sb:  # [네이버 로그인], 새로 로그인함
        sb.client.post("/naver/login"); sb.wait()
        msg = sb.m.app.state["naver_msg"]
        rows.append(f"[네이버 로그인]·새로 로그인: '{msg}'")
        ok &= "완료" in msg
    with box(cookie=True, session=False) as sb:  # [연결 테스트]
        sb.client.post("/naver/test"); sb.wait()
        code, html = settings_html(sb)
        card = naver_card(html)
        login_row, editor_row = row(card, "네이버 로그인"), row(card, "글쓰기 화면 열기")
        all_ok = "모두 정상" in card
        err = (sb.m.app.state["naver_result"] or {}).get("error", "")
        rows.append(f"[연결 테스트]: 표 '네이버 로그인' {login_row}·'글쓰기 화면' {editor_row}·'모두 정상' {all_ok}·안내 '{err[:45]}'·멈춤 {sb.m.app.state['naver_busy']}")
        ok &= login_row != "✅" and not all_ok and "로그인" in err and not sb.m.app.state["naver_busy"]
    rec("V8", ok, " / ".join(rows))


# ------------------------------------------------------------------ V8 재검증: 집중 재현 + 관찰 1~4
def card_state(sb):
    code, html = settings_html(sb)
    card = naver_card(html)
    m = re.search(r'<div class="(warn|flash)">([^<]*)</div>', card)
    return dict(code=code, card=card, html=html, login=row(card, "네이버 로그인"), editor=row(card, "글쓰기 화면 열기"),
                all_ok="모두 정상" in card, box=(m.group(1), m.group(2).strip()) if m else None,
                photo_sentence="아래 사진은" in card, img="/naver/shot" in card)


def V8b():
    """옛 쿠키 집중 재현: 쿠키는 남았는데 로그인 화면 → 로그인 ❌ / 글쓰기 화면은 열렸는데 에디터 못 찾음 → 로그인 ✅."""
    rows, ok = [], True
    cases = [
        ("쿠키 남음+로그인 화면으로 돌아감", dict(cookie=True, session=False), "❌"),
        ("쿠키 남음+로그인 화면, 두 번 연속", dict(cookie=True, session=False), "❌"),
        ("쿠키 없음+로그인 안 함(5분 초과)", dict(cookie=False, session=False), "❌"),
        ("글쓰기 화면 열림+에디터 못 찾음", dict(editor_ok=False), "✅"),
        ("글쓰기 주소가 PostWriteForm.naver로 열림+에디터 못 찾음",
         dict(editor_ok=False, write_url="https://blog.naver.com/PostWriteForm.naver?blogId=fake"), "✅"),
        ("글쓰기 주소가 PostWriteForm.naver로 열림+정상", dict(write_url="https://blog.naver.com/PostWriteForm.naver?blogId=fake"), "✅"),
    ]
    for label, kw, want in cases:
        with box(**kw) as sb:
            n = 2 if "두 번" in label else 1
            for _ in range(n):
                sb.client.post("/naver/test"); sb.wait()
            st = card_state(sb)
            r = sb.m.app.state["naver_result"] or {}
            good = st["login"] == want and st["code"] == 200 and not sb.m.app.state["naver_busy"]
            if want == "❌":
                good &= not st["all_ok"] and st["editor"] != "✅" and bool(r.get("error"))
            if "정상" in label:
                good &= st["all_ok"] and st["editor"] == "✅"
            else:
                good &= not st["all_ok"]
            rows.append(f"{label}: 로그인 {st['login']}(기대 {want})·글쓰기 화면 {st['editor']}·모두 정상 {st['all_ok']}·안내 '{(r.get('error') or '')[:30]}'")
            ok &= good
    rec("V8b", ok, " / ".join(rows))


def OBS():
    """관찰 1~4: 실패 시 노란 안내 / 사진 없을 때 사진 문장 없음 / 진행 중 버튼 흐림 / 업데이트 문구."""
    rows, ok = [], True
    # 1. 실패 → 노란(warn) "점검 끝 — ❌", 성공 → 초록(flash) "점검 완료", 위·아래 판정 같음
    res = {}
    for label, kw in (("성공", {}), ("옛 쿠키", dict(cookie=True, session=False)), ("에디터 못 찾음", dict(editor_ok=False)),
                      ("창 닫힘", dict(close_on_editor=True))):
        with box(**kw) as sb:
            sb.client.post("/naver/test"); sb.wait()
            res[label] = card_state(sb)
    good1 = res["성공"]["box"] == ("flash", "점검 완료") and res["성공"]["all_ok"]
    for k in ("옛 쿠키", "에디터 못 찾음", "창 닫힘"):
        b = res[k]["box"]
        good1 &= bool(b) and b[0] == "warn" and b[1].startswith("점검 끝") and not res[k]["all_ok"]
    rows.append("1 안내 색: " + ", ".join(f"{k} {v['box']}·모두 정상 {v['all_ok']}" for k, v in res.items()))
    # 일부 요소만 못 찾음(에디터 열림) → 위 노란, 아래 '모두 정상' 없음
    with box() as sb:
        orig = sb.ch.publisher.SEL["image_btn"]
        real_wfs = _Page.wait_for_selector
        def wfs(self, sel, timeout=0, state=None):
            if sel == orig:
                raise sb.m.publisher.PWTimeout("가짜: 사진 버튼 없음")
            return real_wfs(self, sel, timeout, state)
        with mock.patch.object(_Page, "wait_for_selector", wfs):
            sb.client.post("/naver/test"); sb.wait()
        st = card_state(sb)
        res["일부 ❌"] = st
        g = bool(st["box"]) and st["box"][0] == "warn" and not st["all_ok"] and row(st["card"], "사진 버튼") != "✅"
        rows.append(f"1 일부 요소 ❌: 안내 {st['box']}·모두 정상 {st['all_ok']}·사진 {st['img']}")
        good1 &= g
    # Codex 의견(1205): diagnose가 예외를 던짐 / 항목 수가 모자람 → 초록 안내·'모두 정상' 0
    for label, fake in (("diagnose 예외", "raise"), ("항목 4/5만", "short")):
        with box() as sb:
            pub = sb.m.publisher
            def fd(shot, log=print, _k=fake, _pub=pub):
                if _k == "raise":
                    raise RuntimeError("가짜: 점검 중 예외")
                return {"login": True, "editor": True, "error": "", "url": "",
                        "items": [{"label": l, "key": k, "ok": True} for k, l in _pub.CHECKS[:-1]]}
            with mock.patch.object(pub, "diagnose", fd):
                sb.client.post("/naver/test"); sb.wait()
            st = card_state(sb)
            g = st["code"] == 200 and not st["all_ok"] and bool(st["box"]) and st["box"][0] == "warn"
            rows.append(f"1 {label}: 안내 {st['box']}·모두 정상 {st['all_ok']}")
            good1 &= g
    ok &= good1
    # 2. 사진 없을 때 '아래 사진은' 문장 없음, 사진 있을 때는 있음(일부 ❌)
    good2 = all(not res[k]["photo_sentence"] and not res[k]["img"] for k in ("옛 쿠키", "에디터 못 찾음", "창 닫힘"))
    good2 &= res["일부 ❌"]["photo_sentence"] == res["일부 ❌"]["img"]
    rows.append("2 사진 문장: " + ", ".join(f"{k} 문장 {v['photo_sentence']}·사진 {v['img']}" for k, v in res.items() if k != "성공"))
    ok &= good2
    # 3. 진행 중 버튼 흐림: CSS 규칙 + 진행 중 두 버튼 disabled
    with box(hold=0.5) as sb:
        sb.client.post("/naver/test")
        html = settings_html(sb)[1]
        sb.wait()
    css = re.search(r"\.btn:disabled\{[^}]*\}", html)
    nd = naver_card(html).count("disabled")
    good3 = bool(css) and "opacity" in css.group(0) and nd == 2
    rows.append(f"3 흐림: CSS {css.group(0) if css else '없음'}·진행 중 disabled {nd}/2")
    ok &= good3
    # 4. 업데이트 문구
    html = res["성공"]["html"]
    good4 = "최신 판" in html and "버전" in html and "덮어쓰면 됩니다" not in html
    i = html.find("업데이트할 때")
    frag = re.sub(r"\s+", " ", re.sub("<[^>]+>", "", html[i:i + 160])).strip()
    rows.append(f"4 문구: '{frag[:110]}'")
    ok &= good4
    rec("OBS", ok, " / ".join(rows))


# ------------------------------------------------------------------ V9 업데이터 / V10 버전
def V9_V10():
    rows9, ok9 = [], True
    files = [p.name for p in ROOT.rglob("*") if p.is_file() and "updat" in p.name.lower()
             and not any(x in p.parts for x in ("venv", ".git", "verify", "docs"))]
    with box() as sb:
        app = sb.m.app.app
        routes = sorted(str(r) for r in app.url_map.iter_rules() if "updat" in str(r).lower())
        p = sb.make_draft("종이배-접기")
        pages = {"/": None, "/settings": None, f"/post/{p['id']}": None}
        for u in pages:
            pages[u] = sb.client.get(u).get_data(as_text=True)
        upd_ui = {u: len(re.findall(r"<(?:button|form|input)[^>]*(?:updat|업데이트)", h, re.I)) +
                  len(re.findall(r"<button[^>]*>[^<]*업데이트", h)) for u, h in pages.items()}
        ver = {u: ("버전 1.6" in h) for u, h in pages.items()}
        cfg = sb.m.config.VERSION
    tpl_15 = [str(f.relative_to(ROOT)) for f in list((ROOT / "templates").glob("*.html")) + list(ROOT.glob("*.py"))
              if "버전 1.5" in f.read_text("utf-8")]
    lit16 = [str(f.relative_to(ROOT)) for f in list((ROOT / "templates").glob("*.html")) + list(ROOT.glob("*.py"))
             if re.search(r"['\"]1\.6['\"]|버전 1\.6", f.read_text("utf-8"))]
    docs_upd = []
    for d in ("docs/매뉴얼.md", "docs/실행방법.md", "README.md"):
        t = (ROOT / d).read_text("utf-8")
        docs_upd += [f"{d}: {l.strip()[:60]}" for l in t.splitlines() if re.search(r"updater|업데이터|\[업데이트\]|/update", l)]
    rows9.append(f"파일 {files or '없음'} · 라우트 {routes or '없음'} · 화면 업데이트 버튼·폼 {upd_ui} · 문서 업데이터 안내 {docs_upd or '없음'}")
    ok9 &= not files and not routes and not any(upd_ui.values()) and not docs_upd
    rec("V9", ok9, " / ".join(rows9))
    ok10 = all(ver.values()) and not tpl_15 and cfg == "1.6" and lit16 == ["config.py"]
    rec("V10", ok10, f"버전 1.6 표시 {ver} · config.VERSION={cfg} · 고정 '버전 1.5' {tpl_15 or '없음'} · '1.6' 글자 있는 파일 {lit16}")


# ------------------------------------------------------------------ V11 설정 화면 엉뚱하게
def V11():
    rows, ok, codes = [], True, {}
    with box(hold=0.5) as sb:
        p = ready_post(sb)
        sb.ch.reset_counts()
        codes["①테스트 두 번"] = [sb.client.post("/naver/test").status_code, sb.client.post("/naver/test").status_code]
        busy_html = settings_html(sb)[1]
        card = naver_card(busy_html)
        disabled = card.count("disabled")
        codes["②로그인 두 번(진행 중)"] = [sb.client.post("/naver/login").status_code, sb.client.post("/naver/login").status_code]
        with mock.patch.object(sb.m.writer, "check_key", lambda: None):  # 가짜 Claude엔 models가 없어 키 확인만 대신함
            codes["④진행 중 키 저장"] = sb.client.post("/settings", data={}).status_code
        codes["⑤진행 중 글 승인"] = sb.approve(p["id"], wait=False).status_code
        codes["⑥진행 중 새로고침×5"] = [sb.client.get("/settings").status_code for _ in range(5)]
        sb.wait()
        opened, maxc = sb.ch.opened, sb.ch.max_cur
        codes["⑦GET /naver/test"] = sb.client.get("/naver/test").status_code
        codes["⑧POST /naver/xyz"] = sb.client.post("/naver/xyz").status_code
        st = sb.post(p["id"])["status"]
        errs = list(sb.thread_errs)
    with box() as sb:
        codes["⑨캡처 없을 때 /naver/shot"] = sb.client.get("/naver/shot").status_code
        sb.ch.editor_ok = False
        sb.client.post("/naver/test"); sb.wait()
        sb.ch.editor_ok = True
        codes["⑩실패 직후 다시"] = sb.client.post("/naver/test").status_code
        sb.wait()
        again = (sb.m.app.state["naver_result"] or {}).get("editor") is True
        errs += sb.thread_errs
    flat = [c for v in codes.values() for c in (v if isinstance(v, list) else [v])]
    n500 = sum(1 for c in flat if c >= 500)
    rows.append(f"응답 {codes} · 500 오류 {n500} · 처리 안 된 예외 {len(errs)} · 진행 중 버튼 disabled {disabled}/2 · "
                f"크롬 {opened}개(동시 최대 {maxc}) · 승인 글 {st} · 실패 뒤 다시 {again}")
    ok = n500 == 0 and not errs and disabled == 2 and maxc == 1 and st == "saved" and again
    rec("V11", ok, " / ".join(rows) + (f" / 예외: {errs[:2]}" if errs else ""))


def run():
    print("blog-writer-2 검증(v16_check) — 가짜 크롬, 진짜 네이버·Claude 0\n", flush=True)
    for f in (V3, V4, V5, V6_V7, V8, V8b, OBS, V9_V10, V11):
        try:
            f()
        except Exception as e:  # 검증 프로그램 자체 오류도 ❌로 남긴다
            import traceback
            traceback.print_exc()
            rec(f.__name__, False, f"검증 프로그램 오류: {e!r}")
    day = datetime.date.today().isoformat()
    out = ROOT / "docs" / "verify" / f"결과_v16_{day}.md"
    lines = [f"# v16_check 결과 ({day})\n", "| 항목 | 결과 | 근거 |", "|---|---|---|"]
    lines += [f"| {i} | {'✅' if ok else '❌'} | {d.replace('|', '/')} |" for i, ok, d in R]
    out.write_text("\n".join(lines) + "\n", "utf-8")
    print(f"\n합격 {sum(ok for _, ok, _ in R)}/{len(R)} · 결과 파일: {out}")


if __name__ == "__main__":
    run()
