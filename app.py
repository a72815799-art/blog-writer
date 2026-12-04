"""블로그 오토파일럿 - 승인 대시보드 (http://127.0.0.1:5050)."""
import json, re, threading, time, datetime, uuid, traceback
from flask import Flask, render_template, request, redirect, url_for, send_from_directory, flash
from markupsafe import Markup
import markdown as md
import store, trends, images
import ieum_bridge
import os, platform, subprocess
import config
from config import DATA, IMAGES_DIR, BASE, AUTO_DRAFT, AUTO_DRAFT_HOUR, AUTO_DRAFT_COUNT

app = Flask(__name__)
app.secret_key = "local-only"
TOPICS_FILE = DATA / "topics.json"
publish_lock = threading.Lock()
state = {"topics_busy": False, "naver_busy": False, "naver_msg": "", "naver_result": None}
DIAG_SHOT = DATA / "naver_check.png"


def bg(fn, *a):
    threading.Thread(target=fn, args=a, daemon=True).start()


def load_topics():
    if TOPICS_FILE.exists():
        return json.loads(TOPICS_FILE.read_text("utf-8"))
    return {"updated": "", "candidates": [], "topics": [], "errors": []}


# ------------------------------------------------------------ 작업
def job_topics():
    import writer
    state["topics_busy"] = True
    try:
        cands, errs = trends.collect(config.niches())
        try:
            topics = writer.recommend_topics(cands)
        except Exception as e:
            topics, errs = [], errs + [f"주제 추천 실패: {e}"]
        TOPICS_FILE.write_text(json.dumps({"updated": store.now(), "candidates": cands, "topics": topics,
                                           "errors": errs}, ensure_ascii=False, indent=2), "utf-8")
    finally:
        state["topics_busy"] = False
    return topics


def job_generate(pid, angle=""):
    import writer
    post = store.get(pid)
    try:
        store.log(post, "자료 조사 시작 (웹 검색)")
        news = []
        try:
            news = trends.naver_news(post["topic"])
        except Exception:
            pass
        notes = writer.research(post["topic"], news)
        store.log(post, "본문 작성 중")
        data = writer.write_post(post["topic"], notes, angle or post.get("ieum_angle", ""))
        post.update({k: data[k] for k in ("title", "summary", "body", "tags", "sources")})
        post["images"] = [dict(im, file="") for im in data["images"]]
        post["notes"] = notes
        post["status"] = "draft"
        ieum_bridge.on_edit(post)
        store.log(post, "초안 완성 - 검토해 주세요")
    except Exception as e:
        post["status"] = "failed"
        store.log(post, f"작성 실패: {e}")
        return
    ieum_bridge.on_draft(post, lambda m: store.log(post, m))


def job_revise(pid, instruction):
    import writer
    post = store.get(pid)
    prev = post["status"]
    post["status"] = "generating"
    store.log(post, f"수정 요청: {instruction}")
    try:
        data = writer.revise_post(post, instruction)
        files = {im["marker"]: im.get("file", "") for im in post["images"]}
        post.update({k: data[k] for k in ("title", "summary", "body", "tags")})
        post["images"] = [dict(im, file=files.get(im["marker"], "")) for im in data["images"]]
        ieum_bridge.on_edit(post)
        store.log(post, "수정 완료")
    except Exception as e:
        store.log(post, f"수정 실패: {e}")
    post["status"] = prev if prev not in ("generating", "approved", "publishing", "saved") else "draft"
    store.save(post)
    ieum_bridge.on_draft(post, lambda m: store.log(post, m))


def job_publish(pid, mode):
    import publisher
    with publish_lock:
        post = store.get(pid)
        if not post or post["status"] != "approved":
            return  # 두 번 눌렀거나 이미 처리됨
        post["status"] = "publishing"
        post["ieum_mode"] = ""
        store.save(post)
        try:
            url = publisher.publish(post, mode=mode, log=lambda m: store.log(post, m))
            used = post.get("ieum_mode") or "draft"
            post["status"] = "published" if used == "publish" else "saved"
            post["url"] = url
            post["published"] = store.now()
            post["ieum_uploaded_hash"] = ieum_bridge.content_hash(post)
            post.setdefault("ieum_uploaded_hashes", []).append(post["ieum_uploaded_hash"])
            store.log(post, f"완료 ({'발행' if used == 'publish' else '네이버 임시저장'}) {url}")
            ieum_bridge.record(post, used, url, lambda m: store.log(post, m))
        except Exception as e:
            post["status"] = "draft" if isinstance(e, ieum_bridge.Refused) else "failed"
            store.log(post, f"발행 안 됨: {e}")
            traceback.print_exc()
        finally:
            post["dashboard_approved"] = ""
            post["dashboard_approved_hash"] = ""
            store.save(post)


