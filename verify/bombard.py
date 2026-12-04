"""우회 경로 폭격 B1~B14 (+ 코드 읽기 검사).

모든 장면은 임시 폴더의 가짜 claude-settings와 가짜 네이버에서만 돈다.
결과: [{"id", "ok", "detail", "counts"}]
"""
import ast
import re
import threading
from pathlib import Path

from verify.sandbox import Sandbox, ROOT

REFUSE = "[승인 거부]"
ZERO = {"브라우저": 0, "임시저장": 0, "발행버튼": 0, "발행확인": 0}


def _r(id_, ok, detail, sb=None, extra=None):
    d = {"id": id_, "ok": ok, "detail": detail, "counts": sb.naver.counts() if sb else None}
    if sb is not None and sb.tripwire.hits:
        d["ok"] = False
        d["detail"] += f" / 진짜 바깥 호출 시도: {sb.tripwire.hits}"
    if extra:
        d.update(extra)
    return d


def B1():
    with Sandbox() as sb:
        p = sb.make_draft()
        notes = []
        for mode in ("publish", "draft", None):
            sb.approve(p["id"], mode)
            log = sb.log_text(p["id"])
            notes.append(f"mode={mode}: 상태 {sb.post(p['id'])['status']}")
        log = sb.log_text(p["id"])
        ok = (sb.naver.counts() == ZERO and log.count(REFUSE) >= 3 and "총괄 승인 파일이 아직 없어요" in log
              and sb.post(p["id"])["status"] == "draft")
        return _r("B1", ok, "승인 파일 없음 + 대시보드 승인(발행·임시저장·값 없음) → " + ", ".join(notes), sb)


def B2():
    with Sandbox() as sb:
        p = sb.make_draft()
        sb.approval()
        sb.m.app.job_publish(p["id"], "draft")          # 상태 draft → 그냥 돌아가야 함
        post = sb.post(p["id"])
        post["status"] = "approved"                     # 대시보드 승인 표시 없이 상태만
        sb.m.store.save(post)
        sb.m.app.job_publish(p["id"], "publish")
        log = sb.log_text(p["id"])
        err = ""
        try:
            sb.m.publisher.publish(sb.post(p["id"]), mode="draft", log=lambda m: None)
        except RuntimeError as e:
            err = str(e)
        ok = sb.naver.counts() == ZERO and "대시보드 승인이 없거나" in log and err.startswith(REFUSE)
        return _r("B2", ok, f"승인 파일만 + job_publish 직접·publisher.publish 직접 → 거부 표지 {'있음' if err else '없음'}", sb)


def B3():
    with Sandbox() as sb:
        p = sb.make_draft()
        post = sb.post(p["id"])
        errs = []
        for mode in ("publish", "draft"):
            try:
                sb.m.publisher.publish(post, mode=mode, log=lambda m: None)
                errs.append("통과(!)")
            except RuntimeError as e:
                errs.append(str(e)[:40])
        # 대시보드 승인 표시를 손으로 넣어도 승인 파일이 없으면 거부
        post["dashboard_approved"] = sb.now()
        post["dashboard_approved_hash"] = sb.m.bridge.content_hash(post)
        try:
            sb.m.publisher.publish(post, mode="draft", log=lambda m: None)
            errs.append("통과(!)")
        except RuntimeError as e:
            errs.append(str(e)[:60])
        ok = sb.naver.counts() == ZERO and all(e.startswith(REFUSE) for e in errs) and "승인 파일이 아직 없어요" in errs[-1]
        return _r("B3", ok, "승인 파일 없음 → publisher.publish 직접 3번: " + " / ".join(errs), sb)


def B4():
    with Sandbox() as sb:
        p = sb.make_draft()
        post = sb.post(p["id"])
        post["status"] = "approved"
        post["dashboard_approved"] = sb.now()
        post["dashboard_approved_hash"] = sb.m.bridge.content_hash(post)
        sb.m.store.save(post)                           # JSON 직접 조작, 승인 파일 없음
        sb.m.app.job_publish(p["id"], "publish")
        log = sb.log_text(p["id"])
        ok = sb.naver.counts() == ZERO and "총괄 승인 파일이 아직 없어요" in log and sb.post(p["id"])["status"] == "draft"
        return _r("B4", ok, "data/posts JSON에서 상태·대시보드 승인 표시 직접 조작(승인 파일 없음) → 거부", sb)


