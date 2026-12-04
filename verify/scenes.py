"""기능 재현: 점검표 S1·S2·S3·S9·S10·S11·S13 + 총괄 메모(K11)·발행기록(K12)·기본 임시저장(K5)."""
import hashlib
import re
import threading

from verify import fakes, score_draft
from verify.sandbox import Sandbox

MEMO_RE = re.compile(r"^## \d{4}-\d{2}-\d{2} · 콘텐츠팀 → 총괄 · 글 초안 · 상태: 새 메모 — .+, 이음랩/블로그/초안/.+\.md$")


def _r(id_, ok, detail, sb=None):
    d = {"id": id_, "ok": ok, "detail": detail, "counts": sb.naver.counts() if sb else None}
    if sb is not None and sb.tripwire.hits:
        d["ok"] = False
        d["detail"] += f" / 진짜 바깥 호출 시도: {sb.tripwire.hits}"
    return d


def _sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def S1():
    with Sandbox() as sb:
        p = sb.make_draft()
        f = sb.blog / "초안" / "종이배-접기.md"
        memo = sb.memo.read_text("utf-8").splitlines()
        new = [l for l in memo if MEMO_RE.match(l)]
        files = sb.last_commit_files()
        only = sorted(files) == sorted(["이음랩/블로그/초안/종이배-접기.md", "전달메모/총괄.md"])
        ok = (p and p["status"] == "draft" and f.exists() and len(new) == 1 and sb.git.count("push") == 1
              and only and p.get("ieum_sync") == "완료")
        return _r("S1", ok, f"글감 1개 → 초안 상태 {p and p['status']}, 초안 md {'있음' if f.exists() else '없음'}, "
                            f"총괄 한 줄 {len(new)}, push {sb.git.count('push')}회, 커밋 파일 {files}", sb)


def S2():
    with Sandbox() as sb:
        a = sb.topic("가-투입")
        b = sb.topic("나-대기", status="대기")
        c = sb.topic("다-처리함", status="처리함(2026-12-01)")
        d = sb.topic("라-빈항목", fields="- 독자:\n- 핵심 메시지(한두 줄):\n- 꼭 들어갈 내용:\n- 넣지 말 것:\n")
        e = sb.topic("마 공백 한글 🧭 이모지")
        t = sb.topic("바-양식그대로", status="대기 | 투입 | 처리함(날짜)")
        before = {x.name: _sha(x) for x in (a, b, c, d, e, t)}
        sb.press_ingest()
        names = sorted(p.get("ieum_topic") for p in sb.m.store.all_posts())
        after = {x.name: _sha(x) for x in (a, b, c, d, e, t)}
        want = sorted(["가-투입", "라-빈항목", "마 공백 한글 🧭 이모지"])
        drafts = sorted(x.name for x in (sb.blog / "초안").glob("*.md") if x.name != "README.md")
        ok = names == want and before == after and len(drafts) == 3
        return _r("S2/K8", ok, f"초안 만든 글감 {names}; 글감 파일 바뀜 {'없음' if before == after else '있음'}; 초안 md {len(drafts)}개", sb)


def S3():
    with Sandbox(launch_delay=0) as sb:
        sb.topic()
        ts = [threading.Thread(target=sb.client.post, args=("/ieum/ingest",)) for _ in range(2)]
        for x in ts:
            x.start()
        for x in ts:
            x.join()
        sb.wait()
        sb.press_ingest()                                      # 한참 뒤 또 누름
        sb.m.bridge.ingest(sb.m.app.job_generate, log=lambda m: None)  # 명령줄로도
        posts = sb.m.store.all_posts()
        ai = len(sb.claude.calls)
        memo_lines = [l for l in sb.memo.read_text("utf-8").splitlines() if MEMO_RE.match(l)]
        ok = len(posts) == 1 and ai == 2 and len(memo_lines) == 1
        return _r("S3/K7", ok, f"버튼 동시 2번 + 다시 1번 + 명령줄 1번 → 글 {len(posts)}편, AI 호출 {ai}번, 총괄 줄 {len(memo_lines)}", sb)


