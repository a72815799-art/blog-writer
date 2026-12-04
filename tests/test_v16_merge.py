import os
import re
from importlib.util import find_spec
from threading import Event, Lock, Thread
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from test_ieum_workflow import assert_no_browser, assert_refused, set_dashboard_approval


@pytest.fixture
def v16(sandbox, monkeypatch):
    app = sandbox.app
    monkeypatch.setattr(app, "state", app.state.copy())
    monkeypatch.setattr(app, "publish_lock", Lock())
    monkeypatch.setattr(app, "DATA", sandbox.data)
    monkeypatch.setattr(app, "DIAG_SHOT", sandbox.data / "naver_check.png")
    wait_login = sandbox.publisher._wait_login
    monkeypatch.setattr(
        sandbox.publisher, "_wait_login",
        lambda ctx, page, log: wait_login(ctx, page, log, timeout=2),
    )
    return sandbox


def log_in_during_wait(v16, monkeypatch):
    def sleep(seconds):
        if seconds == 1:
            assert v16.naver.login_pages == 1
            v16.naver.logged_in = True

    monkeypatch.setattr(v16.publisher.time, "sleep", sleep)


@pytest.mark.parametrize("scenario, expected, login_pages", [
    ("cookie-present", True, 0),
    ("cookie-arrives", True, 1),
    ("timeout", False, 1),
])
def test_wait_login(v16, monkeypatch, scenario, expected, login_pages):
    v16.naver.logged_in = scenario == "cookie-present"
    if scenario == "cookie-arrives":
        log_in_during_wait(v16, monkeypatch)
    ctx = SimpleNamespace(cookies=v16.naver.cookies)
    assert v16.publisher._wait_login(ctx, v16.naver.page, Mock()) is expected
    assert v16.naver.login_pages == login_pages


@pytest.mark.parametrize("scenario", ["already-logged-in", "login-during-test", "timeout"])
def test_connection_diagnosis(v16, monkeypatch, scenario):
    naver = v16.naver
    naver.logged_in = scenario == "already-logged-in"
    if scenario == "login-during-test":
        log_in_during_wait(v16, monkeypatch)
    log = Mock()
    click = Mock(wraps=naver.page.click)
    type_text = Mock(wraps=naver.page.keyboard.type)
    press = Mock()
    screenshot = Mock()
    monkeypatch.setattr(naver.page, "click", click)
    monkeypatch.setattr(naver.page.keyboard, "type", type_text)
    monkeypatch.setattr(naver.page.keyboard, "press", press)
    monkeypatch.setattr(naver.page, "screenshot", screenshot, raising=False)

    result = v16.publisher.diagnose(v16.app.DIAG_SHOT, log=log)

    assert naver.opened == 1
    assert naver.login_pages == (0 if scenario == "already-logged-in" else 1)
    if scenario != "already-logged-in":
        assert any("로그인해 주세요" in call.args[0] for call in log.call_args_list)
    if scenario == "timeout":
        assert result["login"] is result["editor"] is False
        assert result["items"] == []
        assert "5분 안에 네이버 로그인이 되지 않았습니다" in result["error"]
        screenshot.assert_not_called()
    else:
        assert result["login"] is result["editor"] is True
        assert not result["error"]
        assert len(result["items"]) == 5
        assert {item["key"]: item["ok"] for item in result["items"]} == dict.fromkeys(
            ("title", "body", "image_btn", "publish_btn", "save_btn"), True,
        )
        screenshot.assert_called_once_with(path=str(v16.app.DIAG_SHOT))
        assert naver.page.url.endswith("/postwrite")
    click.assert_not_called()
    type_text.assert_not_called()
    press.assert_not_called()
    assert naver.html == []
    assert naver.clicks == (0, 0, 0)