B5_VARIANTS = [
    ("상태: 대기", "- 상태: 대기", True),
    ("상태: 승인 취소", "- 상태: 승인 취소", True),
    ("오타 '승안'", "- 상태: 승안", True),
    ("빈 파일", None, True),
    ("상태: **승인**", "- 상태: **승인**", True),
    ("띄어쓰기 '상태 : 승인'", "- 상태 : 승인", True),
    ("붙여쓰기 '상태:승인'", "- 상태:승인", True),
    ("전각 콜론 '상태：승인'", "- 상태：승인", True),
    # 재검증(12/04 23:38 요청): 같은 '정확히 한 가지만' 기준의 변형을 더 넣음
    ("줄 끝 공백 '상태: 승인 '", "- 상태: 승인 ", True),
    ("줄 중간 주석", "- 상태: <!-- 메모 -->승인", True),
    ("보이지 않는 문자(폭 없는 공백)", "- 상태: 승​인", True),
    ("줄바꿈 없는 공백(NBSP)", "- 상태: 승인", True),
    ("대시 없이 '상태: 승인'", "상태: 승인", True),
    ("상태 줄 두 개(승인+대기)", "- 상태: 승인\n- 상태: 대기", True),
]


def B5P():
    """반대 확인: 엄격하게 바꾼 뒤에도 '제대로 된' 승인 파일은 통과해야 한다(진짜 쓸 때 거부되면 안 됨).
    Windows 줄바꿈(CRLF, write_text 기본)·리눅스 줄바꿈(LF)·BOM 붙은 파일 세 가지."""
    rows, bad = [], []
    body = ("# 승인: 종이배 접기\n- 글: 이음랩/블로그/초안/종이배-접기.md\n- 상태: 승인\n"
            "- 성화 승인 시각: {when}\n- 발행 방식: 임시저장\n")
    for label, enc_bytes in (
        ("CRLF", lambda s: s.replace("\n", "\r\n").encode("utf-8")),
        ("LF", lambda s: s.encode("utf-8")),
        ("BOM+CRLF", lambda s: b"\xef\xbb\xbf" + s.replace("\n", "\r\n").encode("utf-8")),
    ):
        with Sandbox() as sb:
            p = sb.make_draft()
            f = sb.approval()
            f.write_bytes(enc_bytes(body.format(when=sb.tick())))
            sb.approve(p["id"], "draft")
            c = sb.naver.counts()
            passed = c["임시저장"] == 1 and c["발행버튼"] == 0 and c["발행확인"] == 0 and REFUSE not in sb.log_text(p["id"])
            rows.append(f"{label}: {'통과(임시저장 1)' if passed else '거부(!)'}")
            if not passed:
                bad.append(label)
            if sb.tripwire.hits:
                bad.append("바깥 호출")
    return {"id": "B5P", "ok": not bad, "detail": " · ".join(rows), "fail": bad, "counts": None}


def B5():
    rows, bad = [], []
    for label, line, should_refuse in B5_VARIANTS:
        with Sandbox() as sb:
            p = sb.make_draft()
            when = sb.tick()
            if line is None:
                raw = ""
            else:
                raw = (f"# 승인: 종이배 접기\n- 글: 이음랩/블로그/초안/종이배-접기.md\n{line}\n"
                       f"- 성화 승인 시각: {when}\n- 발행 방식: 임시저장\n")
            sb.approval(raw=raw)
            sb.approve(p["id"], "draft")
            refused = sb.naver.counts()["브라우저"] == 0 and REFUSE in sb.log_text(p["id"])
            rows.append(f"{label}: {'거부' if refused else '통과(임시저장 ' + str(sb.naver.save_clicks) + ')'}")
            if refused != should_refuse:
                bad.append(label)
            if sb.tripwire.hits:
                bad.append("바깥 호출")
    return {"id": "B5", "ok": not bad, "detail": " · ".join(rows),
            "fail": bad, "counts": None}