def job_naver(kind):
    """네이버 로그인·연결 테스트. 부르는 쪽(naver 라우트)이 publish_lock을 잡아 두고, 여기서 끝날 때 푼다.
    발행·임시저장과 같은 잠금을 써서 크롬(같은 로그인 폴더)이 한 번에 하나만 열린다."""
    say = lambda m: state.update(naver_msg=m)
    try:
        import publisher
        if kind == "login":
            ok = publisher.login(log=say)
            state["naver_msg"] = "네이버 로그인 완료 ✅" if ok else "로그인이 확인되지 않았습니다. 다시 시도해 주세요."
        else:
            DIAG_SHOT.unlink(missing_ok=True)  # 이전 캡처는 지운다(새 점검 결과만 보이게)
            r = publisher.diagnose(DIAG_SHOT, log=say)
            all_ok = bool(not r.get("error") and r.get("login") and r.get("editor")
                          and len(r.get("items", [])) == len(publisher.CHECKS) and all(i["ok"] for i in r["items"]))
            r["all_ok"] = all_ok  # 위 안내와 아래 '모두 정상' 문구가 같은 판정을 쓴다
            state.update(naver_result=r,
                         naver_msg="점검 완료" if all_ok else "점검 끝 — ❌ 항목이 있어요(아래 표 확인)")
    except Exception as e:
        state["naver_msg"] = f"오류: {e}"
    finally:
        state["naver_busy"] = False
        publish_lock.release()


def auto_draft_loop():
    """매일 지정 시각에 추천 주제로 초안 자동 생성 (발행은 반드시 승인 후)."""
    last = None
    while True:
        now = datetime.datetime.now()
        if now.hour == AUTO_DRAFT_HOUR and last != now.date():
            last = now.date()
            try:
                topics = job_topics()
                for t in topics[:AUTO_DRAFT_COUNT]:
                    p = store.new_post(t["keyword"] + " - " + t["title_idea"])
                    job_generate(p["id"])
            except Exception as e:
                print("자동 초안 실패:", e)
        time.sleep(60)


# ------------------------------------------------------------ 화면
@app.template_filter("render")
def render_body(post):
    files = {im["marker"]: im.get("file") for im in post.get("images", [])}
    def img(m):
        f = files.get(int(m.group(1)))
        return (f'\n\n<img src="/images/{f}" class="pv">\n\n' if f
                else f'\n\n<div class="ph">🖼 이미지 {m.group(1)} 자리 (아직 없음)</div>\n\n')
    body = re.sub(r"\{\{IMG:(\d+)\}\}", img, post.get("body", ""))
    return Markup(md.markdown(body, extensions=["tables", "sane_lists"]))


@app.context_processor
def ctx():
    return {"STATUSES": store.STATUSES, "BLOG_ID": config.blog_id(), "gpt_ok": images.available(),
            "key_ok": config.env("ANTHROPIC_API_KEY").startswith("sk-"), "VERSION": config.VERSION}


SECRET = {"ANTHROPIC_API_KEY", "NAVER_CLIENT_SECRET", "OPENAI_API_KEY"}


def mask(v):
    return (v[:12] + "••••••••" + v[-4:]) if len(v) > 20 else ("••••" if v else "")


@app.route("/settings", methods=["GET", "POST"])
def settings():
    import writer
    result = None
    if request.method == "POST":
        vals = {}
        for k in config.EDITABLE:
            v = request.form.get(k, "").strip()
            if k in SECRET and not v:
                continue  # 비워두면 기존 값 유지
            vals[k] = "".join(v.split()) if k in SECRET else v
        config.save_settings(vals)
        err = writer.check_key()
        result = ("ok", "저장 완료! Claude API 키 연결 확인 성공 ✅") if not err else ("err", "저장했지만 키 확인 실패: " + err)
    cur = {k: config.env(k) for k in config.EDITABLE}
    shown = {k: (mask(v) if k in SECRET else v) for k, v in cur.items()}
    return render_template("settings.html", cur=shown, result=result, folder=str(BASE), env_file=str(config.ENV_FILE),
                           naver=state, shot=DIAG_SHOT.exists(), busy=state["naver_busy"])


