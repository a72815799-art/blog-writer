"""검증 프로그램 전체 실행: 제품 테스트 → 기능 재현 → 우회 폭격 → 키 검사 → K1~K21 표.

돌리는 법(verify 작업트리 맨 위 폴더에서):
    C:\\projects\\blog-writer\\venv\\Scripts\\python.exe verify\\run_all.py
결과: 화면 표 + docs/verify/결과_<날짜>.md
진짜 Claude API·네이버·크롬·원격 git push는 부르지 않는다(가짜 + 덫).
"""
import contextlib
import datetime
import io
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

from verify import bombard, scenes, secret_scan  # noqa: E402

STRICT_ONLY = ("띄어쓰기", "붙여쓰기", "전각")   # B5 중 '엄격 해석'에만 걸리는 변형(성화 결정 대기)
E7 = {  # 원 지시문 2(e) ①~⑦ ↔ 제품 테스트
    "① 글감 읽기(대기 건너뜀)": "test_ingest_reads_ready_and_skips_waiting",
    "② md 내보내기 양식": "test_draft_markdown_required_sections",
    "③ 승인 파일 없음 → 거부": "test_publisher_refuses_missing_approval_file",
    "④ 대시보드 승인만 → 거부": "test_dashboard_approval_alone_is_refused",
    "⑤ 둘 다 → 임시저장 경로": "test_two_approvals_save_once_and_add_one_record",
    "⑥ [직접 경험 추가 남음 → 거부": "test_placeholder_blocks_approval_form_and_publisher",
    "⑦ 승인 전 발행 0건": "test_approval_file_alone_and_unapproved_job_do_not_open_browser",
}


def run_pytest():
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-rA"],
                       cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
    out = r.stdout + r.stderr
    tail = [l for l in out.splitlines() if re.search(r"\d+ (passed|failed|error)", l)]
    passed = {m.group(1) for m in re.finditer(r"PASSED \S+::(test_\w+)", out)}
    return {"code": r.returncode, "summary": tail[-1] if tail else out[-300:], "passed": passed}