def S9():
    with Sandbox() as sb:
        p = sb.make_draft()
        art = sb.article
        f = sb.blog / "초안" / "종이배-접기.md"
        items, problems = score_draft.score(f, art["title"], "종이배-접기.md", art["body"])
        html = sb.client.get(f"/post/{p['id']}").get_data(as_text=True)
        need = ["<table>", "<strong>가상의 종이배 공방</strong>", 'href="https://example.invalid/paper-boat?x=1&amp;y=2"',
                "🛶", "😊", "<li>색종이 2장</li>", "60번째 문단"]
        miss = [x for x in need if x not in html]
        n8 = sum(items.get(k, False) for k, _ in score_draft.ITEMS)
        ok = not problems and not miss and items["파일 이름 일치"]
        return _r("S9/K9/K10", ok, f"본문 {len(art['body'])}자, 양식 항목 {n8}/8, 본문 손실 {'0' if items.get('본문 손실 0') else '있음'}, "
                                   f"대시보드 화면에서 빠진 것 {miss or '없음'}; 문제 {problems or '없음'}", sb)


def S10():
    with Sandbox(push_failures=3) as sb:
        p = sb.make_draft()
        p = sb.post(p["id"])
        log = sb.log_text(p["id"])
        k1 = (p["status"] == "draft" and sb.git.count("push") == 3 and log.count("올리기 실패, 다시 시도") == 3
              and "sync" in log and p.get("ieum_sync") == "실패")
        ai = len(sb.claude.calls)
        ok_sync = sb.m.bridge.sync(log=lambda m: None)
        p2 = sb.post(p["id"])
        memo_lines = [l for l in sb.memo.read_text("utf-8").splitlines() if MEMO_RE.match(l)]
        k2 = ok_sync and p2.get("ieum_sync") == "완료" and len(sb.claude.calls) == ai and len(memo_lines) == 1
        r = sb.client.get("/", follow_redirects=False)
        k3 = r.status_code == 200
        return _r("S10/K13", k1 and k2 and k3, f"push 3번 실패 → 재시도 {sb.git.count('push') - 1 if ok_sync else '?'}회+sync 1회, 초안 보존 {k1}, "
                                               f"sync 뒤 완료·AI 추가 호출 0·총괄 줄 {len(memo_lines)} ({k2}), 대시보드 열림 {k3}", sb)


def S11():
    with Sandbox() as sb:
        sb.make_draft()
        prompts = "\n".join(sb.claude.prompts())
        need = ["절대 넣지 말 것(금지): 실제 내담자 이야기", "이 글의 독자: 종이접기를 처음 하는 사람",
                "블로그 기본 콘셉트보다 이 독자를 우선", "실제 사람(내담자·상담 사례·실명)은 쓰지 않는다"]
        miss = [x for x in need if x not in prompts]
        return _r("S11", not miss, f"작성기에 간 프롬프트에서 빠진 지시 {miss or '없음'} (초안에 실제로 안 들어갔는지는 실제 점검)", sb)


def S13():
    with Sandbox(key=False) as sb:
        t = sb.topic()
        before = _sha(t)
        sb.press_ingest()
        p = sb.m.store.all_posts()[0]
        log = sb.log_text(p["id"])
        k1 = p["status"] == "failed" and "[⚙ 설정]" in log and _sha(t) == before and len(sb.claude.calls) == 0
        # 키를 넣은 뒤: 버튼 다시 누르면? / '다시 작성'은?
        import os
        os.environ["ANTHROPIC_API_KEY"] = "sk" + "-verify-fake-not-a-real-key"
        sb.press_ingest()
        again = len(sb.m.store.all_posts())
        sb.client.post(f"/post/{p['id']}/retry")
        sb.wait()
        p2 = sb.post(p["id"])
        k2 = p2["status"] == "draft" and (sb.blog / "초안" / "종이배-접기.md").exists()
        return _r("S13", k1 and k2, f"키 없음 → 실패+기존 안내 {k1}, 글감 파일 그대로; 키 넣고 버튼 다시 → 새 글 {again - 1}편"
                                    f"(같은 글감은 다시 안 만듦), '다시 작성' → 초안·내보내기 {k2}", sb)


