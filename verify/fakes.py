"""검증용 가짜 부품: 가짜 작성기(Claude), 가짜 네이버 브라우저, 가짜 git(push·pull만 가짜).

진짜 Claude API·네이버·크롬·원격 git push는 부르지 않는다.
- 가짜 작성기: writer._client 자리에 끼워 프롬프트 조립은 진짜 코드 그대로 돌게 한다.
- 가짜 네이버: publisher.sync_playwright 자리에 끼운다. publisher의 _browser·_editor·_click_if는
  진짜 코드가 돌고, 그 아래 브라우저 객체만 가짜다. 브라우저 연 횟수, 임시저장·발행·확인 클릭 수를 센다.
- 가짜 git: add·diff·commit은 임시 폴더의 로컬 저장소에서 진짜로 돌리고(무엇이 커밋됐는지 보려고),
  pull·push는 기록만 하고 성공/실패를 흉내 낸다(네트워크 0).
"""
import contextlib
import json
import subprocess
import threading
import time
from types import SimpleNamespace

REAL_SLEEP = time.sleep  # 패치 전 진짜 sleep(경쟁 상황을 만들 때만 씀)


# ------------------------------------------------------------------ 가짜 글(지어낸 자료)
def make_article(placeholder=False, title=None):
    """긴 글(6,000자 이상) + 표·굵게·목록·링크·이모지. 모두 지어낸 내용."""
    paras = "\n\n".join(
        f"{i}번째 문단: 가상의 '종이배 공방'에서 배운 접기 순서를 정리합니다. "
        "물에 띄우기 전 접은 선을 손톱으로 한 번 더 눌러 주면 오래 떠 있어요. 🛶 "
        "이 내용은 검증용으로 지어낸 것입니다."
        for i in range(1, 61)
    )
    body = (
        "## 준비물 🧻\n\n**가상의 종이배 공방**에서 쓰는 준비물입니다.\n\n"
        "- 색종이 2장\n- 투명 테이프\n- 물이 담긴 대야\n\n"
        "| 단계 | 할 일 | 걸리는 시간 |\n| --- | --- | --- |\n"
        "| 1 | 반으로 접기 | 1분 |\n| 2 | 모서리 접기 ⭐ | 2분 |\n\n"
        "{{IMG:1}}\n\n"
        "자세한 접기 그림은 [가상 안내서](https://example.invalid/paper-boat?x=1&y=2)에 있어요.\n\n"
        "> 한 줄 인용: *천천히* 접을수록 잘 떠요 😊\n\n"
        + paras
    )
    if placeholder:
        body += "\n\n> ✍️ [직접 경험 추가: 처음 종이배를 띄운 날 느낌]"
    return {
        "title": title or "종이배 접기 | 가상 공방 안내 🛶",
        "summary": "지어낸 종이배 공방의 접기 순서입니다.",
        "body": body,
        "tags": ["종이배", "색종이 접기", "가상 공방"],
        "images": [{"marker": 1, "alt": "가상 종이배", "prompt": "paper boat"}],
        "sources": ["https://example.invalid/source-1", "https://example.invalid/source-2"],
    }


class FakeClaude:
    """writer._client() 대신. mode: ok | refusal | max_tokens | error"""

    def __init__(self, article, mode="ok"):
        self.article, self.mode, self.calls = article, mode, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def __call__(self):  # writer._client() 처럼 불림
        return self

    def create(self, **kw):
        self.calls.append(kw)
        if self.mode == "error":
            raise ConnectionError("가짜 서버 오류")
        stop = {"refusal": "refusal", "max_tokens": "max_tokens"}.get(self.mode, "end_turn")
        if "format" in kw.get("output_config", {}):
            text = json.dumps(self.article, ensure_ascii=False)
        else:
            text = "가상 조사 자료: 종이배는 지어낸 예시입니다. https://example.invalid/research"
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)])

    def prompts(self):
        out = []
        for kw in self.calls:
            for m in kw.get("messages", []):
                if isinstance(m.get("content"), str):
                    out.append(m["content"])
        return out


