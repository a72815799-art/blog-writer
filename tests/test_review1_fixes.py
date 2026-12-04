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


# ---- Codex 코드 검토 2회차에서 고친 것 (Claude 작성)
def test_topic_status_must_be_exactly_ready(sandbox):
    sandbox.topic(status="투입 취소")
    assert sandbox.bridge.list_new_topics() == []


def test_future_approval_time_refused(sandbox):
    post = sandbox.draft()
    sandbox.approval(when="2099-01-01 10:00")
    assert_refused(sandbox.approve(post), "미래")
    assert_no_browser(sandbox)


def test_unclosed_placeholder_refused(sandbox):
    sandbox.article["body"] += "\n\n[직접 경험 추가 닫는 괄호가 빠짐"
    post = sandbox.draft()
    sandbox.approval()
    assert_refused(sandbox.approve(post), "직접 경험 추가")
    assert_no_browser(sandbox)


def test_example_table_after_record_not_counted(sandbox):
    write_record(sandbox, [("t0.md", "임시저장", "완료")])
    with open(sandbox.record, "a", encoding="utf-8") as f:
        f.write("\n예시:\n| 날짜 | 제목 | 글감 파일 | 방식 | 링크 | 성화 확인 완료 | 반응 |\n"
                "| d | t | e1.md | 임시저장 |  | 완료 |  |\n| d | t | e2.md | 임시저장 |  | 완료 |  |\n")
    assert sandbox.bridge.confirmed_count() == 1


def test_sk_proj_key_not_pushed(sandbox):
    sandbox.article["body"] += "\n\n참고 sk-proj-ABCDEFGHIJKLMNOP"
    post = sandbox.draft()
    assert post["ieum_sync"] == "실패"


# ---- Codex 코드 검토 3회차에서 고친 것 (Claude 작성)
def test_code_block_example_table_not_counted(sandbox):
    sandbox.record.write_text(
        "예시:\n```\n| 날짜 | 제목 | 글감 파일 | 방식 | 링크 | 성화 확인 완료 | 반응 |\n|---|---|---|---|---|---|---|\n"
        + "".join(f"| d | t | e{i}.md | 임시저장 |  | 완료 |  |\n" for i in range(3)) + "```\n", encoding="utf-8")
    assert sandbox.bridge.confirmed_count() == 0


def test_auto_publish_with_other_note_is_not_auto(sandbox, monkeypatch):
    monkeypatch.setenv("AUTO_PUBLISH", "true")
    write_record(sandbox, [(f"t{i}.md", "임시저장", "완료") for i in range(3)])
    post = sandbox.draft()
    sandbox.approval(mode="자동 발행(금지)")
    assert sandbox.approve(post, {"mode": "publish"})["status"] == "saved"
    assert sandbox.naver.published == 0


@pytest.mark.parametrize("when", ["2026-12-04 10:01 취소", "2026-12-04 10:01 (성화 말: \"발행 승인\")"])
def test_approval_time_whole_field(sandbox, when):
    post = sandbox.draft()
    sandbox.approval(when=when)
    result = sandbox.approve(post)
    assert result["status"] == ("draft" if "취소" in when else "saved")


def test_record_row_inserted_inside_table(sandbox):
    write_record(sandbox, [("t0.md", "임시저장", "완료")])
    with open(sandbox.record, "a", encoding="utf-8") as f:
        f.write("\n표 아래 설명 문단.\n")
    post = sandbox.draft()
    sandbox.bridge.record(post, "draft", "", log=lambda m: None)
    lines = sandbox.record.read_text("utf-8").splitlines()
    assert lines[3].startswith("| ") and "paper-map.md" in lines[3]
    assert lines[-1] == "표 아래 설명 문단."


def test_reverted_content_not_uploaded_again(sandbox):
    post = sandbox.draft()
    first = sandbox.store.get(post["id"])
    first["ieum_uploaded_hashes"] = [sandbox.bridge.content_hash(first)]
    first["ieum_uploaded_hash"] = "다른지문"
    sandbox.store.save(first)
    sandbox.approval()
    assert_refused(sandbox.approve(first), "이미 네이버에 올렸어요")
    assert_no_browser(sandbox)


