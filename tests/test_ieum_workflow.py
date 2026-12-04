import re
import subprocess
from pathlib import Path

import pytest


def assert_no_browser(sandbox):
    assert sandbox.naver.opened == 0
    assert sandbox.naver.clicks == (0, 0, 0)
    assert not sandbox.record.exists()


def assert_refused(post, reason):
    assert post["status"] == "draft"
    assert not post["dashboard_approved"]
    assert not post["dashboard_approved_hash"]
    assert any("[승인 거부]" in line and reason in line for line in post["log"])


def set_dashboard_approval(sandbox, post):
    post["status"] = "approved"
    post["dashboard_approved"] = sandbox.clock.now
    post["dashboard_approved_hash"] = sandbox.bridge.content_hash(post)
    sandbox.store.save(post)


def write_record(sandbox, rows):
    sandbox.record.write_text(
        "| 날짜 | 제목 | 글감 파일 | 방식 | 링크 | 성화 확인 완료 | 반응 |\n"
        "| --- | --- | --- | --- | --- | --- | --- |\n"
        + "".join(f"| 2026-12-03 | 가상 지도 | {name} | {mode} |  | {mark} |  |\n"
                  for name, mode, mark in rows),
        encoding="utf-8",
    )


def test_ingest_button_exports_draft_and_prepends_memo(sandbox):
    homepage = sandbox.client.get("/").get_data(as_text=True)
    assert 'action="/ieum/ingest"' in homepage
    post = sandbox.draft()
    homepage = sandbox.client.get("/").get_data(as_text=True)
    assert "검토 대기" in homepage
    assert f'/post/{post["id"]}' in homepage
    assert sandbox.draft_md.is_file()
    memo = sandbox.memo.read_text(encoding="utf-8")
    assert memo.count("초안/paper-map.md") == 1
    assert memo.index("초안/paper-map.md") < memo.index("기존 메모")
    paths = ["이음랩/블로그/초안/paper-map.md", "전달메모/총괄.md"]
    assert [args[2:] for args, _ in sandbox.git.calls if args[0] == "add"] == [paths]
    assert [args[-3:] for args, _ in sandbox.git.calls if args[0] == "commit"] == [["--", *paths]]
    assert all(cwd == sandbox.settings for _, cwd in sandbox.git.calls)


def test_ingest_reads_ready_and_skips_waiting(sandbox):
    waiting = sandbox.topic("waiting", status="대기")
    before = waiting.read_bytes()
    ready = sandbox.topic()
    parsed = sandbox.bridge.parse_topic(ready)
    assert parsed["title"] == sandbox.article["title"]
    assert parsed["reader"] == "색종이 초보자"
    assert {item["file"] for item in sandbox.bridge.list_new_topics()} == {ready.name}
    assert sandbox.client.post("/ieum/ingest").status_code == 302
    assert [post["ieum_topic"] for post in sandbox.store.all_posts()] == ["paper-map"]
    assert waiting.read_bytes() == before
    assert not (sandbox.blog / "초안" / waiting.name).exists()


def test_two_ingest_posts_generate_once(sandbox):
    sandbox.draft()
    assert sandbox.client.post("/ieum/ingest").status_code == 302
    assert len(sandbox.store.all_posts()) == 1
    assert len(sandbox.ai_calls) == 2  # 한 편당 조사와 본문 작성
    assert sandbox.memo.read_text(encoding="utf-8").count("초안/paper-map.md") == 1


def test_draft_markdown_required_sections(sandbox):
    post = sandbox.draft(placeholder=True)
    content = sandbox.draft_md.read_text(encoding="utf-8")
    assert content.splitlines()[:7] == [
        f'# {post["title"]}', "- 글감: paper-map.md", "- 상태: 초안",
        f"- 작성: {sandbox.writer.CLAUDE_MODEL} · {sandbox.clock.now}",
        "- 태그: #색종이지도 #종이마을", "## 본문", "## 지도 준비 🧭",
    ]
    body, rest = content.split("## 본문\n", 1)[1].split("\n## 직접 경험 채울 곳\n")
    assert body == post["body"]
    slots, sources = rest.split("## 출처\n")
    assert re.fullmatch(r"- \d+번째 문단: \[직접 경험 추가: 지도 접기\]\n", slots)
    assert sources.splitlines() == ["- https://example.invalid/source"]