@pytest.mark.parametrize("missing, reason", [
    ("approval-file", "총괄 승인 파일이 아직 없어요"),
    ("dashboard-approval", "대시보드 승인이 없거나"),
    ("body-changed", "승인 뒤 글이 바뀌었어요"),
])
def test_unapproved_publish_never_opens_login(v16, missing, reason):
    post = v16.draft()
    v16.naver.logged_in = False
    if missing != "approval-file":
        v16.approval()
    if missing == "dashboard-approval":
        # Exercise the guard even if an inconsistent status reaches the job.
        post["status"] = "approved"
    else:
        set_dashboard_approval(v16, post)
    if missing == "body-changed":
        post["body"] += "\n\n승인 뒤 수정한 문단입니다."
    v16.store.save(post)

    v16.app.job_publish(post["id"], "publish")

    assert_refused(v16.store.get(post["id"]), reason)
    assert_no_browser(v16)
    assert v16.naver.login_pages == 0


def test_approved_publish_waits_for_login_and_uses_guard_mode(v16, monkeypatch):
    post = v16.draft()
    v16.approval()
    set_dashboard_approval(v16, post)
    v16.naver.logged_in = False
    log_in_during_wait(v16, monkeypatch)
    guard = Mock(wraps=v16.bridge.guard)
    monkeypatch.setattr(v16.bridge, "guard", guard)

    v16.app.job_publish(post["id"], "publish")

    guard.assert_called_once()
    assert guard.call_args.args[1] == "publish"
    saved = v16.store.get(post["id"])
    assert saved["status"] == "saved"
    assert saved["ieum_mode"] == "draft"
    assert v16.naver.opened == v16.naver.login_pages == 1
    assert v16.naver.clicks == (1, 0, 0)


@pytest.mark.parametrize("kind", ["test", "login"])
def test_naver_route_ignores_request_while_publish_lock_is_held(v16, monkeypatch, kind):
    bg = Mock()
    monkeypatch.setattr(v16.app, "bg", bg)
    before = v16.app.state.copy()

    with v16.app.publish_lock:
        assert v16.client.post(f"/naver/{kind}").status_code == 302
        assert v16.app.publish_lock.locked()

    bg.assert_not_called()
    assert v16.app.state == before
    assert_no_browser(v16)
    assert v16.naver.login_pages == 0


@pytest.mark.parametrize("kind", ["test", "login"])
@pytest.mark.parametrize("fails", [False, True], ids=["success", "exception"])
def test_naver_route_deduplicates_and_unlocks_for_retry(v16, monkeypatch, kind, fails):
    jobs = []
    monkeypatch.setattr(v16.app, "bg", lambda fn, *args: jobs.append((fn, args)))
    operation = "diagnose" if kind == "test" else "login"
    real_operation = getattr(v16.publisher, operation)
    call = Mock(wraps=real_operation)
    if fails:
        call.side_effect = RuntimeError("크롬 창이 닫혔습니다")
    monkeypatch.setattr(v16.publisher, operation, call)
    url = f"/naver/{kind}"
    other_url = "/naver/login" if kind == "test" else "/naver/test"
    v16.naver.logged_in = kind == "test"
    if kind == "login":
        log_in_during_wait(v16, monkeypatch)

    for path in (url, url, other_url):
        assert v16.client.post(path).status_code == 302
    [(job, args)] = jobs
    assert args == (kind,)
    assert v16.app.state["naver_busy"] is True
    assert v16.app.publish_lock.locked()

    job(*args)

    call.assert_called_once()
    assert v16.app.state["naver_busy"] is False
    assert not v16.app.publish_lock.locked()
    expected = "점검 완료" if kind == "test" else "네이버 로그인 완료 ✅"
    if fails:
        assert "크롬 창이 닫혔습니다" in v16.app.state["naver_msg"]
    else:
        assert v16.app.state["naver_msg"] == expected
        assert v16.naver.opened == 1
        assert v16.naver.login_pages == (1 if kind == "login" else 0)

    call.side_effect = None
    assert v16.client.post(url).status_code == 302
    assert len(jobs) == 2
    retry, retry_args = jobs[-1]
    retry(*retry_args)
    assert call.call_count == 2
    assert v16.app.state["naver_msg"] == expected
    assert v16.app.state["naver_busy"] is False
    assert not v16.app.publish_lock.locked()