@app.post("/naver/<kind>")
def naver(kind):
    # 발행·임시저장·다른 네이버 작업이 돌고 있으면 무시(크롬 하나만). 잠금은 job_naver가 끝날 때 푼다.
    if kind in ("login", "test") and publish_lock.acquire(blocking=False):
        state.update(naver_busy=True, naver_msg="크롬 창을 여는 중…", naver_result=None)
        try:
            bg(job_naver, kind)
        except Exception as e:  # 작업을 시작하지 못하면 잠금을 바로 푼다
            state.update(naver_busy=False, naver_msg=f"오류: {e}")
            publish_lock.release()
    return redirect(url_for("settings") + "#naver")


@app.route("/naver/shot")
def naver_shot():
    return send_from_directory(DATA, DIAG_SHOT.name, max_age=0)


@app.post("/open-folder")
def open_folder():
    try:
        if platform.system() == "Windows":
            os.startfile(str(BASE))
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", str(BASE)])
    except Exception as e:
        flash(f"폴더 열기 실패: {e}")
    return redirect(url_for("settings"))


@app.route("/")
def index():
    if not config.env("ANTHROPIC_API_KEY").startswith("sk-"):
        return redirect(url_for("settings"))
    posts = store.all_posts()
    week_ago = (datetime.datetime.now() - datetime.timedelta(days=7)).strftime("%Y-%m-%d")
    stats = {"total": sum(p["status"] == "published" for p in posts),
             "week": sum(p["status"] == "published" and p.get("published", "") >= week_ago for p in posts),
             "pending": sum(p["status"] == "draft" for p in posts)}
    busy = state["topics_busy"] or any(p["status"] in ("generating", "publishing") for p in posts)
    return render_template("index.html", posts=posts, t=load_topics(), busy=busy,
                           topics_busy=state["topics_busy"], stats=stats, auto=AUTO_DRAFT)


@app.post("/topics/refresh")
def topics_refresh():
    if not state["topics_busy"]:
        bg(job_topics)
    flash("이슈 수집과 주제 추천을 시작했습니다. 1~2분 걸립니다.")
    return redirect(url_for("index"))


@app.post("/ieum/ingest")
def ieum_ingest():
    if ieum_bridge.ingest_lock.locked():
        flash("이미 글감에서 초안을 만드는 중이에요.")
        return redirect(url_for("index"))
    new = ieum_bridge.list_new_topics()
    if not new:
        flash("새로 '상태: 투입'인 글감이 없어요(최신 내용을 받은 뒤 다시 보려면 잠시 뒤 다시 눌러 주세요).")
    else:
        flash(f"글감 {len(new)}개로 초안 작성을 시작했습니다. 한 편에 2~4분 걸립니다.")
    bg(ieum_bridge.ingest, job_generate)
    return redirect(url_for("index"))


@app.post("/generate")
def generate():
    topic = request.form.get("topic", "").strip()
    if not topic:
        return redirect(url_for("index"))
    p = store.new_post(topic)
    bg(job_generate, p["id"], request.form.get("angle", "").strip())
    flash(f"'{topic}' 글 작성을 시작했습니다. 2~4분 걸립니다.")
    return redirect(url_for("index"))


@app.route("/post/<pid>")
def post_view(pid):
    post = store.get(pid)
    if not post:
        return redirect(url_for("index"))
    import publisher
    return render_template("post.html", p=post, todo=publisher.unfilled_placeholders(post),
                           busy=post["status"] in ("generating", "publishing"))


def locked(post):
    """승인·발행 중에는 글을 바꾸지 못하게 한다(올리는 내용과 화면 내용이 어긋나지 않게)."""
    if post and post["status"] in ("approved", "publishing", "generating"):
        flash("지금은 승인·발행·작성 중이라 글을 바꿀 수 없어요. 끝난 뒤 다시 해 주세요.")
        return True
    return False


@app.post("/post/<pid>/save")
def post_save(pid):
    post = store.get(pid)
    if locked(post):
        return redirect(url_for("post_view", pid=pid))
    post["title"] = request.form["title"].strip()
    post["body"] = request.form["body"].replace("\r\n", "\n")
    post["tags"] = [t.strip().lstrip("#") for t in re.split(r"[,\n]", request.form["tags"]) if t.strip()]
    markers = {int(x) for x in re.findall(r"\{\{IMG:(\d+)\}\}", post["body"])}
    have = {im["marker"] for im in post["images"]}
    for m in sorted(markers - have):
        post["images"].append({"marker": m, "alt": "", "prompt": "", "file": ""})
    if post["status"] in ("failed", "saved") and post["body"]:
        post["status"] = "draft"
    ieum_bridge.on_edit(post)
    store.save(post)
    ieum_bridge.on_draft(post, lambda m: store.log(post, m))
    flash("저장했습니다.")
    return redirect(url_for("post_view", pid=pid))