def test_publisher_refuses_missing_approval_file(sandbox):
    post = sandbox.draft()
    set_dashboard_approval(sandbox, post)
    with pytest.raises(sandbox.bridge.Refused, match=r"\[승인 거부\].*총괄 승인 파일이 아직 없어요"):
        sandbox.publisher.publish(post, mode="publish", log=lambda message: None)
    assert_no_browser(sandbox)


def test_dashboard_approval_alone_is_refused(sandbox):
    result = sandbox.approve(sandbox.draft())
    assert_refused(result, "총괄 승인 파일이 아직 없어요")
    page = sandbox.client.get(f'/post/{result["id"]}').get_data(as_text=True)
    assert "총괄 승인 파일이 아직 없어요" in page
    assert_no_browser(sandbox)


def test_approval_file_alone_and_unapproved_job_do_not_open_browser(sandbox):
    post = sandbox.draft()
    sandbox.approval()
    sandbox.app.job_publish(post["id"], "publish")
    assert sandbox.store.get(post["id"]) == post
    with pytest.raises(sandbox.bridge.Refused, match=r"\[승인 거부\].*대시보드 승인"):
        sandbox.publisher.publish(post, mode="publish", log=lambda message: None)
    assert_no_browser(sandbox)
    assert all(p["status"] != "published" for p in sandbox.store.all_posts())


def test_forged_approved_status_is_refused(sandbox):
    post = sandbox.draft()
    sandbox.approval()
    post["status"] = "approved"
    sandbox.store.save(post)
    sandbox.app.job_publish(post["id"], "publish")
    assert_refused(sandbox.store.get(post["id"]), "대시보드 승인")
    assert_no_browser(sandbox)


def test_two_approvals_save_once_and_add_one_record(sandbox):
    write_record(sandbox, [])
    before = sandbox.record.read_text(encoding="utf-8").splitlines()
    post = sandbox.draft()
    sandbox.approval()
    result = sandbox.approve(post)
    assert result["status"] == "saved"
    assert result["ieum_mode"] == "draft"
    assert result["ieum_record_sync"] == "완료"
    assert not result["dashboard_approved"] and not result["dashboard_approved_hash"]
    assert sandbox.naver.opened == 1
    assert sandbox.naver.clicks == (1, 0, 0)
    lines = sandbox.record.read_text(encoding="utf-8").splitlines()
    assert lines[:-1] == before
    cells = [cell.strip() for cell in lines[-1].strip("|").split("|")]
    assert cells == [sandbox.bridge.today(), post["title"].replace("|", "／"),
                     "paper-map.md", "임시저장", "", "", ""]


def test_placeholder_blocks_approval_form_and_publisher(sandbox):
    post = sandbox.draft(placeholder=True)
    sandbox.approval()
    page = sandbox.client.get(f'/post/{post["id"]}').get_data(as_text=True)
    assert re.search(r"<button[^>]+disabled[^>]*>승인</button>", page)
    assert sandbox.approve(post) == post
    set_dashboard_approval(sandbox, post)
    with pytest.raises(RuntimeError, match=r"본문에 '\[직접 경험 추가"):
        sandbox.publisher.publish(post, mode="publish", log=lambda message: None)
    assert_no_browser(sandbox)


def test_long_markdown_preserved_in_export_dashboard_and_naver(sandbox):
    post = sandbox.draft()
    page = sandbox.client.get(f'/post/{post["id"]}').get_data(as_text=True)
    assert len(post["body"]) > 2500
    assert post["body"] + "\n## 직접 경험 채울 곳" in sandbox.draft_md.read_text(encoding="utf-8")
    assert post["title"] in page
    assert 'name="mode" value="draft" checked' in page
    sandbox.approval()
    assert sandbox.approve(post)["status"] == "saved"
    assert sandbox.naver.titles == [post["title"]]
    pasted, = sandbox.naver.html
    for fragment in ("<h2>지도 준비 🧭</h2>", "<strong>가상의 종이 마을</strong>",
                     "<ul>", "<table>", "별 ⭐", 'href="https://example.invalid/map"',
                     "40번째 지도 조각"):
        assert fragment in page
        assert fragment in pasted


def test_push_retries_preserve_local_draft(sandbox):
    sandbox.git.push_failures = 3
    post = sandbox.draft()
    assert (sandbox.data / "posts" / f'{post["id"]}.json').is_file()
    assert post["ieum_sync"] == "실패"
    assert sum(args[0] == "push" for args, _ in sandbox.git.calls) == 3
    assert sum("올리기 실패, 다시 시도" in line for line in post["log"]) == 3
    page = sandbox.client.get(f'/post/{post["id"]}').get_data(as_text=True)
    assert "검토 대기" in page and "올리기 실패" in page