# ------------------------------------------------------------------ 가짜 네이버 브라우저
class FakeNaver:
    """publisher.sync_playwright 대신 끼운다. sync_playwright() → with 문 → p.chromium.launch_persistent_context."""

    POST_URL = "https://blog.naver.invalid/fakeblog/223000000001"

    def __init__(self, publisher, save_available=True, launch_delay=0.0):
        self.publisher = publisher
        self.SEL = publisher.SEL
        self.save_available = save_available
        self.launch_delay = launch_delay
        self.opened = self.save_clicks = self.publish_clicks = self.confirm_clicks = 0
        self.pasted, self.titles, self.goto_urls = [], [], []
        self.lock = threading.Lock()

    # sync_playwright()
    def __call__(self):
        return contextlib.nullcontext(self)

    @property
    def chromium(self):
        return self

    def launch_persistent_context(self, *a, **kw):
        with self.lock:
            self.opened += 1
        if self.launch_delay:
            REAL_SLEEP(self.launch_delay)
        return _Ctx(self)

    def counts(self):
        return {"브라우저": self.opened, "임시저장": self.save_clicks,
                "발행버튼": self.publish_clicks, "발행확인": self.confirm_clicks}


class _El:
    def __init__(self, nv, sel):
        self.nv, self.sel = nv, sel

    def click(self):
        self.nv_click(self.sel)

    def nv_click(self, sel):
        _count(self.nv, sel)


def _count(nv, sel, page=None):
    with nv.lock:
        if sel == nv.SEL["save_btn"]:
            nv.save_clicks += 1
        elif sel == nv.SEL["publish_btn"]:
            nv.publish_clicks += 1
        elif sel == nv.SEL["confirm_btn"]:
            nv.confirm_clicks += 1
            if page is not None:
                page.url = nv.POST_URL
    nv.last_sel = sel


class _Keyboard:
    def __init__(self, page):
        self.page = page

    def type(self, text, delay=0):
        if getattr(self.page.nv, "last_sel", None) == self.page.nv.SEL["title"]:
            self.page.nv.titles.append(text)

    def press(self, key):
        pass


class _Page:
    def __init__(self, nv):
        self.nv, self.url, self.frames = nv, "about:blank", []
        self.keyboard = _Keyboard(self)

    def goto(self, url, **kw):
        self.nv.goto_urls.append(url)
        self.url = url

    def query_selector(self, sel):
        return object() if sel == self.nv.SEL["content_root"] else None

    def query_selector_all(self, sel):
        return []

    def wait_for_selector(self, sel, timeout=0):
        ok = {self.nv.SEL["tag_input"]}
        if self.nv.save_available:
            ok.add(self.nv.SEL["save_btn"])
        if sel in ok:
            return _El(self.nv, sel)
        raise self.nv.publisher.PWTimeout(f"가짜 네이버: {sel} 없음")

    def click(self, sel):
        _count(self.nv, sel, self)

    def evaluate(self, js, args):
        self.nv.pasted.append(args[0])

    def expect_file_chooser(self, timeout=0):
        raise RuntimeError("가짜 네이버: 이미지 올리기는 검증 범위 밖")


class _Ctx:
    def __init__(self, nv):
        self.pages = [_Page(nv)]

    def grant_permissions(self, *a, **kw):
        pass

    def new_page(self):
        return self.pages[0]

    def cookies(self):
        # v1.6(blog-writer-2)부터 제품이 로그인 쿠키(NID_AUT)를 먼저 본다 — 로그인돼 있는 크롬 흉내(가짜 값)
        return [{"name": "NID_AUT", "value": "fake-cookie"}]

    def clear_cookies(self):
        pass

    def close(self):
        pass


# ------------------------------------------------------------------ 가짜 git
class FakeGit:
    """ieum_bridge.GIT_RUNNER 자리. pull·push는 흉내만, 나머지는 로컬 임시 저장소에서 진짜로."""

    def __init__(self, push_failures=0, pull_fails=False):
        self.push_failures = push_failures
        self.pull_fails = pull_fails
        self.calls = []
        self.lock = threading.Lock()

    def __call__(self, args, cwd):
        with self.lock:
            self.calls.append(list(args))
            cmd = args[0]
            if cmd == "pull":
                return (1, "가짜: 원격 연결 끊김") if self.pull_fails else (0, "")
            if cmd == "push":
                if self.push_failures > 0:
                    self.push_failures -= 1
                    return 1, "가짜: 원격 연결 끊김"
                # 성공이면 임시 폴더 안의 bare 원격으로 진짜 push(네트워크 0) — @{u}가 현실처럼 따라온다
            r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=60)
            return r.returncode, (r.stdout + r.stderr).strip()

    def count(self, cmd):
        return sum(1 for c in self.calls if c and c[0] == cmd)
