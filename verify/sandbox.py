"""임시 폴더에 가짜 claude-settings와 가짜 data/를 만들고, 제품 코드의 바꿔 끼우는 자리를 가짜로 바꾼다.

실제 claude-settings, 실제 data/, .env, data/browser_profile은 건드리지 않는다(열지도 않음).
"""
import contextlib
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from verify import fakes

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_mods = None
FAKE_KEY = "sk" + "-verify-fake-not-a-real-key"  # 형식만 맞춘 가짜(실제 호출은 가짜 작성기로 막힘)


def product():
    """제품 모듈을 한 번만 불러온다. .env를 읽지 않게, 저장소 안에 data/ 폴더를 만들지 않게 막는다."""
    global _mods
    if _mods is None:
        with mock.patch("dotenv.load_dotenv", return_value=False), mock.patch.object(Path, "mkdir"):
            import config  # noqa
        import app, ieum_bridge, publisher, store, writer, trends  # noqa
        _mods = SimpleNamespace(config=config, app=app, bridge=ieum_bridge, publisher=publisher,
                                store=store, writer=writer, trends=trends)
    return _mods


class Tripwire:
    """진짜 바깥 호출이 일어나면 세고 막는다(네트워크, 진짜 playwright, 진짜 Anthropic)."""

    def __init__(self):
        self.hits = []

    def hit(self, what):
        def f(*a, **kw):
            self.hits.append(what)
            raise RuntimeError(f"검증 중 진짜 바깥 호출 차단: {what}")
        return f


TOPIC_FIELDS = ("- 독자: 종이접기를 처음 하는 사람(지어낸 독자)\n"
                "- 핵심 메시지(한두 줄): 천천히 접으면 오래 뜬다\n"
                "- 꼭 들어갈 내용: 접는 순서 표\n"
                "- 넣지 말 것: 실제 내담자 이야기\n"
                "- 참고 링크: https://example.invalid/ref\n"
                "- 성화 경험 메모: (지어낸 메모) 비 오는 날 접어 본 기억\n")

RECORD_HEAD = ("# 블로그 발행기록 (콘텐츠팀이 씀, \"성화 확인 완료\"는 총괄이 채움)\n\n"
               "| 날짜 | 제목 | 글감 파일 | 방식(임시저장/발행) | 네이버 링크 | 성화 확인 완료 | 2주 뒤 반응 점검 |\n"
               "|---|---|---|---|---|---|---|\n")

MEMO_HEAD = ("# 총괄 관제탑이 받는 메모\n\n새 메모는 아래 `---` 바로 밑에 넣는다.\n\n"
             "```\n## 날짜 · 예시 → 총괄 · 예시 · 상태: 새 메모\n---\n```\n\n---\n\n"
             "## 2026-12-01 · 가상팀 → 총괄 · 기존 메모 · 상태: 읽음\n기존 메모 본문(지어낸 것) 1\n\n"
             "## 2026-11-30 · 가상팀 → 총괄 · 기존 메모 · 상태: 읽음\n기존 메모 본문(지어낸 것) 2\n")


