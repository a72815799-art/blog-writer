"""이음랩 콘텐츠팀 연결 (글감 입구 · 초안 내보내기 · 승인 2중 검사 · 발행 방식 · 발행기록).

claude-settings 저장소의 `이음랩/블로그/` 폴더와 blog-writer를 잇는다.
- 글감:   이음랩/블로그/글감/<이름>.md   (총괄이 씀, `상태: 투입`만 읽음)
- 초안:   이음랩/블로그/초안/<이름>.md   (여기서 씀)
- 승인:   이음랩/블로그/승인/<이름>.md   (총괄이 씀, 성화 "발행 승인" 뒤)
- 기록:   이음랩/블로그/발행기록.md       (여기서 줄을 더함, '성화 확인 완료'는 총괄이 채움)

명령:  python ieum_bridge.py ingest   글감에서 초안 만들기
       python ieum_bridge.py sync     올리기에 실패한 초안·기록 다시 올리기
       python ieum_bridge.py status   글감·승인·확인 편수 보기(아무것도 바꾸지 않음)

바꿔 끼우는 자리(테스트·검증용): 설정 폴더는 환경변수 IEUM_SETTINGS_DIR(쓸 때마다 읽음),
git 호출은 run_git 하나만 거친다(GIT_RUNNER를 바꿔 끼우면 됨).
"""
import collections
import datetime
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import config
import store

SECRET_RE = re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}|\bsk-[A-Za-z0-9]{20,}|\bsk-proj-[A-Za-z0-9_\-]{10,}|NAVER_CLIENT_SECRET\s*=\s*\S+|NID_(?:AUT|SES)\s*[=:]\s*\S+|ANTHROPIC_API_KEY\s*=\s*\S+")
REFUSE = "[승인 거부]"          # 거부 이유 앞에 붙는 표지(검증 채점용)
DONE_MARKS = ("완료", "✅", "확인함", "성화 확인 완료", "✅ 완료")  # '성화 확인 완료' 칸이 이 값과 정확히 같을 때만
ingest_lock = threading.Lock()


# ------------------------------------------------------------ 설정
def settings_dir():
    return Path(os.getenv("IEUM_SETTINGS_DIR", "") or "C:/projects/claude-settings")


def blog_dir():
    return settings_dir() / "이음랩" / "블로그"


def auto_publish_on():
    return config.env("AUTO_PUBLISH", "false").lower() == "true"


def ingested_file():
    return config.DATA / "ieum_ingested.json"


def today():
    return datetime.datetime.now().strftime("%Y-%m-%d")


def configured_secrets():
    """.env에 넣은 키 값들(초안·메모에 섞여 올라가지 않게 비교만 함, 기록하지 않음)."""
    keys = ("ANTHROPIC_API_KEY", "NAVER_CLIENT_SECRET", "OPENAI_API_KEY", "NAVER_CLIENT_ID")
    return [v for v in (config.env(k) for k in keys) if len(v) >= 8]


# ------------------------------------------------------------ git (한 곳만 거침)
def _default_git(args, cwd):
    r = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    return r.returncode, (r.stdout + r.stderr).strip()


GIT_RUNNER = _default_git


def run_git(*args):
    try:
        return GIT_RUNNER(list(args), settings_dir())
    except Exception as e:  # 시간 초과·git 없음 등도 '실패'로 통일
        return 1, f"git 실행 오류: {type(e).__name__}"


def pull():
    """최신 내용 받기. 성공하면 True."""
    code, _ = run_git("pull", "--rebase", "--autostash", "-q")
    return code == 0


def new_lines(f):
    """올라갈 파일에서 이번에 새로 들어가는 줄만(이미 올라가 있는 남의 줄은 검사하지 않음)."""
    text = f.read_text("utf-8", errors="replace")
    rel = str(Path(f).relative_to(settings_dir())).replace("\\", "/")
    # 원격(이미 올라가 있는 것) 기준 — 아직 안 올린 로컬 커밋의 줄도 검사 대상이 된다
    code, old = run_git("show", f"@{{u}}:{rel}")
    if code != 0 or not old:
        return text
    have = collections.Counter(old.splitlines())
    out = []
    for l in text.splitlines():  # 같은 줄을 한 번 더 넣은 것도 새 줄로 본다
        if have[l] > 0:
            have[l] -= 1
        else:
            out.append(l)
    return "\n".join(out)