def test_configured_key_value_not_pushed(sandbox, monkeypatch):
    monkeypatch.setenv("NAVER_CLIENT_SECRET", "plainsecretvalue123")
    sandbox.article["body"] += "\n\n메모 plainsecretvalue123"
    post = sandbox.draft()
    assert post["ieum_sync"] == "실패"
    assert all("plainsecretvalue123" not in line for line in post["log"])


# ---- Codex 코드 검토 4회차에서 고친 것 (Claude 작성)
def test_example_block_in_approval_file_ignored(sandbox):
    post = sandbox.draft()
    (sandbox.blog / "승인" / "paper-map.md").write_text(
        "- 글: 이음랩/블로그/초안/paper-map.md\n- 상태: 대기\n- 성화 승인 시각: 2026-12-04 10:01\n- 발행 방식: 임시저장\n"
        "예시:\n~~~\n- 상태: 승인\n~~~\n<!-- - 상태: 승인 -->\n", encoding="utf-8")
    assert_refused(sandbox.approve(post), "상태")
    assert_no_browser(sandbox)


def test_tilde_or_comment_example_table_and_case_duplicates(sandbox):
    sandbox.record.write_text(
        "~~~\n| 날짜 | 제목 | 글감 파일 | 방식 | 링크 | 성화 확인 완료 | 반응 |\n|---|---|---|---|---|---|---|\n"
        + "".join(f"| d | t | x{i}.md | 임시저장 |  | 완료 |  |\n" for i in range(3)) + "~~~\n"
        "| 날짜 | 제목 | 글감 파일 | 방식 | 링크 | 성화 확인 완료 | 반응 |\n|---|---|---|---|---|---|---|\n"
        "| d | t | a.md | 임시저장 |  | 완료 |  |\n| d | t | A.md | 임시저장 |  | 완료 |  |\n"
        "| d | t | b.md | 임시저장 |  | 완료 |  |\n", encoding="utf-8")
    assert sandbox.bridge.confirmed_count() == 2


@pytest.mark.parametrize("where", ["draft", "memo"])
def test_login_cookie_not_pushed(sandbox, where):
    if where == "draft":
        sandbox.article["body"] += "\n\nNID_AUT=fakecookievalue"
    else:
        sandbox.memo.write_text(sandbox.memo.read_text("utf-8") + "\nNID_SES: fakecookievalue\n", encoding="utf-8")
    post = sandbox.draft()
    assert post["status"] == "draft" and post["ieum_sync"] == "실패"
    assert not any(args[0] in ("commit", "push") for args, _ in sandbox.git.calls)
    assert all("fakecookievalue" not in line for line in post["log"])


# ---- 검증팀 1차 관찰 O1·O2 (Claude 작성)
def test_existing_memo_line_from_other_team_does_not_block(sandbox):
    old = sandbox.memo.read_text("utf-8") + "\nANTHROPIC_API_KEY = (설정 화면에서 넣으세요)\n"
    sandbox.memo.write_text(old, encoding="utf-8")
    rel = "전달메모/총괄.md"
    real = sandbox.bridge.GIT_RUNNER
    def git(args, cwd):
        if args[:1] == ["show"] and args[1] == f"@{{u}}:{rel}":
            return 0, old  # 이미 올라가 있는 남의 줄
        return real(args, cwd)
    sandbox.bridge.GIT_RUNNER = git
    post = sandbox.draft()
    assert post["ieum_sync"] == "완료"


def test_indented_sub_items_kept_in_prompt(sandbox):
    sandbox.topic(fields="- 독자: 색종이 초보자\n- 꼭 들어갈 내용:\n  - 1단계: 반으로 접기\n  - 2단계: 모서리 접기\n- 넣지 말 것: 실제 내담자 이야기")
    t = sandbox.bridge.parse_topic(sandbox.blog / "글감" / "paper-map.md")
    assert "1단계: 반으로 접기" in t["must"] and "2단계: 모서리 접기" in t["must"]
    assert t["avoid"] == "실제 내담자 이야기"