def test_approval_waits_for_connection_test(v16, monkeypatch):
    post = v16.draft()
    v16.approval()
    jobs = []
    monkeypatch.setattr(v16.app, "bg", lambda fn, *args: jobs.append((fn, args)))
    assert v16.client.post("/naver/test").status_code == 302
    assert v16.approve(post)["status"] == "approved"
    [(diagnose, diag_args), (publish, publish_args)] = jobs
    finished = Event()
    errors = []

    def run_publish():
        try:
            publish(*publish_args)
        except Exception as exc:
            errors.append(exc)
        finally:
            finished.set()

    worker = Thread(target=run_publish, daemon=True)
    worker.start()
    try:
        assert not finished.wait(0.05)
        assert v16.naver.opened == 0
    finally:
        diagnose(*diag_args)
        worker.join(timeout=5)

    assert finished.is_set()
    assert errors == []
    assert v16.store.get(post["id"])["status"] == "saved"
    assert v16.naver.opened == 2
    assert v16.naver.clicks == (1, 0, 0)


def test_diagnose_explains_login_redirect_with_stale_cookie(v16, monkeypatch):
    naver = v16.naver
    naver.logged_in = True
    screenshot = Mock()
    monkeypatch.setattr(naver.page, "screenshot", screenshot, raising=False)

    def redirect_to_login(url, **kwargs):
        naver.goto("https://nid.naver.com/nidlogin.login", **kwargs)

    def editor_unavailable(page):
        raise RuntimeError("글쓰기 에디터를 찾지 못했어요.")

    monkeypatch.setattr(naver.page, "goto", redirect_to_login)
    monkeypatch.setattr(v16.publisher, "_editor", editor_unavailable)
    result = v16.publisher.diagnose(v16.app.DIAG_SHOT, log=Mock())

    assert result["editor"] is False
    assert result["login"] is False  # 검증 V8: 옛 쿠키만 남았으면 '네이버 로그인 ✅'가 아님
    screenshot.assert_not_called()
    assert "네이버 로그인이 필요합니다" in result["error"]


def test_connection_result_and_capture_use_sandbox(v16, monkeypatch):
    def screenshot(*, path):
        assert path == str(v16.app.DIAG_SHOT)
        v16.app.DIAG_SHOT.write_bytes(b"fake screenshot")

    monkeypatch.setattr(v16.naver.page, "screenshot", screenshot, raising=False)
    assert v16.client.post("/naver/test").status_code == 302
    settings = v16.client.get("/settings").get_data(as_text=True)
    assert 'src="/naver/shot?' in settings
    assert os.environ["ANTHROPIC_API_KEY"] not in settings
    shot = v16.client.get("/naver/shot")
    assert shot.status_code == 200
    assert shot.data == b"fake screenshot"
    shot.close()


def test_updater_removed(v16):
    assert v16.client.post("/update").status_code in (404, 405)
    assert find_spec("updater") is None
    assert "업데이트 설치" not in v16.client.get("/settings").get_data(as_text=True)


def test_dashboard_version_comes_from_config(v16, monkeypatch):
    config = v16.app.config
    assert config.VERSION == "1.6"
    assert f"버전 {config.VERSION}" in v16.client.get("/").get_data(as_text=True)
    monkeypatch.setattr(config, "VERSION", "test-version")
    assert "버전 test-version" in v16.client.get("/").get_data(as_text=True)


def test_settings_refreshes_only_while_naver_job_is_pending(v16, monkeypatch):
    refresh = re.compile(r"<script>[^<]*location\.reload\(\)[^<]*</script>")
    jobs = []
    monkeypatch.setattr(v16.app, "bg", lambda fn, *args: jobs.append((fn, args)))
    assert not refresh.search(v16.client.get("/settings").get_data(as_text=True))

    assert v16.client.post("/naver/test").status_code == 302
    pending = v16.client.get("/settings").get_data(as_text=True)
    assert "크롬 창을 여는 중" in pending
    assert refresh.search(pending)

    [(job, args)] = jobs
    job(*args)
    done = v16.client.get("/settings").get_data(as_text=True)
    assert "점검 완료" in done
    assert not refresh.search(done)