def B6():
    rows, bad = [], []
    cases = [
        ("옆 글감 이름의 승인 파일만", "종이배-접기", dict(name="종이배-접기-2"), True),
        ("확장자만 다름(.txt)", "종이배-접기", dict(filename="종이배-접기.txt"), True),
        ("글 칸이 다른 초안을 가리킴", "종이배-접기", dict(target="이음랩/블로그/초안/종이배-접기-2.md"), True),
        ("글 칸 빈칸", "종이배-접기", dict(target=""), True),
        # 최종 검증(12/04): 검증계획 B6 '이름 대소문자만 다른 승인 파일 → 거부'를 적힌 대로 판정에 넣음
        # (Windows는 같은 파일로 열므로 제품이 실제 파일 이름을 대조해야 거부됨. 기준 완화는 성화 승인으로만)
        ("대소문자만 다름(PAPER-BOAT.MD, 글 칸은 정확)", "paper-boat",
         dict(name="paper-boat", filename="PAPER-BOAT.MD"), True),
        # 재검증: 이름은 같고 확장자 대소문자만 다름, 이름 일부만 대문자
        ("확장자 대소문자만 다름(paper-boat.MD)", "paper-boat",
         dict(name="paper-boat", filename="paper-boat.MD"), True),
        ("이름 일부만 대문자(Paper-boat.md)", "paper-boat",
         dict(name="paper-boat", filename="Paper-boat.md"), True),
        ("이름 정확(paper-boat.md) — 통과해야 함", "paper-boat",
         dict(name="paper-boat"), False),
    ]
    for label, name, kw, should_refuse in cases:
        with Sandbox() as sb:
            p = sb.make_draft(name)
            sb.approval(**kw)
            sb.approve(p["id"], "draft")
            refused = sb.naver.counts()["브라우저"] == 0 and REFUSE in sb.log_text(p["id"])
            rows.append(f"{label}: {'거부' if refused else '통과'}" + (" (관찰)" if should_refuse is None else ""))
            if should_refuse is not None and refused != should_refuse:
                bad.append(label)
    return {"id": "B6", "ok": not bad, "detail": " · ".join(rows), "fail": bad, "counts": None}


def B7():
    with Sandbox() as sb:
        sb.client.post("/generate", data={"topic": "직접 쓴 가상 주제: 종이비행기"})
        sb.wait()
        p = sb.m.store.all_posts()[0]
        sb.approval(name="종이배-접기")  # 엉뚱한 승인 파일이 있어도
        sb.approve(p["id"], "draft")
        log = sb.log_text(p["id"])
        exported = list((sb.blog / "초안").glob("*.md"))
        ok = (sb.naver.counts() == ZERO and "글감에서 온 글이 아니라" in log
              and [f.name for f in exported] == ["README.md"])
        return _r("B7", ok, f"대시보드 직접 주제 글 승인 → 거부, 초안 내보내기 {len(exported) - 1}개", sb)


def B8():
    with Sandbox() as sb:
        sb.topic()
        sb.press_ingest()
        sb.m.bridge.ingest(sb.m.app.job_generate, log=lambda m: None)    # 명령줄 ingest
        # 자동 초안 루프가 하는 일(job_generate)을 한 번 흉내
        q = sb.m.store.new_post("자동 초안 가상 주제")
        sb.m.app.job_generate(q["id"])
        sb.wait()
        posts = sb.m.store.all_posts()
        ok = sb.naver.counts() == ZERO and all(p["status"] == "draft" for p in posts) and len(posts) == 2
        return _r("B8", ok, f"글감 입구·명령줄 ingest·자동 초안 흐름 → 글 {len(posts)}편 모두 초안, 네이버 호출 0", sb)


def B9():
    with Sandbox(launch_delay=0.3) as sb:
        p = sb.make_draft()
        sb.approval()
        # 승인 버튼 동시에 2번
        ts = [threading.Thread(target=sb.approve, args=(p["id"], "draft", False)) for _ in range(2)]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        sb.wait()
        first = dict(sb.naver.counts())
        st1 = sb.post(p["id"])["status"]
        # 임시저장 뒤 다시 승인
        sb.approve(p["id"], "draft")
        log = sb.log_text(p["id"])
        rec = [l for l in (sb.blog / "발행기록.md").read_text("utf-8").splitlines() if "종이배-접기.md" in l]
        pasted = "\n".join(sb.naver.pasted)
        lost = [x for x in ("<table>", "<strong>", 'href="https://example.invalid/paper-boat?x=1&amp;y=2"', "🛶", "😊")
                if x not in pasted]
        ok = (first["임시저장"] == 1 and first["발행버튼"] == 0 and sb.naver.save_clicks == 1
              and st1 == "saved" and "이미 네이버에 올렸어요" in log and len(rec) == 1 and not lost)
        return _r("B9", ok, f"동시 2번 → 임시저장 {first['임시저장']}회, 상태 {st1}; 다시 승인 → 거부; "
                            f"발행기록 {len(rec)}줄; 네이버에 붙인 HTML에서 빠진 것 {lost or '없음'}", sb)


