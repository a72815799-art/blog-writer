"""키·로그인 정보 검사. 값은 절대 화면에 내지 않고 '걸린 파일 이름'과 개수만 돌려준다.

검사 대상: 이 저장소의 지금 파일 + 모든 커밋 이력, 그리고 claude-settings의 이음랩/블로그/ (읽기만).
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SETTINGS_BLOG = Path("C:/projects/claude-settings/이음랩/블로그")

PATTERNS = {
    "Anthropic 키(sk-ant-)": r"sk-ant-[A-Za-z0-9_\-]{20,}",
    "sk- 키 모양(20자 이상)": r"sk-[A-Za-z0-9_\-]{20,}",
    "환경변수에 값 들어감": r"(ANTHROPIC_API_KEY|NAVER_CLIENT_SECRET|NAVER_CLIENT_ID|OPENAI_API_KEY)[ \t]*=[ \t]*['\"]?[A-Za-z0-9_\-]{8,}",
    "네이버 로그인 쿠키 값": r"NID_(AUT|SES)[\"']?[ \t]*[=:][ \t]*[\"']?[A-Za-z0-9+/=_\-]{10,}",
}
# 이름에 이런 낱말이 든 값은 테스트용 가짜로 보고 통과(파일 이름은 따로 '가짜 값' 목록에 남김)
FAKE_WORDS = ("test", "fake", "verify", "example", "dummy", "xxxx", "placeholder", "your")


def _git(*args):
    r = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    return r.stdout


SEQ = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ", "abcdefghijklmnopqrstuvwxyz", "0123456789" * 3)


def _looks_fake(v):
    """가짜 표시 낱말이 있거나, 끝부분이 ABCD…·0123…처럼 차례대로 이어진 글자·한 글자 반복이면 가짜로 본다."""
    if any(w in v.lower() for w in FAKE_WORDS):
        return True
    tail = re.split(r"[-_=:\s'\"]", v)[-1]
    return len(tail) >= 8 and (len(set(tail)) == 1 or any(tail in s for s in SEQ))


def _classify(text):
    real, fake = set(), set()
    for name, pat in PATTERNS.items():
        for m in re.finditer(pat, text):
            v = m.group(0).lower()
            (fake if _looks_fake(m.group(0)) else real).add(name)
    return real, fake


def scan_repo():
    """지금 파일 + 모든 커밋. {'real': {파일: [종류]}, 'fake': {...}}"""
    real, fake = {}, {}
    revs = _git("rev-list", "--all").split()
    # 같은 내용(blob)은 한 번만 읽는다
    blobs = {}
    for rev in revs:
        for line in _git("ls-tree", "-r", rev).splitlines():
            meta, path = line.split("\t", 1)
            blobs.setdefault(meta.split()[2], set()).add(path)
    for blob, paths in blobs.items():
        text = _git("cat-file", "-p", blob)
        r, f = _classify(text)
        for p in paths:
            if r:
                real.setdefault(p, set()).update(r)
            if f:
                fake.setdefault(p, set()).update(f)
    # 지금 작업 폴더의 추적 안 된 verify/ 파일도(커밋 전 검사)
    for p in (ROOT / "verify").glob("*.py"):
        r, f = _classify(p.read_text("utf-8"))
        rel = "verify/" + p.name
        if r:
            real.setdefault(rel, set()).update(r)
        if f:
            fake.setdefault(rel, set()).update(f)
    return real, fake


def tracked_private():
    """추적 중이면 안 되는 파일: .env, data/ 아래 전부(browser_profile 포함)."""
    out = [l for l in _git("ls-files", "--", ".env", "data").splitlines() if l]
    out += [l for l in _git("ls-files").splitlines()
            if re.search(r"(^|/)\.env(\.|$)", l) and not l.endswith(".env.example")
            or "browser_profile" in l or l.endswith(("Login Data", "Cookies", "Local State"))]
    return sorted(set(out))


def scan_settings_blog():
    real, fake = {}, {}
    if not SETTINGS_BLOG.exists():
        return None, None
    for p in SETTINGS_BLOG.rglob("*"):
        if p.is_file():
            r, f = _classify(p.read_text("utf-8", errors="replace"))
            rel = str(p.relative_to(SETTINGS_BLOG.parent.parent)).replace("\\", "/")
            if r:
                real[rel] = r
            if f:
                fake[rel] = f
    return real, fake


def run():
    real, fake = scan_repo()
    priv = tracked_private()
    sreal, sfake = scan_settings_blog()
    return {"저장소_걸림": {k: sorted(v) for k, v in real.items()},
            "저장소_가짜값": {k: sorted(v) for k, v in fake.items()},
            "추적중_비밀파일": priv,
            "블로그폴더_걸림": None if sreal is None else {k: sorted(v) for k, v in sreal.items()},
            "블로그폴더_가짜값": None if sfake is None else {k: sorted(v) for k, v in sfake.items()}}


if __name__ == "__main__":
    import json
    print(json.dumps(run(), ensure_ascii=False, indent=2))
