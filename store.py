"""글 초안 저장소 (data/posts/*.json)."""
import json, uuid, datetime
from config import POSTS_DIR

STATUSES = {"generating": "작성 중", "draft": "검토 대기", "approved": "승인됨(발행 대기)",
            "publishing": "발행 중", "saved": "네이버 임시저장됨", "published": "발행 완료", "failed": "실패"}

def now():
    return datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

def new_post(topic):
    post = {"id": uuid.uuid4().hex[:10], "topic": topic, "status": "generating", "created": now(),
            "title": "", "summary": "", "body": "", "tags": [], "images": [], "sources": [],
            "log": [], "url": ""}
    save(post)
    return post

def save(post):
    post["updated"] = now()
    (POSTS_DIR / f"{post['id']}.json").write_text(json.dumps(post, ensure_ascii=False, indent=2), "utf-8")

def get(pid):
    p = POSTS_DIR / f"{pid}.json"
    return json.loads(p.read_text("utf-8")) if p.exists() else None

def all_posts():
    posts = [json.loads(p.read_text("utf-8")) for p in POSTS_DIR.glob("*.json")]
    return sorted(posts, key=lambda x: x.get("created", ""), reverse=True)

def log(post, msg):
    post.setdefault("log", []).append(f"[{now()}] {msg}")
    save(post)

def delete(pid):
    p = POSTS_DIR / f"{pid}.json"
    if p.exists():
        p.unlink()