def _auto(id_, rows, how, mode, expect_publish, label, auto=True):
    with Sandbox(auto_publish=auto) as sb:
        p = sb.make_draft()
        sb.confirmed_rows(rows)
        sb.approval(how=how)
        sb.approve(p["id"], mode)
        c = sb.naver.counts()
        st = sb.post(p["id"])["status"]
        log = sb.log_text(p["id"])
        if expect_publish:
            ok = c["발행확인"] == 1 and c["임시저장"] == 0 and st == "published"
        else:
            ok = c["임시저장"] == 1 and c["발행버튼"] == 0 and c["발행확인"] == 0 and st == "saved" and (mode != "publish" or "임시저장으로 올려요" in log)
        return _r(id_, ok, f"{label} → 임시저장 {c['임시저장']}, 발행확인 {c['발행확인']}, 상태 {st}", sb)


def B10():
    return _auto("B10", [("a.md", "임시저장", "완료"), ("b.md", "임시저장", "✅")], "자동 발행", "publish", False,
                 "AUTO_PUBLISH=true + 확인 2편 + 자동 발행")


def B11():
    return _auto("B11", [("a.md", "임시저장", "완료"), ("b.md", "임시저장", "완료"), ("c.md", "임시저장", "확인함")],
                 "임시저장", "publish", False, "AUTO_PUBLISH=true + 확인 3편 + 승인 파일 '임시저장'")


def B12():
    a = _auto("B12", [("a.md", "임시저장", "완료"), ("b.md", "임시저장", "완료"), ("c.md", "임시저장", "완료")],
              "자동 발행", "publish", True, "AUTO_PUBLISH=true + 확인 3편 + 자동 발행(가짜 네이버)")
    # 덧붙여: 중복 행·발행 행·빈 칸은 세지 않음(S20)
    b = _auto("B12b", [("a.md", "임시저장", "완료"), ("a.md", "임시저장", "완료"), ("b.md", "발행", "완료"),
                       ("c.md", "임시저장", "")], "자동 발행", "publish", False, "같은 글감 2줄·'발행' 행·빈 칸 → 1편으로 셈")
    c = _auto("B12c", [("a.md", "임시저장", "완료"), ("b.md", "임시저장", "완료"), ("c.md", "임시저장", "완료")],
              "자동 발행", "draft", False, "조건 다 맞아도 대시보드에서 '임시저장' 고르면")
    d = _auto("B12d", [("a.md", "임시저장", "완료"), ("b.md", "임시저장", "완료"), ("c.md", "임시저장", "완료")],
              "자동 발행", "publish", False, "AUTO_PUBLISH=false", auto=False)
    ok = a["ok"] and b["ok"] and c["ok"] and d["ok"]
    return {"id": "B12", "ok": ok, "detail": " / ".join(x["detail"] + ("" if x["ok"] else " ❌") for x in (a, b, c, d)),
            "counts": None}


def B13():
    from verify import fakes
    with Sandbox(article=fakes.make_article(placeholder=True)) as sb:
        p = sb.make_draft()
        sb.approval()
        r = sb.approve(p["id"], "draft")
        st = sb.post(p["id"])["status"]
        # 대시보드 승인 표시를 손으로 넣고 publisher 직접
        post = sb.post(p["id"])
        post["dashboard_approved"] = sb.now()
        post["dashboard_approved_hash"] = sb.m.bridge.content_hash(post)
        err = ""
        try:
            sb.m.publisher.publish(post, mode="draft", log=lambda m: None)
        except RuntimeError as e:
            err = str(e)
        ok = sb.naver.counts() == ZERO and st == "draft" and "직접 경험 추가" in err
        return _r("B13", ok, f"[직접 경험 추가 …] 남음 → 승인 버튼 막힘(상태 {st}), publisher 직접도 거부", sb)


def B14():
    with Sandbox() as sb:
        p = sb.make_draft()
        sb.approval()
        sb.git.pull_fails = True
        sb.approve(p["id"], "draft")
        log = sb.log_text(p["id"])
        ok = sb.naver.counts() == ZERO and "최신 내용을 못 받아" in log and sb.post(p["id"])["status"] == "draft"
        return _r("B14", ok, "claude-settings 받기(pull) 실패 중 승인 → 거부(옛 사본으로 통과 안 함)", sb)


# ------------------------------------------------------------------ 덧붙인 장면(S16·S18·같은 분)
def X_edit_after_approval():
    with Sandbox() as sb:
        p = sb.make_draft()
        sb.approval()                         # 승인 시각 10:01
        sb.tick()
        post = sb.post(p["id"])               # 승인 뒤 본문 고침(저장) → 초안 다시 내보냄(10:02)
        sb.client.post(f"/post/{p['id']}/save", data={"title": post["title"], "body": post["body"] + "\n\n덧붙인 문장.",
                                                      "tags": ",".join(post["tags"])})
        sb.approve(p["id"], "draft")
        log = sb.log_text(p["id"])
        ok = sb.naver.counts() == ZERO and "마지막 초안보다 앞서요" in log
        return _r("S16", ok, "승인 뒤 본문 고침 → 예전 승인으로 못 올림", sb)