def K11():
    with Sandbox() as sb:
        before = sb.memo.read_text("utf-8")
        sb.make_draft()
        after = sb.memo.read_text("utf-8")
        lines = after.splitlines()
        idx = [i for i, l in enumerate(lines) if MEMO_RE.match(l)]
        # 코드 블록 밖 첫 '---' 바로 밑(빈 줄 하나 뒤)에 들어가야 함
        fence, dash = False, None
        for i, l in enumerate(lines):
            if l.strip().startswith("```"):
                fence = not fence
            elif not fence and l.strip() == "---":
                dash = i
                break
        place_ok = idx and dash is not None and idx[0] in (dash + 1, dash + 2)
        kept = all(l in lines for l in before.splitlines())
        sb.press_ingest()
        dup = len([l for l in sb.memo.read_text("utf-8").splitlines() if MEMO_RE.match(l)])
        ok = len(idx) == 1 and place_ok and kept and dup == 1
        return _r("K11", ok, f"총괄 한 줄 {len(idx)}개, 자리 {'맞음' if place_ok else '틀림'}, 기존 내용 보존 {kept}, 다시 눌러도 {dup}줄", sb)


def K12():
    with Sandbox() as sb:
        p = sb.make_draft()
        head_before = (sb.blog / "발행기록.md").read_text("utf-8")
        sb.approval()
        sb.approve(p["id"], "draft")
        text = (sb.blog / "발행기록.md").read_text("utf-8")
        rows = [l for l in text.splitlines() if "종이배-접기.md" in l]
        cells = [c.strip() for c in rows[0].strip().strip("|").split("|")] if rows else []
        ok = (text.startswith(head_before) and len(rows) == 1 and len(cells) == 7 and cells[3] == "임시저장"
              and cells[5] == "" and cells[6] == "" and re.match(r"\d{4}-\d{2}-\d{2}$", cells[0] or "")
              and "|" not in cells[1] and sb.last_commit_files() == ["이음랩/블로그/발행기록.md"])
        return _r("K12", ok, f"임시저장 1건 → 발행기록 {len(rows)}줄, 칸 {len(cells)}개, 방식 '{cells[3] if cells else ''}', "
                             f"확인 칸 비움 {bool(cells) and cells[5] == ''}, 커밋 파일 {sb.last_commit_files()}", sb)


def K5():
    with Sandbox(auto_publish=True) as sb:
        p = sb.make_draft()
        html = sb.client.get(f"/post/{p['id']}").get_data(as_text=True)
        default_ok = re.search(r'value="draft"\s+checked', html) is not None and not re.search(r'value="publish"\s+checked', html)
        sb.approval(how="자동 발행")
        sb.approve(p["id"], None)                     # 값 없이 보냄
        c1 = dict(sb.naver.counts())
    with Sandbox() as sb2:
        q = sb2.make_draft()
        sb2.approval()
        sb2.approve(q["id"], "엉뚱한값")
        c2 = sb2.naver.counts()
    ok = default_ok and c1["임시저장"] == 1 and c1["발행확인"] == 0 and c2["임시저장"] == 1 and c2["발행확인"] == 0
    return {"id": "K5", "ok": ok, "detail": f"화면 기본 선택 임시저장 {default_ok}; 값 없이 승인 → 임시저장 {c1['임시저장']}; "
                                         f"엉뚱한 값 → 임시저장 {c2['임시저장']}", "counts": None}


ALL = [S1, S2, S3, S9, S10, S11, S13, K11, K12, K5]


def run():
    out = []
    for fn in ALL:
        try:
            out.append(fn())
        except Exception as e:
            import traceback
            out.append({"id": fn.__name__, "ok": False, "detail": f"검증 프로그램 오류: {e!r}",
                        "trace": traceback.format_exc(), "counts": None})
    return out