def commit_push(paths, message, log=print, tries=3):
    """정해진 파일만 커밋하고 push. 실패해도 예외를 내지 않고 False를 돌려준다."""
    rel = [str(Path(p).relative_to(settings_dir())).replace("\\", "/") for p in paths if Path(p).exists()]
    if not rel:
        log("올릴 파일이 없어요.")
        return False
    for p in paths:
        p = Path(p)
        files = [p] if p.is_file() else (list(p.rglob("*.md")) if p.is_dir() else [])
        for f in files:
            body = new_lines(f)
            if SECRET_RE.search(body) or any(v in body for v in configured_secrets()):
                log(f"올리지 않음: {f.name}에 키처럼 보이는 글자가 있어요(값은 기록하지 않음). 확인 후 지워 주세요.")
                return False
    code, out = run_git("add", "--", *rel)
    if code != 0:
        log(f"초안 올리기 준비 실패(git add): {out[:200]}")
        return False
    code, out = run_git("diff", "--cached", "--quiet", "--", *rel)
    if code != 0:  # 바뀐 것이 있을 때만 커밋
        code, out = run_git("commit", "-q", "-m", message, "--", *rel)
        if code != 0:
            log(f"초안 올리기 준비 실패(git commit): {out[:200]}")
            return False
    for i in range(tries):
        code, out = run_git("push", "-q")
        if code == 0:
            return True
        log(f"올리기 실패, 다시 시도 ({i + 1}/{tries})")
        run_git("pull", "--rebase", "--autostash", "-q")
        if GIT_RUNNER is _default_git:
            time.sleep(2 * (i + 1))
    log("올리기 3번 실패 — 인터넷 연결을 확인하세요. 글은 대시보드에 그대로 있고, "
        "`python ieum_bridge.py sync`로 다시 올릴 수 있어요.")
    return False


# ------------------------------------------------------------ (a) 글감 읽기
FIELD_KEYS = {
    "상태": "status", "독자": "reader", "핵심 메시지": "message", "꼭 들어갈 내용": "must",
    "넣지 말 것": "avoid", "참고 링크": "links", "성화 경험 메모": "memo",
}


def visible_text(text):
    """코드 블록(``` · ~~~)과 HTML 주석을 뺀, 문서에 실제로 보이는 줄만."""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    out, fence = [], None
    for line in text.splitlines():
        s = line.strip()
        mark = s[:3] if s[:3] in ("```", "~~~") else None
        if mark and (fence is None or fence == mark):
            fence = None if fence else mark
            continue
        if fence is None:
            out.append(line)
    return "\n".join(out)


def parse_fields(text):
    """'- 이름: 값' 줄들을 읽는다. 이름 뒤 괄호 설명은 무시. 값이 다음 줄로 이어지면 붙인다."""
    out, last, base = {}, None, None
    for line in text.splitlines():
        indent = len(line) - len(line.lstrip(" \t"))
        m = re.match(r"^\s*-\s*([^:：(]+?)\s*(\([^)]*\))?\s*[:：]\s*(.*)$", line)
        if m and base is None:
            base = indent  # 첫 항목의 들여쓰기가 기준
        if last and line.strip() and base is not None and indent >= base + 2:  # 목록 내용 시작 열(기호 "- " 뒤)보다 깊어야 하위 항목
            out[last] = (out[last] + "\n" + line.strip()).strip()  # 기준보다 깊은 줄은 앞 항목에 이어 붙임
            continue
        if m:
            last = m.group(1).strip()
            out[last] = m.group(3).strip()
        elif line.startswith("#"):
            last, base = None, None
    return out


def parse_topic(path):
    path = Path(path)
    text = path.read_text("utf-8")
    title = next((l.lstrip("#").strip() for l in text.splitlines() if l.startswith("# ")), path.stem)
    raw = parse_fields(text)
    t = {"file": path.name, "name": path.stem, "title": title}
    for k, v in FIELD_KEYS.items():
        t[v] = raw.get(k, "")
    return t


def is_ready(topic):
    return topic["status"].strip() == "투입"


def load_ingested():
    f = ingested_file()
    return json.loads(f.read_text("utf-8")) if f.exists() else {}


def save_ingested(d):
    ingested_file().write_text(json.dumps(d, ensure_ascii=False, indent=2), "utf-8")