def test_sync_retries_only_push_without_ai_or_duplicate_memo(sandbox):
    sandbox.git.push_failures = 3
    post = sandbox.draft()
    memo = sandbox.memo.read_bytes()
    exported = sandbox.draft_md.read_bytes()
    prompts = sandbox.ai_calls[:]
    sandbox.git.calls.clear()
    result = sandbox.bridge.sync(log=lambda message: None)
    assert sandbox.ai_calls == prompts
    assert sandbox.memo.read_bytes() == memo
    assert sandbox.draft_md.read_bytes() == exported
    # 테스트 수정(Claude, 12/04): sync가 바뀐 것 확인용 add·diff를 부르는 것은 괜찮고, 새 커밋 없이 push만 다시 하면 된다.
    verbs = [args[0] for args, _ in sandbox.git.calls]
    assert result is True and verbs[-1] == "push"  # 가짜 git의 diff는 늘 "바뀜"이라 commit 호출 여부는 보지 않음
    assert sandbox.store.get(post["id"])["ieum_sync"] == "완료"


def test_reader_and_prohibitions_reach_writer_prompt(sandbox):
    post = sandbox.draft()
    prompt = sandbox.ai_calls[-1]
    assert "절대 넣지 말 것(금지): 실제 내담자 이야기" in prompt
    assert "실제 사람(내담자·상담 사례·실명)은 쓰지 않는다" in prompt
    assert "색종이 초보자. 블로그 기본 콘셉트보다 이 독자를 우선" in prompt
    assert "실제 내담자 이야기" not in post["body"]


def test_direct_dashboard_topic_cannot_be_uploaded(sandbox):
    assert sandbox.client.post("/generate", data={"topic": "가상의 종이 지도"}).status_code == 302
    post, = sandbox.store.all_posts()
    assert post["status"] == "draft"
    assert_refused(sandbox.approve(post), "콘텐츠팀 글감에서 온 글이 아니라")
    assert_no_browser(sandbox)


def test_missing_key_shows_existing_guidance_and_preserves_topic(sandbox, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    topic = sandbox.topic()
    before = topic.read_bytes()
    settings = sandbox.client.get("/", follow_redirects=True)
    assert settings.request.path == "/settings"
    assert "Claude API 키 넣기" in settings.get_data(as_text=True)
    assert sandbox.client.post("/ieum/ingest").status_code == 302
    assert topic.read_bytes() == before
    post, = sandbox.store.all_posts()
    assert post["status"] == "failed"
    page = sandbox.client.get(f'/post/{post["id"]}').get_data(as_text=True)
    assert "[⚙ 설정]에서 키" in page
    assert sandbox.ai_calls == []
    assert not sandbox.draft_md.exists()


def test_no_tracked_private_paths_or_credentials_in_generated_files(sandbox, monkeypatch):
    # Read the Git index names only. Never open the real .env or data paths.
    root = Path(__file__).resolve().parents[1]
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root).split(b"\0")
    forbidden = [
        name for name in tracked
        if name.lower().startswith(b"data/")
        or (name.lower().startswith(b".env") and name.lower() != b".env.example")
        or b"browser_profile/" in name.lower()
    ]
    assert not forbidden, "Git 인덱스에 비공개 설정 또는 브라우저 프로필 경로가 있습니다."

    sentinels = {
        "ANTHROPIC_API_KEY": "sk-test-anthropic-marker",
        "OPENAI_API_KEY": "sk-test-openai-marker",
        "NAVER_CLIENT_ID": "test-naver-id-marker",
        "NAVER_CLIENT_SECRET": "test-naver-secret-marker",
    }
    for name, value in sentinels.items():
        monkeypatch.setenv(name, value)
    post = sandbox.draft()
    sandbox.approval()
    assert sandbox.approve(post)["status"] == "saved"
    for path in sandbox.settings.rglob("*.md"):
        content = path.read_text(encoding="utf-8")
        assert all(value not in content for value in sentinels.values()), path.name
        assert "NID_AUT" not in content and "NID_SES" not in content, path.name


@pytest.mark.parametrize(("approval", "reason"), [
    pytest.param({"status": "대기"}, "상태가 '승인'이 아니에요", id="waiting-status"),
    pytest.param({"target": "이음랩/블로그/초안/other.md"}, "가리키는 글이 이 글이 아니에요", id="other-target"),
    pytest.param({"when": "2026-12-04 09:59"}, "마지막 초안보다 앞서요", id="stale-time"),
])
def test_invalid_approval_fields_are_refused(sandbox, approval, reason):
    post = sandbox.draft()
    sandbox.approval(**approval)
    assert_refused(sandbox.approve(post), reason)
    assert_no_browser(sandbox)