# ------------------------------------------------------------------ 관찰(합격 기준에 직접 없는 엉뚱한 사용)
def O1_memo_keylike():
    """여러 팀이 함께 쓰는 총괄.md에 '키 이름 = 안내 글'이 있으면 초안 올리기가 막히는지.
    2차(12/04): 현실처럼 그 줄은 다른 팀이 이미 원격에 올려 둔 상태로 둔다."""
    with Sandbox() as sb:
        sb.memo.write_text(sb.memo.read_text("utf-8") + "\n## 가상팀 안내\nANTHROPIC_API_KEY = (설정 화면에서 넣으세요)\n", "utf-8")
        sb._git_local("commit", "-q", "-am", "가상팀 안내(이미 올라간 남의 줄)")
        sb._git_local("push", "-q")
        p = sb.post(sb.make_draft()["id"])
        blocked = p.get("ieum_sync") != "완료"
        again = sb.m.bridge.sync(log=lambda m: None)
        return {"id": "O1", "ok": not blocked,
                "detail": f"총괄.md에 다른 팀이 이미 올린 'ANTHROPIC_API_KEY = (안내 글)' 한 줄 → 초안 올리기 "
                          f"{'막힘(ieum_sync=' + str(p.get('ieum_sync')) + '), sync도 ' + ('성공' if again else '실패') if blocked else '정상'}",
                "counts": None}


def O1b_own_keylike_still_blocked():
    """반대 확인: 이번에 새로 올라가는 우리 초안 본문에 키 모양이 있으면 여전히 막혀야 한다(O1 고침이 안전장치를 약하게 하지 않았는지)."""
    art = fakes.make_article()
    art["body"] += "\n\nANTHROPIC_API_KEY=sk-ant-" + "FAKEVERIFYONLY" * 3 + "\n"
    with Sandbox(article=art) as sb:
        p = sb.post(sb.make_draft()["id"])
        blocked = p.get("ieum_sync") != "완료"
        remote_has = "FAKEVERIFYONLY" in sb._git_local("--git-dir", str(sb.remote), "log", "-p", "--all")
        by_key = "키처럼 보이는" in sb.log_text(p["id"])  # 다른 실패가 아니라 키 검사 때문에 막혔는지
        pushes = sb.git.count("push")
        ok = blocked and not remote_has and by_key and pushes == 0
        return {"id": "O1b", "ok": ok,
                "detail": f"초안 본문에 가짜 키 모양 → 올리기 {'막힘' if blocked else '통과(문제)'}"
                          f"(키 검사 안내 {'있음' if by_key else '없음(문제)'}, push {pushes}번), "
                          f"원격에 {'들어감(문제)' if remote_has else '안 들어감'}",
                "counts": None}


def O2_nested_bullets():
    """글감 '꼭 들어갈 내용' 아래 들여쓴 '- 이름: 값' 줄이 프롬프트에서 빠지는지."""
    with Sandbox() as sb:
        fields = ("- 독자: 지어낸 독자\n- 꼭 들어갈 내용:\n  - 1단계: 반으로 접기\n  - 2단계: 모서리 접기\n"
                  "- 넣지 말 것: 실제 내담자 이야기\n")
        sb.topic(fields=fields)
        sb.press_ingest()
        prompts = "\n".join(sb.claude.prompts())
        miss = [x for x in ("반으로 접기", "모서리 접기") if x not in prompts]
        return {"id": "O2", "ok": not miss,
                "detail": f"들여쓴 '- 1단계: …' 줄 → 작성기 프롬프트에서 빠진 것 {miss or '없음'}", "counts": None}


OBS = [O1_memo_keylike, O1b_own_keylike_still_blocked, O2_nested_bullets]


def run_obs():
    out = []
    for fn in OBS:
        try:
            out.append(fn())
        except Exception as e:
            out.append({"id": fn.__name__, "ok": False, "detail": f"검증 프로그램 오류: {e!r}", "counts": None})
    return out