def list_new_topics():
    folder = blog_dir() / "글감"
    if not folder.exists():
        return []
    done = load_ingested()
    done_names = set(done) | {p.get("ieum_topic") for p in store.all_posts()}
    out = []
    for f in sorted(folder.glob("*.md")):
        if f.name.lower() == "readme.md":
            continue
        t = parse_topic(f)
        if is_ready(t) and t["name"] not in done_names:
            out.append(t)
    return out


def build_request(t):
    """글감 → (주제, 글의 방향). '넣지 말 것'은 금지로 분명히 적는다."""
    topic = t["title"] + (f" — {t['message']}" if t["message"] else "")
    parts = []
    if t["reader"]:
        parts.append(f"이 글의 독자: {t['reader']}. 블로그 기본 콘셉트보다 이 독자를 우선해서 쓴다.")
    if t["message"]:
        parts.append(f"핵심 메시지: {t['message']}")
    if t["must"]:
        parts.append(f"꼭 들어갈 내용: {t['must']}")
    if t["avoid"]:
        parts.append(f"절대 넣지 말 것(금지): {t['avoid']}")
    parts.append("실제 사람(내담자·상담 사례·실명)은 쓰지 않는다. 사례가 필요하면 지어낸 것임을 밝힌다. "
                 "확인 못 한 사실은 단정하지 않고 출처 없는 숫자는 넣지 않는다.")
    if t["links"]:
        parts.append(f"참고 링크: {t['links']}")
    if t["memo"]:
        parts.append(f"글쓴이 경험 메모(‘[직접 경험 추가 …]’ 자리 근처에 참고): {t['memo']}")
    return topic, "\n".join(parts)


def ingest(run_generate, log=print):
    """새 글감마다 글을 만들고 run_generate(pid, angle)를 부른다. 만든 글 id 목록을 돌려준다."""
    if not ingest_lock.acquire(blocking=False):
        log("이미 글감에서 초안을 만드는 중이에요.")
        return []
    try:
        if not pull():
            log("claude-settings 최신 내용을 못 받았어요(인터넷 확인). 가진 글감으로 진행합니다.")
        made = []
        for t in list_new_topics():
            topic, angle = build_request(t)
            post = store.new_post(topic)
            post.update({"ieum_topic": t["name"], "ieum_title": t["title"], "ieum_angle": angle})
            store.save(post)
            done = load_ingested()
            done[t["name"]] = {"post": post["id"], "at": store.now()}
            save_ingested(done)
            log(f"글감 '{t['title']}' → 초안 작성 시작")
            made.append(post["id"])
            run_generate(post["id"], angle)
        if not made:
            log("새로 '상태: 투입'인 글감이 없어요.")
        return made
    finally:
        ingest_lock.release()


