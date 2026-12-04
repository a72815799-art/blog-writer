import json
import time
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest


class FakeGit:
    def __init__(self):
        self.calls = []
        self.push_failures = 0
        self.pull_fails = False

    def __call__(self, args, cwd):
        self.calls.append((args, cwd))
        command = args[0]
        if command == "pull" and self.pull_fails:
            return 1, "오프라인"
        if command == "push" and self.push_failures:
            self.push_failures -= 1
            return 1, "오프라인"
        if command == "add" and any(not (cwd / name).exists() for name in args[2:]):
            return 128, "존재하지 않는 경로"
        if command == "diff":
            return 1, ""
        return 0, ""


class FakeNaver:
    url = "https://example.invalid/123456789"

    def __init__(self, publisher, monkeypatch):
        self.opened = self.saved = self.publish_clicked = self.published = 0
        self.save_available = True
        self.logged_in = True  # v1.6 로그인 대기(_wait_login)가 쿠키를 본다
        self.login_pages = 0
        self.html = []
        self.titles = []
        self.publisher = publisher
        self.page = SimpleNamespace(
            goto=self.goto,
            keyboard=SimpleNamespace(type=self.type_text, press=lambda *args: None),
            click=self.click,
            wait_for_selector=lambda *args, **kwargs: SimpleNamespace(click=lambda: None),
        )
        monkeypatch.setattr(publisher, "sync_playwright", lambda: nullcontext(self))
        monkeypatch.setattr(publisher, "_browser", self.open_browser)
        monkeypatch.setattr(publisher, "_editor", lambda page: page)
        monkeypatch.setattr(publisher, "_click_if", self.click_if)
        monkeypatch.setattr(publisher, "_paste_html", lambda page, frame, html: self.html.append(html))

    def open_browser(self, playwright):
        assert playwright is self
        self.opened += 1
        return SimpleNamespace(pages=[self.page], close=lambda: None, cookies=self.cookies)

    def cookies(self):
        return [{"name": "NID_AUT", "value": "fake"}] if self.logged_in else []

    def goto(self, url, **kwargs):
        if "nidlogin" in url:
            self.login_pages += 1
        self.page.url = url

    def type_text(self, text, **kwargs):
        if self.last_selector == self.publisher.SEL["title"]:
            self.titles.append(text)

    def click(self, selector):
        self.last_selector = selector
        if selector == self.publisher.SEL["publish_btn"]:
            self.publish_clicked += 1
        if selector == self.publisher.SEL["confirm_btn"]:
            self.published += 1
            self.page.url = self.url

    def click_if(self, frame, selector, timeout=2500):
        if selector == self.publisher.SEL["save_btn"] and self.save_available:
            self.saved += 1
            return True
        return False

    @property
    def clicks(self):
        return self.saved, self.publish_clicked, self.published


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    # config creates directories at import time. Defer those calls until the
    # paths below point into the test sandbox.
    with patch("dotenv.load_dotenv", return_value=False), patch.object(Path, "mkdir"):
        import config

    data = tmp_path / "data"
    settings = tmp_path / "settings"
    for key, path in {
        "DATA": data,
        "POSTS_DIR": data / "posts",
        "IMAGES_DIR": data / "images",
        "PROFILE_DIR": data / "browser_profile",
    }.items():
        path.mkdir(parents=True, exist_ok=True)
        monkeypatch.setattr(config, key, path)
    monkeypatch.setattr(config, "ENV_FILE", tmp_path / "unused.env")

    import app
    import ieum_bridge as bridge
    import publisher
    import store
    import writer

    for key in config.EDITABLE:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("IEUM_SETTINGS_DIR", str(settings))
    monkeypatch.setenv("AUTO_PUBLISH", "false")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test-only-credential-do-not-use")
    monkeypatch.setattr(store, "POSTS_DIR", data / "posts")
    monkeypatch.setattr(app, "TOPICS_FILE", data / "topics.json")
    monkeypatch.setattr(app, "IMAGES_DIR", data / "images")
    monkeypatch.setattr(publisher, "IMAGES_DIR", data / "images")
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    monkeypatch.setattr(app, "bg", lambda fn, *args: fn(*args))
    monkeypatch.setitem(app.app.config, "TESTING", True)
    monkeypatch.setattr(app.trends, "naver_news", lambda topic: [])

    clock = SimpleNamespace(now="2026-12-04 10:00")
    monkeypatch.setattr(store, "now", lambda: clock.now)
    git = FakeGit()
    monkeypatch.setattr(bridge, "GIT_RUNNER", git)
    naver = FakeNaver(publisher, monkeypatch)

    ai_calls = []
    article = {
        "title": "지어낸 종이 마을 | 색종이 지도 만들기 🧭",
        "summary": "가상의 종이 마을을 그리는 방법입니다.",
        "body": (
            "## 지도 준비 🧭\n\n**가상의 종이 마을**에 들어갈 장소를 고릅니다.\n\n"
            "- 색종이 접기\n- 위치 표시하기\n\n"
            "| 장소 | 표시 |\n| --- | --- |\n| 종이 광장 | 별 ⭐ |\n\n"
            "[가상 자료](https://example.invalid/map)\n\n"
            + "\n\n".join(
                f"{i}번째 지도 조각에는 가상의 광장과 산책로를 표시합니다. "
                "같은 색으로 연결되는 길을 따라가며 종이 마을의 위치를 비교합니다."
                for i in range(1, 41)
            )
        ),
        "tags": ["색종이 지도", "종이마을"],
        "sources": ["https://example.invalid/source"],
        "images": [],
    }

    def fake_api(**kwargs):
        ai_calls.append(kwargs["messages"][0]["content"])
        result = json.dumps(article, ensure_ascii=False) if "format" in kwargs["output_config"] else "가상 조사 자료"
        return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=result)])

    # Preserve the real prompt assembly and missing-key check.
    monkeypatch.setattr(writer, "_client", lambda: SimpleNamespace(
        beta=SimpleNamespace(messages=SimpleNamespace(create=fake_api))
    ))

    blog = bridge.blog_dir()
    for directory in (blog / "글감", blog / "승인", settings / "전달메모"):
        directory.mkdir(parents=True)
    memo = settings / "전달메모" / "총괄.md"
    memo.write_text("# 전달메모\n\n---\n\n## 기존 메모\n", encoding="utf-8")
    client = app.app.test_client()

    def topic(name="paper-map", status="투입", fields=None):
        if fields is None:
            fields = "- 독자: 색종이 초보자\n- 핵심 메시지: 지도를 접어 봅니다\n- 넣지 말 것: 실제 내담자 이야기"
        path = blog / "글감" / f"{name}.md"
        path.write_text(f"# {article['title']}\n\n- 상태: {status}\n{fields}\n", encoding="utf-8")
        return path

    def draft(placeholder=False):
        if placeholder:
            article["body"] += "\n\n> [직접 경험 추가: 지도 접기]"
        topic()
        assert client.post("/ieum/ingest").status_code == 302
        post, = store.all_posts()
        assert post["status"] == "draft"
        return post

    def approval(name="paper-map", *, target=None, status="승인",
                 when="2026-12-04 10:01", mode="자동 발행"):
        if target is None:
            target = f"이음랩/블로그/초안/{name}.md"
        (blog / "승인" / f"{name}.md").write_text(
            f"- 글: {target}\n- 상태: {status}\n- 성화 승인 시각: {when}\n- 발행 방식: {mode}\n",
            encoding="utf-8",
        )

    def approve(post, data=None):
        response = client.post(f"/post/{post['id']}/approve", data=data)
        assert response.status_code == 302
        return store.get(post["id"])

    return SimpleNamespace(
        app=app, bridge=bridge, publisher=publisher, store=store, writer=writer,
        git=git, naver=naver, article=article, ai_calls=ai_calls, clock=clock, data=data,
        settings=settings, blog=blog, memo=memo, client=client, topic=topic, draft=draft,
        approval=approval, approve=approve, draft_md=blog / "초안" / "paper-map.md",
        record=blog / "발행기록.md",
    )