# ---- Codex 5회차(검증팀 관찰 수정분) 지적 반영 (Claude 작성)
def _remote_memo(sandbox, text):
    real = sandbox.bridge.GIT_RUNNER
    def git(args, cwd):
        if args[:1] == ["show"] and args[1] == "@{u}:전달메모/총괄.md":
            return 0, text
        return real(args, cwd)
    sandbox.bridge.GIT_RUNNER = git


def test_unpushed_local_secret_line_still_blocked(sandbox):
    remote = sandbox.memo.read_text("utf-8")
    sandbox.memo.write_text(remote + "\nNID_AUT=fakecookievalue\n", encoding="utf-8")  # 로컬에만 있음
    _remote_memo(sandbox, remote)
    post = sandbox.draft()
    assert post["ieum_sync"] == "실패"
    assert not any(args[0] == "push" for args, _ in sandbox.git.calls)


def test_duplicate_of_existing_secret_line_blocked(sandbox):
    line = "NID_SES=fakecookievalue"
    remote = sandbox.memo.read_text("utf-8") + "\n" + line + "\n"
    sandbox.memo.write_text(remote + line + "\n", encoding="utf-8")
    _remote_memo(sandbox, remote)
    post = sandbox.draft()
    assert post["ieum_sync"] == "실패"


def test_indented_top_level_fields_still_read(sandbox):
    sandbox.topic(status="투입", fields="  - 독자: 색종이 초보자\n  - 넣지 말 것: 실제 내담자 이야기")
    p = sandbox.blog / "글감" / "paper-map.md"
    p.write_text(p.read_text("utf-8").replace("- 상태: 투입", "  - 상태: 투입"), encoding="utf-8")
    t = sandbox.bridge.parse_topic(p)
    assert t["status"] == "투입" and t["avoid"] == "실제 내담자 이야기" and t["reader"] == "색종이 초보자"


def test_indented_approval_file_read(sandbox):
    post = sandbox.draft()
    (sandbox.blog / "승인" / "paper-map.md").write_text(
        " - 글: 이음랩/블로그/초안/paper-map.md\n - 상태: 승인\n - 성화 승인 시각: 2026-12-04 10:01\n - 발행 방식: 임시저장\n",
        encoding="utf-8")
    assert sandbox.approve(post)["status"] == "saved"


# ---- Codex 6회차 지적 반영 (Claude 작성)
def test_mixed_one_space_indent_fields(sandbox):
    post = sandbox.draft()
    (sandbox.blog / "승인" / "paper-map.md").write_text(
        "- 글: 이음랩/블로그/초안/paper-map.md\n - 상태: 승인\n- 성화 승인 시각: 2026-12-04 10:01\n - 발행 방식: 임시저장\n",
        encoding="utf-8")
    assert sandbox.approve(post)["status"] == "saved"


def test_unpushed_commit_checked_with_real_git(tmp_path, monkeypatch):
    import subprocess, ieum_bridge as b
    def g(*a, cwd):
        subprocess.run(["git", *a], cwd=cwd, check=True, capture_output=True)
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    g("init", "-q", "--bare", str(remote), cwd=tmp_path)
    g("clone", "-q", str(remote), str(work), cwd=tmp_path)
    for k, v in (("user.email", "t@example.invalid"), ("user.name", "t")):
        g("config", k, v, cwd=work)
    memo = work / "전달메모" / "총괄.md"
    memo.parent.mkdir()
    memo.write_text("# 메모\n---\n", encoding="utf-8")
    g("add", "-A", cwd=work); g("commit", "-qm", "init", cwd=work); g("push", "-q", "-u", "origin", "HEAD", cwd=work)
    memo.write_text("# 메모\n---\nNID_AUT=fakecookievalue\n", encoding="utf-8")
    g("commit", "-qam", "로컬에만", cwd=work)  # HEAD에는 있고 원격에는 없음
    monkeypatch.setenv("IEUM_SETTINGS_DIR", str(work))
    monkeypatch.setattr(b, "GIT_RUNNER", b._default_git)
    assert "NID_AUT=fakecookievalue" in b.new_lines(memo)
    assert b.commit_push([memo], "x", log=lambda m: None) is False