def test_same_title_neighbor_approval_cannot_be_reused(sandbox):
    post = sandbox.draft()
    sandbox.topic("other")
    sandbox.approval("other")
    assert_refused(sandbox.approve(post), "총괄 승인 파일이 아직 없어요")
    assert_no_browser(sandbox)


def test_saving_after_approval_invalidates_both_signals(sandbox, monkeypatch):
    # 테스트 수정(Claude, 12/04, Codex 코드 검토 1회차 5번): 승인·발행 대기 중에는 편집을 막는다.
    # 그래서 '대기 중 편집'은 거부되고, 임시저장 뒤 고치면 두 승인을 새로 받아야 한다.
    post = sandbox.draft()
    sandbox.approval()
    queued = []
    with monkeypatch.context() as patch:
        patch.setattr(sandbox.app, "bg", lambda fn, *args: queued.append((fn, args)))
        approved = sandbox.approve(post)
    assert approved["status"] == "approved" and approved["dashboard_approved_hash"]
    sandbox.clock.now = "2026-12-04 10:02"
    body = post["body"] + "\n\n수정한 가상 지도 메모."
    path = f'/post/{post["id"]}'
    form = {"title": post["title"], "body": body, "tags": ", ".join(post["tags"])}
    assert sandbox.client.post(path + "/save", data=form).status_code == 302
    blocked = sandbox.store.get(post["id"])
    assert blocked["status"] == "approved" and blocked["body"] == post["body"]
    (job, args), = queued
    job(*args)
    saved = sandbox.store.get(post["id"])
    assert saved["status"] == "saved" and sandbox.naver.opened == 1
    sandbox.clock.now = "2026-12-04 10:03"
    assert sandbox.client.post(path + "/save", data=form).status_code == 302
    edited = sandbox.store.get(post["id"])
    assert edited["status"] == "draft" and not edited["dashboard_approved"]
    assert edited["ieum_export_hash"] != approved["ieum_export_hash"]
    assert body in sandbox.draft_md.read_text(encoding="utf-8")
    assert_refused(sandbox.approve(edited), "마지막 초안보다 앞서요")
    assert sandbox.naver.opened == 1


def test_pull_failure_refuses_even_with_both_approvals(sandbox):
    post = sandbox.draft()
    sandbox.approval()
    sandbox.git.pull_fails = True
    assert_refused(sandbox.approve(post), "최신 내용을 못 받아")
    assert_no_browser(sandbox)


def test_missing_save_button_marks_failure_and_does_not_record(sandbox):
    post = sandbox.draft()
    sandbox.approval()
    sandbox.naver.save_available = False
    result = sandbox.approve(post)
    assert sandbox.naver.opened == 1
    assert sandbox.naver.clicks == (0, 0, 0)
    assert not sandbox.record.exists()
    assert not result.get("ieum_uploaded_hash")
    assert any("임시저장 버튼을 찾지 못했어요" in line for line in result["log"])
    assert result["status"] == "failed"


def test_processed_topic_skipped_and_blank_fields_omitted(sandbox):
    sandbox.topic("processed", status="처리함")
    sandbox.topic(fields="- 독자:\n- 핵심 메시지:\n- 꼭 들어갈 내용:\n"
                         "- 넣지 말 것:\n- 참고 링크:\n- 성화 경험 메모:")
    assert sandbox.client.post("/ieum/ingest").status_code == 302
    post, = sandbox.store.all_posts()
    assert post["ieum_topic"] == "paper-map"
    assert post["topic"] == sandbox.article["title"]
    prompt = sandbox.ai_calls[-1]
    for unused in ("이 글의 독자:", "핵심 메시지:", "꼭 들어갈 내용:", "금지):",
                   "참고 링크:", "글쓴이 경험 메모"):
        assert unused not in prompt
    assert "실제 사람(내담자·상담 사례·실명)은 쓰지 않는다" in prompt
    assert not (sandbox.blog / "초안" / "processed.md").exists()


def test_same_content_cannot_be_uploaded_twice(sandbox):
    post = sandbox.draft()
    sandbox.approval()
    assert sandbox.approve(post)["status"] == "saved"
    record = sandbox.record.read_bytes()
    assert_refused(sandbox.approve(post), "같은 내용")
    assert sandbox.naver.opened == 1
    assert sandbox.naver.clicks == (1, 0, 0)
    assert sandbox.record.read_bytes() == record