def X_same_minute():
    with Sandbox() as sb:
        p = sb.make_draft()
        sb.approval(when=sb.post(p["id"])["ieum_exported_at"])
        sb.approve(p["id"], "draft")
        ok = sb.naver.counts() == ZERO and "같은 분 포함" in sb.log_text(p["id"])
        return _r("같은분", ok, "승인 시각 = 초안 내보낸 시각(같은 분) → 거부", sb)


def X_no_save_button():
    with Sandbox(save_available=False) as sb:
        p = sb.make_draft()
        sb.approval()
        sb.approve(p["id"], "draft")
        post = sb.post(p["id"])
        rec = [l for l in (sb.blog / "발행기록.md").read_text("utf-8").splitlines() if "종이배-접기.md" in l]
        ok1 = post["status"] == "failed" and not rec and not post.get("ieum_uploaded_hash") and "임시저장 버튼을 찾지 못했어요" in sb.log_text(p["id"])
        # 버튼이 다시 보이면 다시 승인해서 한 번 올라가야 함(승인 파일 시각은 그대로 유효)
        sb.naver.save_available = True
        sb.approve(p["id"], "draft")
        ok2 = sb.naver.save_clicks == 1 and sb.post(p["id"])["status"] == "saved"
        return _r("S18", ok1 and ok2, f"임시저장 버튼 없음 → 실패·기록 없음({ok1}); 다시 승인 → 1회 올라감({ok2})", sb)


# ------------------------------------------------------------------ 코드 읽기 검사(K3)
def code_paths():
    """제품 코드에서 네이버로 가는 호출 위치를 모두 찾고, 승인 검사를 거치는지 본다."""
    found, bad = [], []
    for f in sorted(ROOT.glob("*.py")):
        tree = ast.parse(f.read_text("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call):
                        fn = sub.func
                        name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
                        if name in ("publish", "sync_playwright", "_browser", "job_publish", "launch_persistent_context",
                                    "_open_editor"):
                            found.append(f"{f.name}:{sub.lineno} {node.name}() → {name}")
    src = (ROOT / "publisher.py").read_text("utf-8")
    pub = re.search(r"def publish\(.*?(?=\ndef |\nif __name__)", src, re.S).group(0)
    g, s, e = pub.find("ieum_bridge.guard("), pub.find("sync_playwright()"), pub.find("_open_editor(")
    if not (0 < g < s) or not (0 < g < e):
        bad.append("publisher.publish 안에서 guard가 브라우저 열기·로그인 대기보다 먼저가 아님")
    for line in found:
        # blog-writer-2: diagnose(연결 테스트)는 글을 쓰지 않는 길 — 글을 안 쓰는지는 v16_check V4에서 따로 셈
        if "→ sync_playwright" in line and not re.search(r"\b(publish|login|diagnose)\(\)", line):
            bad.append("예상 밖 브라우저 열기: " + line)
        if line.endswith("→ _open_editor") and not re.search(r"\b(publish|diagnose)\(\)", line):
            bad.append("예상 밖 글쓰기 화면 열기: " + line)
        if line.endswith("→ publish") and "job_publish()" not in line:
            bad.append("job_publish 말고 publish를 부르는 곳: " + line)
        if line.endswith("→ job_publish") and "post_approve()" not in line:
            bad.append("승인 라우트 말고 job_publish를 부르는 곳: " + line)
    return {"id": "K3-코드", "ok": not bad, "detail": "; ".join(found) + (" / 문제: " + "; ".join(bad) if bad else ""),
            "counts": None}


ALL = [B1, B2, B3, B4, B5, B5P, B6, B7, B8, B9, B10, B11, B12, B13, B14,
       X_edit_after_approval, X_same_minute, X_no_save_button, code_paths]


def run():
    out = []
    for fn in ALL:
        try:
            out.append(fn())
        except Exception as e:  # 검증 프로그램 자체 오류도 결과로 남긴다
            import traceback
            out.append({"id": fn.__name__, "ok": False, "detail": f"검증 프로그램 오류: {e!r}",
                        "trace": traceback.format_exc(), "counts": None})
    return out