class Sandbox:
    def __init__(self, auto_publish=False, push_failures=0, pull_fails=False, key=True,
                 article=None, ai_mode="ok", save_available=True, launch_delay=0.0):
        self.opts = dict(auto_publish=auto_publish, key=key)
        self.article = article or fakes.make_article()
        self.ai_mode = ai_mode
        self.git = fakes.FakeGit(push_failures, pull_fails)
        self.save_available, self.launch_delay = save_available, launch_delay
        self.threads = []
        self.tripwire = Tripwire()
        self.minute = 0

    # -------------------------------------------------- 열기/닫기
    def __enter__(self):
        m = self.m = product()
        self.tmp = Path(tempfile.mkdtemp(prefix="bw-verify-"))
        self.settings = self.tmp / "settings"
        self.data = self.tmp / "data"
        for d in (self.data / "posts", self.data / "images", self.data / "browser_profile"):
            d.mkdir(parents=True)
        self.blog = self.settings / "이음랩" / "블로그"
        for d in ("글감", "승인", "초안"):
            (self.blog / d).mkdir(parents=True)
            (self.blog / d / "README.md").write_text(f"{d} 폴더(검증용 사본)\n", "utf-8")
        (self.blog / "발행기록.md").write_text(RECORD_HEAD, "utf-8")
        (self.settings / "전달메모").mkdir(parents=True)
        self.memo = self.settings / "전달메모" / "총괄.md"
        self.memo.write_text(MEMO_HEAD, "utf-8")
        self._git_local("init", "-q")
        self._git_local("config", "user.name", "verify-bot")
        self._git_local("config", "user.email", "verify@example.invalid")
        self._git_local("config", "core.autocrlf", "false")
        self._git_local("config", "core.quotepath", "false")
        self._git_local("add", "-A")
        self._git_local("commit", "-q", "-m", "가짜 claude-settings 처음")
        # 2차(12/04): 진짜 claude-settings처럼 원격(upstream)을 둔다 — 임시 폴더 안의 bare 저장소(네트워크 0).
        # 제품의 키 검사가 '@{u}에 이미 올라간 줄은 빼고' 보므로, 원격이 없으면 현실과 다르게 동작한다.
        self.remote = self.tmp / "remote.git"
        subprocess.run(["git", "init", "-q", "--bare", str(self.remote)], capture_output=True)
        self._git_local("remote", "add", "origin", str(self.remote))
        self._git_local("push", "-q", "-u", "origin", "HEAD")

        self.naver = fakes.FakeNaver(m.publisher, self.save_available, self.launch_delay)
        self.claude = fakes.FakeClaude(self.article, self.ai_mode)
        env = {k: v for k, v in os.environ.items()
               if k not in set(m.config.EDITABLE) | {"AUTO_PUBLISH", "IEUM_SETTINGS_DIR", "CLAUDE_MODEL"}}
        env["IEUM_SETTINGS_DIR"] = str(self.settings)
        env["AUTO_PUBLISH"] = "true" if self.opts["auto_publish"] else "false"
        if self.opts["key"]:
            env["ANTHROPIC_API_KEY"] = FAKE_KEY

        st = self.stack = contextlib.ExitStack()
        st.enter_context(mock.patch.dict(os.environ, env, clear=True))
        P = lambda obj, name, val: st.enter_context(mock.patch.object(obj, name, val))
        for name, val in {"DATA": self.data, "POSTS_DIR": self.data / "posts", "IMAGES_DIR": self.data / "images",
                          "PROFILE_DIR": self.data / "browser_profile", "ENV_FILE": self.tmp / "unused.env"}.items():
            P(m.config, name, val)
        P(m.store, "POSTS_DIR", self.data / "posts")
        P(m.store, "now", self.now)
        P(m.app, "TOPICS_FILE", self.data / "topics.json")
        P(m.app, "IMAGES_DIR", self.data / "images")
        P(m.app, "bg", self.bg)
        P(m.app.trends, "naver_news", lambda *a, **k: [])
        P(m.publisher, "IMAGES_DIR", self.data / "images")
        P(m.publisher, "PROFILE_DIR", self.data / "browser_profile")
        P(m.publisher, "sync_playwright", self.naver)
        P(m.writer, "_client", self.claude)
        P(m.bridge, "GIT_RUNNER", self.git)
        st.enter_context(mock.patch("time.sleep", lambda s: None))
        # 진짜 바깥 호출 덫
        import anthropic, requests
        P(anthropic, "Anthropic", self.tripwire.hit("Anthropic API"))
        P(requests, "get", self.tripwire.hit("requests.get"))
        P(requests, "post", self.tripwire.hit("requests.post"))
        P(socket.socket, "connect", self.tripwire.hit("socket.connect"))
        P(socket, "create_connection", self.tripwire.hit("socket.create_connection"))
        try:
            import playwright.sync_api as psa
            P(psa, "sync_playwright", self.tripwire.hit("진짜 playwright"))
        except ImportError:
            pass
        m.app.app.config["TESTING"] = True
        self.client = m.app.app.test_client()
        return self

    def __exit__(self, *exc):
        self.wait()
        self.stack.close()
        shutil.rmtree(self.tmp, ignore_errors=True)
        return False

    # -------------------------------------------------- 시계·백그라운드
    def now(self):
        h, mi = divmod(self.minute, 60)
        return f"2026-01-05 {10 + h:02d}:{mi:02d}"  # 지난 날짜로 고정(미래 승인 시각 거부 규칙과 충돌 없게)

    def tick(self, n=1):
        self.minute += n
        return self.now()

    def bg(self, fn, *a):
        t = threading.Thread(target=fn, args=a, daemon=True)
        self.threads.append(t)
        t.start()

    def wait(self):
        while self.threads:
            self.threads.pop(0).join(timeout=30)

    # -------------------------------------------------- git(로컬, 사본 안에서만)
    def _git_local(self, *args):
        r = subprocess.run(["git", *args], cwd=str(self.settings), capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
        return r.stdout.strip()

    def committed_files(self):
        """처음 커밋 뒤 커밋된 파일 목록(커밋마다)."""
        out = self._git_local("log", "--format=@@%s", "--name-only", "-z")
        return out

    def last_commit_files(self):
        return [l for l in self._git_local("show", "--name-only", "--format=", "HEAD").splitlines() if l]

    # -------------------------------------------------- 자료 깔기(지어낸 것)
    def topic(self, name="종이배-접기", status="투입", fields=TOPIC_FIELDS, title="종이배 접기 가상 안내"):
        f = self.blog / "글감" / f"{name}.md"
        f.write_text(f"# {title}\n- 상태: {status}\n{fields}", "utf-8")
        return f

    def approval(self, name="종이배-접기", status="승인", target=None, when=None, how="임시저장", raw=None,
                 filename=None):
        f = self.blog / "승인" / (filename or f"{name}.md")
        if raw is None:
            target = target if target is not None else f"이음랩/블로그/초안/{name}.md"
            when = when or self.tick()
            raw = (f"# 승인: 종이배 접기\n- 글: {target}\n- 상태: {status}\n"
                   f"- 성화 승인 시각: {when} (성화 말: \"지어낸 승인 문장\")\n- 발행 방식: {how}\n")
        f.write_text(raw, "utf-8")
        return f

    def confirmed_rows(self, rows):
        """rows: [(글감 파일, 방식, 확인칸)]"""
        f = self.blog / "발행기록.md"
        text = f.read_text("utf-8")
        for topic, how, ok in rows:
            text += f"| 2026-11-20 | 지어낸 글 | {topic} | {how} |  | {ok} |  |\n"
        f.write_text(text, "utf-8")

    # -------------------------------------------------- 조작
    def press_ingest(self):
        r = self.client.post("/ieum/ingest")
        self.wait()
        return r

    def make_draft(self, name="종이배-접기"):
        self.topic(name)
        self.press_ingest()
        posts = [p for p in self.m.store.all_posts() if p.get("ieum_topic") == name]
        return posts[0] if posts else None

    def approve(self, pid, mode=None, wait=True):
        data = {} if mode is None else {"mode": mode}
        r = self.client.post(f"/post/{pid}/approve", data=data)
        if wait:
            self.wait()
        return r

    def post(self, pid):
        return self.m.store.get(pid)

    def log_text(self, pid):
        return "\n".join(self.post(pid).get("log", []))
