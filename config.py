import os
from pathlib import Path
from dotenv import load_dotenv

VERSION = "1.6"
BASE = Path(__file__).resolve().parent
load_dotenv(BASE / ".env", override=True)

DATA = BASE / "data"
POSTS_DIR = DATA / "posts"
IMAGES_DIR = DATA / "images"
PROFILE_DIR = DATA / "browser_profile"
for d in (POSTS_DIR, IMAGES_DIR, PROFILE_DIR):
    d.mkdir(parents=True, exist_ok=True)

def env(key, default=""):
    return os.getenv(key, default).strip().strip('"').strip("'").strip()

ENV_FILE = BASE / ".env"
EDITABLE = ["ANTHROPIC_API_KEY", "NAVER_BLOG_ID", "BLOG_CONCEPT", "BLOG_NICHES",
            "NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET", "OPENAI_API_KEY"]


def save_settings(values):
    """.env 파일에 저장하고 즉시 적용 (재시작 불필요)."""
    from dotenv import set_key
    if not ENV_FILE.exists():
        ex = BASE / ".env.example"
        ENV_FILE.write_text(ex.read_text("utf-8") if ex.exists() else "", "utf-8")
    for k, v in values.items():
        v = v.replace("\n", " ").strip()
        set_key(str(ENV_FILE), k, v, quote_mode="never")
        os.environ[k] = v


def blog_id():
    return env("NAVER_BLOG_ID", "secondlife100")


def blog_concept():
    return env("BLOG_CONCEPT", "인생 2막을 준비하는 사람들을 위한 생활정보 블로그")


def niches():
    return [n.strip() for n in env("BLOG_NICHES", "은퇴,연금,건강,재테크").split(",") if n.strip()]


BLOG_ID = env("NAVER_BLOG_ID", "secondlife100")
BLOG_CONCEPT = env("BLOG_CONCEPT", "인생 2막을 준비하는 사람들을 위한 생활정보 블로그")
BLOG_NICHES = [n.strip() for n in env("BLOG_NICHES", "은퇴,연금,건강,재테크").split(",") if n.strip()]
CLAUDE_MODEL = env("CLAUDE_MODEL", "claude-opus-5-5")
NAVER_CLIENT_ID = env("NAVER_CLIENT_ID")
NAVER_CLIENT_SECRET = env("NAVER_CLIENT_SECRET")
OPENAI_API_KEY = env("OPENAI_API_KEY")
OPENAI_IMAGE_MODEL = env("OPENAI_IMAGE_MODEL", "gpt-image-1")
AUTO_DRAFT = env("AUTO_DRAFT", "false").lower() == "true"
AUTO_DRAFT_HOUR = int(env("AUTO_DRAFT_HOUR", "7") or 7)
AUTO_DRAFT_COUNT = int(env("AUTO_DRAFT_COUNT", "2") or 2)
