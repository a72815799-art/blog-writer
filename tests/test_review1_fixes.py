"""Codex 코드 검토 1회차에서 고친 것의 테스트 (Claude 작성, 2026-12-04)."""
import pytest

from test_ieum_workflow import assert_no_browser, assert_refused, write_record


@pytest.mark.parametrize("rows", [
    [(f"t{i}.md", "임시저장", "미완료") for i in range(3)],
    [(f"t{i}.md", "임시저장 취소", "완료") for i in range(3)],
])
def test_confirmed_count_needs_exact_values(sandbox, rows):
    write_record(sandbox, rows)
    assert sandbox.bridge.confirmed_count() == 0


def test_auto_publish_forbidden_wording_stays_draft(sandbox, monkeypatch):
    monkeypatch.setenv("AUTO_PUBLISH", "true")
    write_record(sandbox, [(f"t{i}.md", "임시저장", "완료") for i in range(3)])
    post = sandbox.draft()
    sandbox.approval(mode="자동 발행 금지")
    result = sandbox.approve(post, {"mode": "publish"})
    assert result["status"] == "saved"
    assert sandbox.naver.published == 0


def test_approval_mode_with_template_note_counts(sandbox, monkeypatch):
    monkeypatch.setenv("AUTO_PUBLISH", "true")
    write_record(sandbox, [(f"t{i}.md", "임시저장", "완료") for i in range(3)])
    post = sandbox.draft()
    sandbox.approval(mode="자동 발행(첫 3편은 임시저장만 가능)")
    result = sandbox.approve(post, {"mode": "publish"})
    assert result["status"] == "published"


def test_invalid_approval_time_refused(sandbox):
    post = sandbox.draft()
    sandbox.approval(when="2026-13-45 99:99")
    assert_refused(sandbox.approve(post), "성화 승인 시각")
    assert_no_browser(sandbox)


def test_unpushed_draft_cannot_be_approved(sandbox):
    sandbox.git.push_failures = 3
    post = sandbox.draft()
    assert post["ieum_sync"] == "실패"
    sandbox.approval()
    assert_refused(sandbox.approve(post), "아직 총괄에게 올라가지 않았어요")
    assert_no_browser(sandbox)


def test_publisher_default_mode_is_draft(sandbox, monkeypatch):
    monkeypatch.setenv("AUTO_PUBLISH", "true")
    write_record(sandbox, [(f"t{i}.md", "임시저장", "완료") for i in range(3)])
    post = sandbox.draft()
    sandbox.approval()
    post = sandbox.store.get(post["id"])
    post["dashboard_approved"] = "x"
    post["dashboard_approved_hash"] = sandbox.bridge.content_hash(post)
    sandbox.publisher.publish(post, log=lambda m: None)
    assert sandbox.naver.published == 0 and post["ieum_mode"] == "draft"


def test_git_exception_is_failure_not_crash(sandbox):
    def boom(args, cwd):
        raise TimeoutError("느림")
    sandbox.bridge.GIT_RUNNER = boom
    post = sandbox.draft()
    assert post["status"] == "draft" and post["ieum_sync"] == "실패"


def test_record_creates_header_and_one_line_title(sandbox):
    post = sandbox.draft()
    post["title"] = "줄\n바뀐 | 제목"
    sandbox.bridge.record(post, "draft", "", log=lambda m: None)
    lines = sandbox.record.read_text("utf-8").splitlines()
    assert lines[0].startswith("| 날짜 |") and lines[1].startswith("|---")
    assert lines[2].count("|") == 8 and "줄 바뀐 ／ 제목" in lines[2]


def test_secret_like_text_is_not_pushed(sandbox):
    sandbox.article["body"] += "\n\nANTHROPIC_API_KEY=sk-ant-FAKEFAKEFAKEFAKE"
    post = sandbox.draft()
    assert post["ieum_sync"] == "실패"
    assert not any(args[0] == "push" for args, _ in sandbox.git.calls)
    assert all("FAKEFAKE" not in line for line in post["log"])


def test_edit_blocked_while_publishing(sandbox):
    post = sandbox.draft()
    post = sandbox.store.get(post["id"])
    post["status"] = "publishing"
    sandbox.store.save(post)
    path = f"/post/{post['id']}"
    sandbox.client.post(path + "/save", data={"title": "새 제목", "body": "새 본문", "tags": ""})
    sandbox.client.post(path + "/revise", data={"instruction": "짧게"})
    sandbox.client.post(path + "/retry")
    after = sandbox.store.get(post["id"])
    assert after["title"] == post["title"] and after["body"] == post["body"]
    assert after["status"] == "publishing"


def test_revise_after_saved_returns_to_draft_and_reexports(sandbox):
    post = sandbox.draft()
    sandbox.approval()
    assert sandbox.approve(post)["status"] == "saved"
    sandbox.clock.now = "2026-12-04 10:05"
    sandbox.app.job_revise(post["id"], "조금 더 쉽게")
    after = sandbox.store.get(post["id"])
    assert after["status"] == "draft" and after["ieum_exported_at"] == "2026-12-04 10:05"
