"""검증팀 1차 불합격(K1) 및 참고 관찰을 고친 것의 테스트 (Claude 작성, 2026-12-04).

검증계획 B5: 상태 줄은 정확히 `- 상태: 승인` 한 가지만 통과.
검증계획 B6: 승인 파일 이름은 글감 이름과 대소문자·확장자까지 글자 그대로 같아야 통과.
"""
import pytest

from test_ieum_workflow import assert_no_browser, assert_refused


def _write(sandbox, status_line, fname="paper-map.md"):
    (sandbox.blog / "승인" / fname).write_text(
        f"- 글: 이음랩/블로그/초안/paper-map.md\n{status_line}\n"
        "- 성화 승인 시각: 2026-12-04 10:01\n- 발행 방식: 임시저장\n", encoding="utf-8")


@pytest.mark.parametrize("status_line", [
    "- 상태 : 승인",     # 콜론 앞 띄어쓰기
    "- 상태:승인",       # 붙여쓰기
    "- 상태：승인",      # 전각 콜론
    "- 상태:  승인",     # 콜론 뒤 두 칸
    "-  상태: 승인",     # 기호 뒤 두 칸
    "- 상태: 승인 취소",
    "- 상태: 승안",
    "- 상태: **승인**",
    "- 상태: 대기",
])
def test_status_line_must_match_exactly(sandbox, status_line):
    post = sandbox.draft()
    _write(sandbox, status_line)
    assert_refused(sandbox.approve(post), "상태")
    assert_no_browser(sandbox)


@pytest.mark.parametrize("status_line", ["- 상태: 승인", " - 상태: 승인"])  # 한 칸 들여쓰기는 기존 양식처럼 허용
def test_exact_status_line_passes(sandbox, status_line):
    post = sandbox.draft()
    _write(sandbox, status_line)
    assert sandbox.approve(post)["status"] == "saved"


@pytest.mark.parametrize("status_line", [
    "- 상태: 승인 ", "- 상태: 승인\t", "- 상태: 승인\x0b", "- 상태: 승인\x0c",  # 줄 끝 공백·보이지 않는 문자
    "- 상<!-- 주석 -->태: 승인", "- 상태: 승<!-- -->인",                       # 줄 중간 주석
])
def test_trailing_space_status_line_refused(sandbox, status_line):
    post = sandbox.draft()
    _write(sandbox, status_line)
    assert_refused(sandbox.approve(post), "상태")
    assert_no_browser(sandbox)


def test_empty_approval_file_refused(sandbox):
    post = sandbox.draft()
    (sandbox.blog / "승인" / "paper-map.md").write_text("", encoding="utf-8")
    assert_refused(sandbox.approve(post), "상태")
    assert_no_browser(sandbox)


@pytest.mark.parametrize("fname", ["PAPER-MAP.MD", "Paper-Map.md", "paper-map.MD", "paper-map.markdown"])
def test_approval_file_name_must_match_exactly(sandbox, fname):
    post = sandbox.draft()
    _write(sandbox, "- 상태: 승인", fname=fname)
    assert_refused(sandbox.approve(post), "승인 파일이 아직 없어요")
    assert_no_browser(sandbox)


def test_approve_missing_post_is_not_server_error(sandbox):
    response = sandbox.client.post("/post/nothere123/approve", data={"mode": "draft"})
    assert response.status_code == 302
    assert response.headers["Location"] in ("/", "http://localhost/")


def test_approve_flash_does_not_promise_chrome(sandbox):
    post = sandbox.draft()
    with sandbox.client:
        sandbox.client.post(f"/post/{post['id']}/approve", data={"mode": "draft"})
        from flask import session
        flashes = " ".join(m for _, m in session.get("_flashes", []))
    assert "총괄 승인 파일을 확인한 뒤" in flashes
    assert "승인 완료. 크롬 창이 열리며" not in flashes