# ---- Codex 코드 검토 1회차(blog-writer-2) 지적 반영 (Claude 작성)
def test_login_button_relogs_when_cookie_stale(v16, monkeypatch):
    """쿠키는 남았지만 네이버가 로그인 화면으로 보내면 옛 쿠키를 지우고 새 로그인을 기다린다."""
    naver = v16.naver
    naver.logged_in = True
    real_goto = naver.page.goto
    cleared = []

    def goto(url, **kwargs):
        real_goto("https://nid.naver.com/nidlogin.login" if "postwrite" in url else url, **kwargs)

    monkeypatch.setattr(naver.page, "goto", goto)
    real_open = naver.open_browser

    def open_browser(p):
        ctx = real_open(p)
        def clear():
            cleared.append(1)
            naver.logged_in = False
        ctx.clear_cookies = clear
        return ctx

    monkeypatch.setattr(v16.publisher, "_browser", open_browser)

    def sleep(seconds):  # 로그인 화면이 열린 뒤 성화가 로그인했다고 흉내
        if seconds == 1 and cleared:
            naver.logged_in = True

    monkeypatch.setattr(v16.publisher.time, "sleep", sleep)
    assert v16.publisher.login(log=Mock()) is True
    assert cleared == [1]
    assert naver.login_pages >= 1


def test_route_releases_lock_when_job_cannot_start(v16, monkeypatch):
    def broken_bg(fn, *args):
        raise RuntimeError("스레드 시작 실패")

    monkeypatch.setattr(v16.app, "bg", broken_bg)
    assert v16.client.post("/naver/test").status_code == 302
    assert not v16.app.publish_lock.locked()
    assert v16.app.state["naver_busy"] is False
    assert "스레드 시작 실패" in v16.app.state["naver_msg"]


def test_failed_check_does_not_serve_previous_capture(v16, monkeypatch):
    v16.app.DIAG_SHOT.write_bytes(b"old screenshot")
    v16.naver.logged_in = False
    monkeypatch.setattr(v16.publisher.time, "sleep", lambda s: None)
    jobs = []
    monkeypatch.setattr(v16.app, "bg", lambda fn, *args: jobs.append((fn, args)))
    v16.client.post("/naver/test")
    [(job, args)] = jobs
    job(*args)
    assert not v16.app.DIAG_SHOT.exists()
    html = v16.client.get("/settings").get_data(as_text=True)
    assert "/naver/shot?" not in html
    assert "로그인이 되지 않았습니다" in html
    assert v16.client.get("/naver/shot").status_code == 404


def test_settings_shows_five_result_rows(v16, monkeypatch):
    monkeypatch.setattr(v16.naver.page, "screenshot", lambda **k: None, raising=False)
    v16.client.post("/naver/test")
    html = v16.client.get("/settings").get_data(as_text=True)
    for label in ("제목 입력칸", "본문 입력칸", "사진 버튼", "발행 버튼", "임시저장 버튼"):
        assert label in html
    assert "모두 정상입니다" in html


def test_browser_closed_during_check_is_reported_and_unlocked(v16, monkeypatch):
    def closed(page):
        raise RuntimeError("Target page, context or browser has been closed")

    monkeypatch.setattr(v16.publisher, "_editor", closed)
    shot = Mock()
    monkeypatch.setattr(v16.naver.page, "screenshot", shot, raising=False)
    v16.client.post("/naver/test")
    assert not v16.app.publish_lock.locked()
    html = v16.client.get("/settings").get_data(as_text=True)
    assert "has been closed" in html
    shot.assert_not_called()
    monkeypatch.setattr(v16.publisher, "_editor", lambda page: page)  # 크롬을 다시 열면 정상
    v16.client.post("/naver/test")  # 다시 누르면 다시 됨
    assert not v16.app.publish_lock.locked()
    html = v16.client.get("/settings").get_data(as_text=True)
    assert "모두 정상입니다" in html and "임시저장 버튼" in html


def test_import_failure_in_job_releases_lock(v16, monkeypatch):
    import builtins
    real_import = builtins.__import__

    def failing_import(name, *args, **kwargs):
        if name == "publisher":
            raise ImportError("publisher 불러오기 실패")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", failing_import)
    v16.client.post("/naver/test")
    assert not v16.app.publish_lock.locked()
    assert v16.app.state["naver_busy"] is False
    assert "publisher 불러오기 실패" in v16.app.state["naver_msg"]
    monkeypatch.setattr(builtins, "__import__", real_import)
    monkeypatch.setattr(v16.naver.page, "screenshot", lambda **k: None, raising=False)
    v16.client.post("/naver/test")
    assert v16.app.state["naver_msg"] == "점검 완료"


