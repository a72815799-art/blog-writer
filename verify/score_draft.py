"""초안 md 채점(팀지시문 3장 양식).

항목 8개: 제목(# ) · 글감 · 상태: 초안 · 작성 · 태그 · ## 본문 · ## 직접 경험 채울 곳 · ## 출처
본문 손실: '## 본문' 아래 ~ '## 직접 경험 채울 곳' 위가 작성기 응답 본문과 글자 단위로 같아야 한다.
"""
import re
from pathlib import Path

ITEMS = [
    ("제목", lambda t, ctx: t.splitlines()[0] == f"# {ctx['title']}"),
    ("글감", lambda t, ctx: f"- 글감: {ctx['topic_file']}" in t.splitlines()),
    ("상태: 초안", lambda t, ctx: "- 상태: 초안" in t.splitlines()),
    ("작성", lambda t, ctx: any(re.match(r"- 작성: \S.* · \d{4}-\d{2}-\d{2}", l) for l in t.splitlines())),
    ("태그", lambda t, ctx: any(l.startswith("- 태그: #") for l in t.splitlines())),
    ("## 본문", lambda t, ctx: "## 본문" in t.splitlines()),
    ("## 직접 경험 채울 곳", lambda t, ctx: "## 직접 경험 채울 곳" in t.splitlines()),
    ("## 출처", lambda t, ctx: "## 출처" in t.splitlines()),
]


def body_section(text):
    m = re.search(r"\n## 본문\n(.*)\n## 직접 경험 채울 곳\n", text, re.S)
    return m.group(1) if m else None


def score(path, title, topic_file, body):
    path = Path(path)
    out = {"파일 있음": path.exists(), "파일 이름 일치": path.name == topic_file}
    if not path.exists():
        return out, ["초안 파일 없음"]
    text = path.read_text("utf-8")
    ctx = {"title": title, "topic_file": topic_file}
    problems = []
    for name, fn in ITEMS:
        ok = bool(fn(text, ctx))
        out[name] = ok
        if not ok:
            problems.append(f"양식 항목 없음: {name}")
    got = body_section(text)
    want = body.rstrip()
    lost = None if got is None else (0 if got == want else max(len(want) - len(got), 1))
    out["본문 손실 0"] = lost == 0
    if lost != 0:
        problems.append(f"본문이 작성기 응답과 다름(차이 약 {lost}자)")
    for piece in ("| --- |", "**", "](https://", "🛶", "😊", "{{IMG:1}}"):
        if piece in body and piece not in (got or ""):
            problems.append(f"본문에서 사라진 조각: {piece}")
    return out, problems