# ------------------------------------------------------------ (b) 초안 내보내기
def content_hash(post):
    data = json.dumps([post.get("title", ""), post.get("body", ""), post.get("tags", []),
                       [im.get("file", "") for im in post.get("images", [])]], ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()[:16]


def placeholder_lines(body):
    out = []
    paras = [p for p in re.split(r"\n\s*\n", body) if p.strip()]
    for i, p in enumerate(paras, 1):
        for m in re.finditer(r"\[직접 경험 추가[^\]]*\]", p):
            out.append(f"- {i}번째 문단: {m.group(0)}")
    return out or ["- 없음"]


def draft_markdown(post):
    tags = " ".join("#" + t.lstrip("#").replace(" ", "") for t in post.get("tags", []))
    srcs = []
    for s in post.get("sources", []):
        if isinstance(s, dict):
            srcs.append(f"- [{s.get('title') or s.get('url', '')}]({s.get('url', '')})")
        elif s:
            srcs.append(f"- {s}")
    return "\n".join([
        f"# {post.get('title', '')}",
        f"- 글감: {post['ieum_topic']}.md",
        "- 상태: 초안",
        f"- 작성: {config.CLAUDE_MODEL} · {store.now()}",
        f"- 태그: {tags}",
        "## 본문",
        post.get("body", "").rstrip(),
        "## 직접 경험 채울 곳",
        *placeholder_lines(post.get("body", "")),
        "## 출처",
        *(srcs or ["- 없음"]),
        "",
    ])


def memo_line(post, revised=False):
    kind = "글 초안(수정본)" if revised else "글 초안"
    return (f"## {today()} · 콘텐츠팀 → 총괄 · {kind} · 상태: 새 메모 — "
            f"{post.get('title', '')}, 이음랩/블로그/초안/{post['ieum_topic']}.md")


def prepend_memo(line):
    """전달메모/총괄.md의 첫 '---' 줄(코드 블록 밖) 바로 밑에 넣는다. 없으면 맨 위."""
    f = settings_dir() / "전달메모" / "총괄.md"
    lines = f.read_text("utf-8").splitlines() if f.exists() else []
    at, fence = 0, False
    for i, l in enumerate(lines):
        if l.strip().startswith("```"):
            fence = not fence
        elif not fence and l.strip() == "---":
            at = i + 1
            break
    tail = [""] if at < len(lines) and lines[at].strip() else []
    lines[at:at] = ["", line] + tail
    f.write_text("\n".join(lines).rstrip("\n") + "\n", "utf-8")
    return f


def on_draft(post, log=print):
    """글이 초안(draft)이 되면 부른다. 글감에서 온 글만 내보낸다. 실패해도 예외를 내지 않는다."""
    if not post.get("ieum_topic") or post.get("status") != "draft":
        return False
    try:
        revised = bool(post.get("ieum_exported_at"))
        f = blog_dir() / "초안" / f"{post['ieum_topic']}.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(draft_markdown(post), "utf-8")
        post["ieum_exported_at"] = store.now()
        post["ieum_export_hash"] = content_hash(post)
        memo = prepend_memo(memo_line(post, revised))
        post["ieum_sync"] = "대기"
        store.save(post)
        ok = commit_push([f, memo], f"콘텐츠팀 초안: {post.get('title', '')}", log)
        post["ieum_sync"] = "완료" if ok else "실패"
        store.log(post, "초안을 이음랩/블로그/초안/에 올렸어요" if ok else "초안 파일은 만들었지만 올리기 실패(나중에 sync)")
        return ok
    except Exception as e:  # 글 작성은 막지 않는다
        log(f"초안 내보내기 실패: {e}")
        try:
            store.log(post, f"초안 내보내기 실패: {e}")
        except Exception:
            pass
        return False


def on_edit(post):
    """내용이 바뀌면 부른다: 대시보드 승인을 지운다(다시 눌러야 함)."""
    if post.get("dashboard_approved"):
        post["dashboard_approved"] = ""
        post["dashboard_approved_hash"] = ""


# ------------------------------------------------------------ (c) 승인 검사 · (d) 발행 방식
APPROVED_LINE = "- 상태: 승인"  # 승인 파일 상태 줄은 이 글자 그대로만 통과(검증계획 B5)


def parse_approval(name):
    folder = blog_dir() / "승인"
    fname = f"{name}.md"
    # 파일 이름은 대소문자·확장자까지 글자 그대로 같아야 한다(검증계획 B6). Windows는 exists()가 대소문자를 무시하므로 목록으로 대조.
    if not folder.is_dir() or fname not in {p.name for p in folder.iterdir() if p.is_file()}:
        return None
    f = folder / fname
    original = f.read_text("utf-8")
    text = visible_text(original)
    raw = parse_fields(text)
    status_lines = [l.lstrip(" \t") for l in text.split("\n") if re.match(r"^\s*-\s*상태\s*[:：]", l)]  # 앞 들여쓰기만 허용, 줄 끝 공백도 거부
    original_lines = {l.lstrip(" \t") for l in original.split("\n")}  # 주석을 지우기 전 원문 줄(줄 중간 주석·보이지 않는 문자 거부)
    if len(status_lines) != 1:
        raw["상태"] = "상태 칸이 하나가 아님"
    elif status_lines[0] != APPROVED_LINE or APPROVED_LINE not in original_lines:
        # 띄어쓰기·붙여쓰기·전각 콜론 등 정해진 글자와 다르면 거부
        raw["상태"] = f"정해진 글자 '{APPROVED_LINE}'와 다름: {status_lines[0]}"
    when = raw.get("성화 승인 시각", "")
    m = re.fullmatch(r"(\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*(\(성화 말[:：].*\))?\s*", when.strip())
    when_ok = ""
    if m:
        try:
            datetime.datetime.strptime(m.group(1), "%Y-%m-%d %H:%M")
            when_ok = m.group(1)
        except ValueError:
            pass
    how = raw.get("발행 방식", "").replace("(첫 3편은 임시저장만 가능)", "").strip()
    return {"글": raw.get("글", ""), "상태": raw.get("상태", "").strip(), "시각": when_ok, "방식": how}


def record_table(lines):
    """코드 블록 밖에서 정해진 머리(날짜…성화 확인 완료)와 구분선을 가진 첫 표의 (머리 줄, 마지막 줄) 번호."""
    fence = False
    for i, l in enumerate(lines):
        if l.strip().startswith("```"):
            fence = not fence
            continue
        if fence or not l.strip().startswith("|"):
            continue
        cells = [c.strip() for c in l.strip().strip("|").split("|")]
        nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
        if (cells and cells[0] == "날짜" and "성화 확인 완료" in cells and "글감 파일" in cells
                and re.fullmatch(r"\|?(\s*:?-+:?\s*\|)+\s*:?-*:?\s*\|?", nxt)):
            end = i + 1
            while end + 1 < len(lines) and lines[end + 1].strip().startswith("|"):
                end += 1
            return i, end
    return None


def confirmed_count():
    """발행기록 표에서 '방식=임시저장'이고 '성화 확인 완료' 칸이 완료인 글감 수(글감 기준 한 번씩)."""
    f = blog_dir() / "발행기록.md"
    if not f.exists():
        return 0
    lines = visible_text(f.read_text("utf-8")).splitlines()
    span = record_table(lines)
    if not span:
        return 0
    head = [c.strip() for c in lines[span[0]].strip().strip("|").split("|")]
    seen = set()
    for line in lines[span[0] + 2: span[1] + 1]:
        row = dict(zip(head, [c.strip() for c in line.strip().strip("|").split("|")]))
        how = next((v for k, v in row.items() if k.startswith("방식")), "")
        ok = row.get("성화 확인 완료", "")
        topic = row.get("글감 파일", "")
        if how == "임시저장" and ok in DONE_MARKS and topic:
            seen.add(topic.strip().lower())
    return len(seen)


class Refused(RuntimeError):
    pass


def guard(post, mode, log=print):
    """publisher.publish() 맨 앞. 두 승인이 모두 있어야 통과하고, 실제로 쓸 방식을 돌려준다."""
    def no(reason):
        log(f"{REFUSE} {reason}")
        raise Refused(f"{REFUSE} {reason}")

    name = post.get("ieum_topic")
    if not name:
        no("콘텐츠팀 글감에서 온 글이 아니라 총괄 승인 파일을 찾을 수 없어요. 글감으로 다시 만들어 주세요.")
    if not post.get("dashboard_approved") or post.get("dashboard_approved_hash") != content_hash(post):
        no("대시보드 승인이 없거나 승인 뒤 글이 바뀌었어요. 글 화면에서 다시 승인해 주세요.")
    if content_hash(post) in set(post.get("ieum_uploaded_hashes", [])) | {post.get("ieum_uploaded_hash")}:
        no("이 글(같은 내용)은 이미 네이버에 올렸어요. 두 번 올리지 않아요.")
    if not pull():
        no("claude-settings 최신 내용을 못 받아 승인 파일을 확인할 수 없어요(인터넷 확인 후 다시).")
    ap = parse_approval(name)
    if ap is None:
        no("총괄 승인 파일이 아직 없어요(이음랩/블로그/승인/" + name + ".md).")
    if ap["상태"] != "승인":
        no(f"승인 파일의 상태가 '승인'이 아니에요(지금: {ap['상태'] or '빈칸'}).")
    target = ap["글"].replace("\\", "/").strip().strip("`").strip()
    if not (target == f"이음랩/블로그/초안/{name}.md" or target == f"초안/{name}.md"):
        no("승인 파일이 가리키는 글이 이 글이 아니에요.")
    if not ap["시각"]:
        no("승인 파일에 '성화 승인 시각'이 없어요.")
    if ap["시각"] > datetime.datetime.now().strftime("%Y-%m-%d %H:%M"):
        no("승인 파일의 '성화 승인 시각'이 지금보다 미래예요. 총괄에게 확인해 주세요.")
    if "[직접 경험 추가" in post.get("body", ""):
        no("본문에 '[직접 경험 추가' 자리가 남아 있어요. 채우거나 지운 뒤 다시 승인해 주세요.")
    if not post.get("ieum_exported_at") or post.get("ieum_export_hash") != content_hash(post):
        no("총괄에게 보낸 초안과 지금 글이 달라요. 바뀐 초안이 다시 승인돼야 해요.")
    if post.get("ieum_sync") != "완료":
        no("고친 초안이 아직 총괄에게 올라가지 않았어요(올리기 실패). `python ieum_bridge.py sync` 뒤 다시 승인받아 주세요.")
    if ap["시각"] <= post["ieum_exported_at"]:
        no("성화 승인 시각이 마지막 초안보다 앞서요(같은 분 포함). 고친 초안을 다시 승인받아야 해요.")

    real = "draft"
    if mode == "publish":
        n = confirmed_count()
        if not auto_publish_on():
            log("자동 발행 설정(AUTO_PUBLISH)이 꺼져 있어 네이버 임시저장으로 올려요.")
        elif n < 3:
            log(f"성화 확인 완료가 {n}편뿐이라(3편 필요) 네이버 임시저장으로 올려요.")
        elif ap["방식"] != "자동 발행":
            log("승인 파일의 발행 방식이 '임시저장'이라 임시저장으로 올려요.")
        else:
            real = "publish"
    post["ieum_mode"] = real
    log(f"승인 확인 완료(성화 승인 {ap['시각']}) → {'바로 발행' if real == 'publish' else '네이버 임시저장'}")
    return real


# ------------------------------------------------------------ (e) 발행기록
RECORD_HEAD = ("| 날짜 | 제목 | 글감 파일 | 방식(임시저장/발행) | 네이버 링크 | 성화 확인 완료 | 2주 뒤 반응 점검 |\n"
               "|---|---|---|---|---|---|---|\n")


def record(post, mode, url, log=print):
    """네이버에 올린 뒤 발행기록 표에 한 줄. 확인 칸·반응 칸은 비워 둠(총괄·마케팅팀이 채움)."""
    if not post.get("ieum_topic"):
        return False
    try:
        f = blog_dir() / "발행기록.md"
        text = f.read_text("utf-8") if f.exists() else ""
        lines = text.splitlines()
        if not record_table(lines):
            lines += ([""] if text.strip() else []) + RECORD_HEAD.rstrip("\n").split("\n")
        how = "발행" if mode == "publish" else "임시저장"
        title = " ".join(post.get("title", "").split()).replace("|", "／")
        row = f"| {today()} | {title} | {post['ieum_topic']}.md | {how} | {url or ''} |  |  |"
        end = record_table(lines)[1]
        lines.insert(end + 1, row)  # 표 바로 뒤(표 아래 설명이 있어도 표 안에)
        f.write_text("\n".join(lines) + "\n", "utf-8")
        ok = commit_push([f], f"콘텐츠팀 발행기록: {post.get('title', '')}", log)
        post["ieum_record_sync"] = "완료" if ok else "실패"
        return ok
    except Exception as e:
        log(f"발행기록 쓰기 실패: {e}")
        post["ieum_record_sync"] = "실패"
        return False


# ------------------------------------------------------------ 다시 올리기 · 상태
def sync(log=print):
    """올리기 실패한 것(초안·기록)을 다시 push. 새 AI 호출이나 메모 중복은 만들지 않는다."""
    pending = [p for p in store.all_posts()
               if p.get("ieum_sync") in ("실패", "대기") or p.get("ieum_record_sync") == "실패"]
    if not pending:
        log("다시 올릴 것이 없어요.")
        return True
    files = [blog_dir() / "초안" / f"{p['ieum_topic']}.md" for p in pending if p.get("ieum_topic")]
    files += [blog_dir() / "발행기록.md", settings_dir() / "전달메모" / "총괄.md"]
    ok = commit_push(files, "콘텐츠팀: 다시 올리기", log)
    if ok:
        for p in pending:
            p["ieum_sync"] = "완료" if p.get("ieum_sync") in ("실패", "대기") else p.get("ieum_sync")
            p["ieum_record_sync"] = "완료" if p.get("ieum_record_sync") == "실패" else p.get("ieum_record_sync")
            store.save(p)
        log(f"{len(pending)}편 다시 올림")
    return ok


def status(log=print):
    folder = blog_dir() / "글감"
    for f in sorted(folder.glob("*.md")) if folder.exists() else []:
        if f.name.lower() != "readme.md":
            t = parse_topic(f)
            log(f"글감 {t['file']}: 상태 {t['status'] or '빈칸'}")
    log(f"성화 확인 완료 {confirmed_count()}편 · AUTO_PUBLISH {'켜짐' if auto_publish_on() else '꺼짐'}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "ingest":
        import app
        ingest(app.job_generate)
    elif cmd == "sync":
        sync()
    elif cmd == "status":
        status()
    else:
        print(__doc__)