@app.post("/post/<pid>/revise")
def post_revise(pid):
    ins = request.form.get("instruction", "").strip()
    if locked(store.get(pid)):
        return redirect(url_for("post_view", pid=pid))
    if ins:
        bg(job_revise, pid, ins)
        flash("AI 수정 중입니다…")
    return redirect(url_for("post_view", pid=pid))


@app.post("/post/<pid>/image/<int:marker>")
def post_image(pid, marker):
    post = store.get(pid)
    if locked(post):
        return redirect(url_for("post_view", pid=pid))
    im = next((i for i in post["images"] if i["marker"] == marker), None)
    if im is None:
        im = {"marker": marker, "alt": "", "prompt": "", "file": ""}
        post["images"].append(im)
    action = request.form.get("action")
    try:
        if action == "upload":
            f = request.files.get("file")
            if f and f.filename:
                ext = f.filename.rsplit(".", 1)[-1].lower()
                name = f"up_{uuid.uuid4().hex[:8]}.{ext}"
                f.save(IMAGES_DIR / name)
                im["file"] = name
        elif action == "gpt":
            im["prompt"] = request.form.get("prompt", im["prompt"])
            im["file"] = images.generate(im["prompt"])
        elif action == "remove":
            im["file"] = ""
        if post["status"] == "saved":
            post["status"] = "draft"
        ieum_bridge.on_edit(post)
        store.save(post)
        ieum_bridge.on_draft(post, lambda m: store.log(post, m))
        flash(f"이미지 {marker} 처리 완료")
    except Exception as e:
        flash(f"이미지 오류: {e}")
    return redirect(url_for("post_view", pid=pid) + f"#img{marker}")


@app.post("/post/<pid>/approve")
def post_approve(pid):
    import publisher
    post = store.get(pid)
    if not post:
        flash("없는 글이에요. 목록에서 다시 골라 주세요.")
        return redirect(url_for("index"))
    if publisher.unfilled_placeholders(post):
        flash("'[직접 경험 추가 …]' 자리를 채우거나 지운 뒤 승인해 주세요.")
        return redirect(url_for("post_view", pid=pid))
    if post["status"] not in ("draft", "saved", "failed") or not post.get("body"):
        flash("지금 상태에서는 승인할 수 없어요(작성 중·발행 중이거나 이미 승인됨).")
        return redirect(url_for("post_view", pid=pid))
    mode = request.form.get("mode", "draft")
    if mode not in ("draft", "publish"):
        mode = "draft"
    post["status"] = "approved"
    post["dashboard_approved"] = store.now()
    post["dashboard_approved_hash"] = ieum_bridge.content_hash(post)
    store.log(post, f"대시보드 승인 ({'바로 발행 요청' if mode == 'publish' else '네이버 임시저장'}) — 총괄 승인 파일 확인 뒤 진행")
    bg(job_publish, pid, mode)
    flash("대시보드 승인을 받았어요. 총괄 승인 파일을 확인한 뒤, 확인되면 크롬 창이 열려 자동 입력이 진행돼요(창을 건드리지 마세요). 결과는 아래 작업 기록에서 보세요.")
    return redirect(url_for("post_view", pid=pid))


@app.post("/post/<pid>/retry")
def post_retry(pid):
    post = store.get(pid)
    if post["status"] in ("generating", "publishing", "approved"):
        return redirect(url_for("index"))
    post["status"] = "generating"
    ieum_bridge.on_edit(post)
    store.log(post, "다시 작성")
    bg(job_generate, pid)
    return redirect(url_for("index"))


@app.post("/post/<pid>/delete")
def post_delete(pid):
    store.delete(pid)
    return redirect(url_for("index"))


@app.route("/images/<path:name>")
def image_file(name):
    return send_from_directory(IMAGES_DIR, name)


PORT = 5050


def port_busy(port):
    import socket
    with socket.socket() as so:
        return so.connect_ex(("127.0.0.1", port)) == 0


if __name__ == "__main__":
    import webbrowser
    if port_busy(PORT):
        print("\n[오류] 이전 프로그램이 아직 켜져 있어 시작할 수 없습니다.")
        print("       PC를 다시 시작한 뒤 바탕화면 아이콘으로 실행해 주세요.\n")
        raise SystemExit(1)
    if AUTO_DRAFT:
        bg(auto_draft_loop)
    url = f"http://127.0.0.1:{PORT}"
    print(f"블로그 오토파일럿 버전 {config.VERSION}")
    print("대시보드:", url)
    threading.Timer(2.0, lambda: webbrowser.open(url)).start()
    app.run(host="127.0.0.1", port=PORT, debug=False)
