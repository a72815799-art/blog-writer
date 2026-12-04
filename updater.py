"""프로그램 내 업데이트: 새 버전 zip을 받아 프로그램 폴더에 덮어쓰고 재시작.

.env(API 키), data/(초안·로그인 정보), venv/(설치된 프로그램)는 건드리지 않는다.
"""
import hashlib, os, subprocess, sys, threading, zipfile
from pathlib import PurePosixPath
from config import BASE

KEEP = {".env", "data", "venv", ".git"}


class UpdateError(Exception):
    pass


def _root_prefix(names):
    """zip 안에서 app.py가 있는 폴더(프로그램 루트)를 찾는다."""
    cands = [n[: -len("app.py")] for n in names if n == "app.py" or n.endswith("/app.py")]
    if not cands:
        raise UpdateError("블로그 오토파일럿 업데이트 파일이 아닙니다 (app.py 없음).")
    return min(cands, key=len)


def read_version(src):
    import re
    m = re.search(r'^VERSION\s*=\s*"([^"]+)"', src, re.M)
    return m.group(1) if m else "?"


def apply_zip(path):
    """zip을 검사하고 덮어쓴다. (새 버전, 바뀐 파일 수, requirements 변경 여부) 반환."""
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        raise UpdateError("zip 파일이 아니거나 손상되었습니다. 파일을 다시 받아 주세요.")
    with zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        prefix = _root_prefix(names)
        files = {}
        for n in names:
            if not n.startswith(prefix):
                continue
            rel = PurePosixPath(n[len(prefix):])
            if rel.is_absolute() or ".." in rel.parts or not rel.parts:
                raise UpdateError("업데이트 파일에 잘못된 경로가 있습니다.")
            if rel.parts[0] in KEEP or rel.suffix == ".zip" or "__pycache__" in rel.parts:
                continue
            files[str(rel)] = zf.read(n)
    new_cfg = files.get("config.py", b"").decode("utf-8", "ignore")
    version = read_version(new_cfg)
    old_req = (BASE / "requirements.txt").read_bytes() if (BASE / "requirements.txt").exists() else b""
    changed = 0
    for rel, data in files.items():
        dest = BASE / rel
        if dest.exists() and dest.read_bytes() == data:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".new")
        tmp.write_bytes(data)
        os.replace(tmp, dest)
        changed += 1
    req_changed = hashlib.sha1(old_req).digest() != hashlib.sha1(files.get("requirements.txt", old_req)).digest()
    return version, changed, req_changed


def install_requirements():
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", str(BASE / "requirements.txt")],
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise UpdateError("추가 프로그램 설치 실패: " + (r.stderr or r.stdout)[-400:])


def restart(delay=1.5):
    """새 프로세스로 다시 시작하고 현재 프로세스는 종료."""
    def go():
        env = dict(os.environ, BLOG_NO_BROWSER="1", BLOG_WAIT_PORT="1")
        kw = {"cwd": str(BASE), "env": env}
        if os.name == "nt":
            kw["creationflags"] = subprocess.CREATE_NEW_CONSOLE
        subprocess.Popen([sys.executable, str(BASE / "app.py")], **kw)
        os._exit(0)
    threading.Timer(delay, go).start()