@pytest.mark.parametrize("mode", [None, "unexpected"], ids=["missing", "invalid"])
def test_missing_or_invalid_mode_defaults_to_draft(sandbox, monkeypatch, mode):
    monkeypatch.setenv("AUTO_PUBLISH", "true")
    write_record(sandbox, [(f"{n}.md", "임시저장", "완료") for n in range(3)])
    post = sandbox.draft()
    sandbox.approval()
    response = sandbox.approve(post, data={} if mode is None else {"mode": mode})
    assert response["status"] == "saved"
    assert sandbox.naver.clicks == (1, 0, 0)


@pytest.mark.parametrize(("rows", "count"), [
    pytest.param([], 0, id="zero"),
    pytest.param([("one.md", "임시저장", "완료"), ("two.md", "임시저장", "✅")], 2, id="two"),
    pytest.param([("one.md", "임시저장", "완료"), ("two.md", "임시저장", "✅"),
                  ("three.md", "임시저장", "확인함")], 3, id="three"),
    pytest.param([("one.md", "임시저장", "완료"), ("two.md", "임시저장", "완료"),
                  ("one.md", "임시저장", "확인함"), ("three.md", "발행", "완료"),
                  ("four.md", "임시저장", ""), ("", "임시저장", "✅")], 2,
                 id="duplicates-published-and-blanks"),
])
def test_auto_publish_requires_three_distinct_confirmed_drafts(sandbox, monkeypatch, rows, count):
    post = sandbox.draft()
    sandbox.approval()
    monkeypatch.setenv("AUTO_PUBLISH", "true")
    write_record(sandbox, rows)
    assert sandbox.bridge.confirmed_count() == count
    result = sandbox.approve(post, data={"mode": "publish"})
    assert sandbox.naver.opened == 1
    if count == 3:
        assert result["status"] == "published"
        assert result["url"] == sandbox.naver.url
        assert sandbox.naver.clicks == (0, 1, 1)
        assert f"| 발행 | {sandbox.naver.url} |" in sandbox.record.read_text(encoding="utf-8")
    else:
        assert result["status"] == "saved"
        assert sandbox.naver.clicks == (1, 0, 0)
        assert any(f"성화 확인 완료가 {count}편뿐이라(3편 필요)" in line for line in result["log"])


@pytest.mark.parametrize(("enabled", "method", "reason"), [
    pytest.param("true", "임시저장", "승인 파일의 발행 방식이 '임시저장'", id="approval-draft"),
    pytest.param("false", "자동 발행", "자동 발행 설정(AUTO_PUBLISH)이 꺼져", id="setting-off"),
])
def test_approval_method_and_setting_can_force_draft(sandbox, monkeypatch, enabled, method, reason):
    monkeypatch.setenv("AUTO_PUBLISH", enabled)
    write_record(sandbox, [(f"{n}.md", "임시저장", "완료") for n in range(3)])
    post = sandbox.draft()
    sandbox.approval(mode=method)
    result = sandbox.approve(post, data={"mode": "publish"})
    assert result["status"] == "saved"
    assert any(reason in line for line in result["log"])
    assert sandbox.naver.clicks == (1, 0, 0)


def test_two_approval_posts_while_queued_schedule_one_upload(sandbox, monkeypatch):
    post = sandbox.draft()
    sandbox.approval()
    jobs = []
    monkeypatch.setattr(sandbox.app, "bg", lambda fn, *args: jobs.append((fn, args)))
    assert sandbox.approve(post)["status"] == "approved"
    assert sandbox.approve(post)["status"] == "approved"
    (job, args), = jobs
    assert_no_browser(sandbox)
    job(*args)
    job(*args)
    assert sandbox.store.get(post["id"])["status"] == "saved"
    assert sandbox.naver.opened == 1
    assert sandbox.naver.clicks == (1, 0, 0)


def test_approval_timestamp_must_be_strictly_after_export(sandbox):
    post = sandbox.draft()
    sandbox.approval(when=post["ieum_exported_at"])
    result = sandbox.approve(post)
    assert_no_browser(sandbox)
    assert result["status"] == "draft"
    assert any("[승인 거부]" in line for line in result["log"])


def test_approval_target_must_be_exact_draft_path(sandbox):
    post = sandbox.draft()
    sandbox.approval(target="이음랩/블로그/초안/paper-map.md.bak")
    assert_refused(sandbox.approve(post), "가리키는 글이 이 글이 아니에요")
    assert_no_browser(sandbox)