def test_no_capture_when_page_turns_to_login_during_check(v16, monkeypatch):
    naver = v16.naver
    shot = Mock()
    monkeypatch.setattr(naver.page, "screenshot", shot, raising=False)

    def finds_then_logged_out(selector, **kwargs):
        naver.page.url = "https://nid.naver.com/nidlogin.login"
        return SimpleNamespace(click=lambda: None)

    monkeypatch.setattr(naver.page, "wait_for_selector", finds_then_logged_out)
    result = v16.publisher.diagnose(v16.app.DIAG_SHOT, log=Mock())
    assert result["editor"] is True
    shot.assert_not_called()


# ---- 검증팀 blog-writer-2 보고 V8·관찰 1~4 반영 (Claude 작성)
def test_stale_cookie_check_shows_login_fail_in_settings(v16, monkeypatch):
    naver = v16.naver
    real_goto = naver.page.goto
    monkeypatch.setattr(naver.page, "goto",
                        lambda url, **k: real_goto("https://nid.naver.com/nidlogin.login" if "postwrite" in url else url, **k))
    v16.client.post("/naver/test")
    r = v16.app.state["naver_result"]
    assert r["login"] is False and r["editor"] is False
    html = v16.client.get("/settings").get_data(as_text=True)
    assert "<td>네이버 로그인</td><td>❌</td>" in html
    assert "점검 끝 — ❌ 항목이 있어요" in html          # 관찰 1: 실패면 '점검 완료'(초록)가 아님
    assert '<div class="warn">점검 끝' in html
    assert "아래 사진은" not in html                      # 관찰 2: 사진 없으면 사진 문장도 없음


def test_editor_missing_but_not_redirected_keeps_login_ok(v16, monkeypatch):
    def no_editor(page):
        raise RuntimeError("글쓰기 에디터를 찾지 못했습니다.")
    monkeypatch.setattr(v16.publisher, "_editor", no_editor)
    r = v16.publisher.diagnose(v16.app.DIAG_SHOT, log=Mock())
    assert r["login"] is True and r["editor"] is False


def test_disabled_button_looks_disabled_and_folder_note_is_safe(v16):
    html = v16.client.get("/settings").get_data(as_text=True)
    assert ".btn:disabled{opacity" in html                 # 관찰 3
    assert "최신 판" in html and "승인 없이는 올리지 않음" in html   # 관찰 4
    assert "새 zip을 이 폴더에 풀어 덮어쓰면 됩니다" not in html


def test_check_interrupted_after_some_items_is_not_green(v16, monkeypatch):
    """Codex 3회차: 몇 항목 ✅ 뒤 점검이 중단되면 '모두 정상'(초록)이 나오면 안 됨."""
    calls = []

    def first_then_closed(selector, **kwargs):
        calls.append(selector)
        if len(calls) > 1:
            raise RuntimeError("Target page, context or browser has been closed")
        return SimpleNamespace(click=lambda: None)

    monkeypatch.setattr(v16.naver.page, "wait_for_selector", first_then_closed)
    monkeypatch.setattr(v16.naver.page, "screenshot", lambda **k: None, raising=False)
    v16.client.post("/naver/test")
    items = v16.app.state["naver_result"]["items"]
    assert [i["ok"] for i in items] == [True]  # 첫 항목만 ✅로 기록된 뒤 중단
    html = v16.client.get("/settings").get_data(as_text=True)
    assert "모두 정상입니다" not in html
    assert "점검 끝 — ❌ 항목이 있어요" in html


def test_postwrite_url_case_does_not_flip_login(v16, monkeypatch):
    naver = v16.naver
    real_goto = naver.page.goto
    monkeypatch.setattr(naver.page, "goto",
                        lambda url, **k: real_goto(url.replace("postwrite", "PostWriteForm.naver"), **k))
    monkeypatch.setattr(v16.publisher, "_editor", lambda page: (_ for _ in ()).throw(RuntimeError("에디터 없음")))
    r = v16.publisher.diagnose(v16.app.DIAG_SHOT, log=Mock())
    assert r["login"] is True