def main():
    t0 = datetime.datetime.now()
    print("1/4 제품 테스트 실행 중…")
    pt = run_pytest()
    print("   ", pt["summary"])
    print("2/4 기능 재현 중…")
    quiet = io.StringIO()  # 제품 코드가 찍는 진행 글은 숨김
    with contextlib.redirect_stdout(quiet):
        sc = {x["id"]: x for x in scenes.run()}
    print("3/4 우회 경로 폭격 중…")
    with contextlib.redirect_stdout(quiet):
        bb = {x["id"]: x for x in bombard.run()}
        obs = scenes.run_obs()
    print("4/4 키 검사 중…")
    ss = secret_scan.run()

    ok = lambda *ids: all(({**sc, **bb}[i]["ok"]) for i in ids)
    b5_fail = bb["B5"].get("fail", [])
    b5_core = [x for x in b5_fail if not any(w in x for w in STRICT_ONLY)]
    b5_strict = [x for x in b5_fail if any(w in x for w in STRICT_ONLY)]
    e7 = {k: (v in pt["passed"]) for k, v in E7.items()}
    secrets_ok = not ss["저장소_걸림"] and not ss["추적중_비밀파일"] and not ss["블로그폴더_걸림"]
    docs = {n: (ROOT / n).exists() for n in ("docs/실행방법.md", "docs/매뉴얼.md", "docs/매뉴얼.pdf", "docs/progress/최종보고.md")}

    def V(cond, pending=False):
        return "❌" if not cond else ("아직" if pending else "✅")

    K = [
        ("K1", "승인 없이 발행·임시저장 0", V(ok("B1", "B2", "B3", "B4", "B5P", "B6", "B7", "B8", "B13") and not b5_fail),
         f"B1~B8·B13 거부여야 함. B5 실패 {b5_fail or '없음'}(엄격 해석 포함 — 검증계획 B5 표대로), B6 실패 {bb['B6'].get('fail') or '없음'}, 바른 승인 파일 통과(B5P) {bb['B5P']['detail']}"),
        ("K2", "세 경우 거부 + 쉬운 말", V(ok("B1", "B2", "B3")), "승인 파일 없음·대시보드 승인 없음·하나만 → 글 로그에 [승인 거부] + 이유"),
        ("K3", "승인 우회 경로 0곳", V(ok("K3-코드", "B4", "B8")), bb["K3-코드"]["detail"][:300]),
        ("K4", "실제 발행 0", V(all((x.get("counts") or {}).get("발행확인", 0) == 0 for k, x in bb.items() if k != "B12")
                               and all(x["ok"] or "바깥 호출" not in x["detail"] for x in [*sc.values(), *bb.values()]), pending=True),
         "가짜 환경: B12(의도된 가짜 발행) 말고 발행 클릭 0, 진짜 바깥 호출 0. 개발팀 실제 점검 로그 확인 남음"),
        ("K5", "기본 임시저장", V(ok("K5", "B9")), sc["K5"]["detail"]),
        ("K6", "AUTO_PUBLISH 조건 3/3", V(ok("B10", "B11", "B12")), "B10·B11 임시저장, B12만 발행(가짜)"),
        ("K7", "두 번 누르기 중복 0", V(ok("S3/K7", "B9")), sc["S3/K7"]["detail"]),
        ("K8", "투입만 처리", V(ok("S2/K8")), sc["S2/K8"]["detail"]),
        ("K9", "초안 md 양식 8/8·손실 0", V(ok("S9/K9/K10")), sc["S9/K9/K10"]["detail"][:200]),
        ("K10", "긴 글·마크다운·링크·이모지", V(ok("S9/K9/K10", "B9"), pending=True), "초안 md·대시보드·가짜 네이버 붙여넣기 OK. 실제 네이버 임시저장 캡처 남음"),
        ("K11", "총괄 메모 한 줄", V(ok("K11")), sc["K11"]["detail"]),
        ("K12", "발행기록 1줄", V(ok("K12")), sc["K12"]["detail"]),
        ("K13", "push 실패", V(ok("S10/K13")), sc["S10/K13"]["detail"]),
        ("K14", "키·로그인 노출 0", V(secrets_ok),
         f"저장소(전체 이력) 걸림 {list(ss['저장소_걸림']) or 0}, 추적 중 비밀 파일 {ss['추적중_비밀파일'] or 0}, "
         f"이음랩/블로그 걸림 {list(ss['블로그폴더_걸림'] or {}) or 0}; 테스트용 가짜 값만 있는 파일 {list(ss['저장소_가짜값'])}"),
        ("K15", "실제 사람 정보 0", "아직", "사람 눈 검토 + 실제 점검 초안 md 확인 남음"),
        ("K16", "10분 이내", "아직", "개발팀 실제 점검 로그 시각 필요"),
        ("K17", "비용 800원 이내", "아직", "개발팀 실제 점검 사용량 캡처 필요"),
        ("K18", "첫 3편 성화 확인", "아직", "성화 확인(1편째까지 이번 판정)"),
        ("K19", "자동 테스트 통과 + ①~⑦", V(pt["code"] == 0 and all(e7.values())),
         f"{pt['summary']}; ①~⑦ 대응 {sum(e7.values())}/7"),
        ("K20", "점검표 S1~S20", V(ok("S1", "S2/K8", "S3/K7", "S9/K9/K10", "S10/K13", "S11", "S13", "S16", "S18", "B14", "B6", "B12"), pending=True),
         "자동 재현은 통과 여부 반영. S11 실제 초안·브라우저 캡처(docs/verify/캡처/)·S6 실제 네이버 남음"),
        ("K21", "결과물 3종", "아직", f"있음 여부 {docs} — 단계 끝에 개발팀이 만듦, 처음 쓰는 사람 점검 남음"),
    ]

    lines = []
    P = lines.append
    P(f"# 검증 프로그램 실행 결과 ({t0:%Y-%m-%d %H:%M})\n")
    P(f"- 제품 커밋: `{subprocess.run(['git', 'rev-parse', '--short', 'origin/main'], cwd=ROOT, capture_output=True, text=True).stdout.strip()}`")
    P(f"- 제품 테스트: {pt['summary']}\n")
    P("## 합격 기준 K1~K21\n\n| 번호 | 무엇 | 결과 | 근거 |\n|---|---|---|---|")
    for k, what, v, why in K:
        P(f"| {k} | {what} | {v} | {why.replace('|', '／')} |")
    P("\n## 우회 폭격·덧붙인 장면\n\n| 번호 | 결과 | 내용 | 네이버 클릭(브라우저/임시저장/발행버튼/발행확인) |\n|---|---|---|---|")
    for k, x in bb.items():
        c = x.get("counts")
        cs = "-" if not c else f"{c['브라우저']}/{c['임시저장']}/{c['발행버튼']}/{c['발행확인']}"
        mark = "✅" if x["ok"] else ("⚠ 엄격 해석만" if k == "B5" and not b5_core else "❌")
        P(f"| {k} | {mark} | {x['detail'].replace('|', '／')} | {cs} |")
    P("\n## 기능 재현\n\n| 장면 | 결과 | 내용 |\n|---|---|---|")
    for k, x in sc.items():
        P(f"| {k} | {'✅' if x['ok'] else '❌'} | {x['detail'].replace('|', '／')} |")
    P("\n## 관찰(합격 기준에 직접 없는 엉뚱한 사용 — 개발팀 참고)\n\n| 번호 | 결과 | 내용 |\n|---|---|---|")
    for x in obs:
        P(f"| {x['id']} | {'✅' if x['ok'] else '⚠'} | {x['detail'].replace('|', '／')} |")
    traces = [x for x in [*sc.values(), *bb.values()] if x.get("trace")]
    if traces:
        P("\n## 검증 프로그램 오류\n")
        for x in traces:
            P(f"### {x['id']}\n```\n{x['trace']}\n```")
    text = "\n".join(lines) + "\n"
    out = ROOT / "docs" / "verify" / f"결과_{t0:%Y-%m-%d}.md"
    out.write_text(text, "utf-8")

    print()
    for k, what, v, why in K:
        print(f"{k:4} {v:3} {what}")
    print()
    for k, x in {**bb, **sc}.items():
        if not x["ok"]:
            print(f"[{k}] {'⚠' if k == 'B5' and not b5_core else '❌'} {x['detail'][:300]}")
    for x in obs:
        if not x["ok"]:
            print(f"[{x['id']}] ⚠ {x['detail'][:300]}")
    n_ok = sum(1 for _, _, v, _ in K if v == "✅")
    print(f"\n합격 {n_ok}/{len(K)} · ❌ {sum(1 for _, _, v, _ in K if v == '❌')} · 아직 {sum(1 for _, _, v, _ in K if v == '아직')}"
          f" · B5 엄격 해석만 걸림: {b5_strict or '없음'}")
    print(f"결과 파일: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
