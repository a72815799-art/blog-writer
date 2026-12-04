"""네이버 블로그 자동 발행 (Playwright 브라우저 자동화).

네이버는 블로그 글쓰기 공식 API를 제공하지 않아서, 실제 크롬 창을 띄워
스마트에디터 ONE에 제목/본문/이미지/태그를 입력하고 발행 버튼을 누릅니다.
처음 한 번은 `python publisher.py login` 으로 직접 로그인해 두어야 합니다.

네이버가 에디터 화면을 바꾸면 아래 SEL 의 선택자만 고치면 됩니다.
"""
import os, re, sys, time, platform
import markdown as md
from playwright.sync_api import sync_playwright, TimeoutError as PWTimeout
from config import blog_id, PROFILE_DIR, IMAGES_DIR

SEL = {
    "popup_cancel": "button.se-popup-button-cancel",          # '작성 중인 글이 있습니다' → 취소
    "help_close": "button.se-help-panel-close-button",
    "title": ".se-documentTitle .se-text-paragraph, .se-title-text .se-text-paragraph",
    "body": ".se-component.se-text .se-text-paragraph",
    "content_root": ".se-content",
    "image_btn": "button.se-image-toolbar-button",
    "image_done": ".se-component.se-image",
    "publish_btn": "button[class*='publish_btn']",
    "tag_input": "#tag-input, input[class*='tag_input']",
    "confirm_btn": "button[class*='confirm_btn']",
    "save_btn": "button[class*='save_btn']",
}
MOD = "Meta" if platform.system() == "Darwin" else "Control"
IMG_RE = re.compile(r"^\s*\{\{IMG:(\d+)\}\}\s*$", re.M)


def split_blocks(post):
    """본문을 [('html', ...), ('img', 파일경로), ...] 순서로 분리."""
    files = {im["marker"]: im.get("file") for im in post.get("images", [])}
    blocks, pos = [], 0
    for m in IMG_RE.finditer(post["body"]):
        txt = post["body"][pos:m.start()].strip()
        if txt:
            blocks.append(("html", to_html(txt)))
        f = files.get(int(m.group(1)))
        if f and (IMAGES_DIR / f).exists():
            blocks.append(("img", str(IMAGES_DIR / f)))
        pos = m.end()
    rest = post["body"][pos:].strip()
    if rest:
        blocks.append(("html", to_html(rest)))
    return blocks


def to_html(text):
    # '직접 경험 추가' 자리가 남아 있으면 발행 전에 막는다 (publish()에서 확인)
    return md.markdown(text, extensions=["tables", "sane_lists"])


def unfilled_placeholders(post):
    return re.findall(r"\[직접 경험 추가[^\]]*\]", post["body"])


def _browser(p):
    ctx = p.chromium.launch_persistent_context(str(PROFILE_DIR), headless=False, viewport={"width": 1400, "height": 900},
                                               locale="ko-KR", args=["--disable-blink-features=AutomationControlled"])
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin="https://blog.naver.com")
    return ctx


def login():
    with sync_playwright() as p:
        ctx = _browser(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto("https://nid.naver.com/nidlogin.login")
        print("열린 브라우저에서 네이버에 로그인하세요. ('로그인 상태 유지' 체크 권장)")
        for _ in range(600):
            if any(c["name"] == "NID_AUT" for c in ctx.cookies()):
                print("로그인 확인 완료! 이제 창을 닫아도 됩니다.")
                time.sleep(3)
                break
            time.sleep(1)
        ctx.close()


def _editor(page):
    """에디터가 iframe(mainFrame) 안에 있으면 그 frame을, 아니면 page를 반환."""
    for _ in range(40):
        for fr in [page] + page.frames:
            try:
                if fr.query_selector(SEL["content_root"]):
                    return fr
            except Exception:
                pass
        time.sleep(0.5)
    raise RuntimeError("글쓰기 에디터를 찾지 못했습니다. 로그인 상태를 확인하세요 (python publisher.py login).")


def _click_if(fr, sel, timeout=2500):
    try:
        fr.wait_for_selector(sel, timeout=timeout).click()
        return True
    except PWTimeout:
        return False


def _paste_html(page, fr, html):
    plain = re.sub(r"<[^>]+>", "", html)
    fr.evaluate("""async ([h, t]) => {
        await navigator.clipboard.write([new ClipboardItem({
            'text/html': new Blob([h], {type: 'text/html'}),
            'text/plain': new Blob([t], {type: 'text/plain'})})]);
    }""", [html, plain])
    page.keyboard.press(f"{MOD}+V")
    time.sleep(1.2)


def _upload_image(page, fr, path):
    before = len(fr.query_selector_all(SEL["image_done"]))
    with page.expect_file_chooser(timeout=10000) as fc:
        fr.click(SEL["image_btn"])
    fc.value.set_files(path)
    for _ in range(60):  # 업로드 완료 대기 (최대 30초)
        if len(fr.query_selector_all(SEL["image_done"])) > before:
            break
        time.sleep(0.5)
    time.sleep(1.5)
    page.keyboard.press("ArrowDown")  # 이미지 아래로 커서 이동
    page.keyboard.press("End")


def publish(post, mode="publish", log=print):
    """mode='publish' 바로 발행 / 'draft' 네이버 임시저장만 (발행 버튼은 직접 클릭)."""
    import ieum_bridge
    mode = ieum_bridge.guard(post, mode, log)  # 대시보드 승인 + 총괄 승인 파일, 둘 다 없으면 거부
    if unfilled_placeholders(post):
        raise RuntimeError("본문에 '[직접 경험 추가 ...]' 자리가 남아 있습니다. 내용을 채우거나 지운 뒤 승인하세요.")
    blocks = split_blocks(post)
    with sync_playwright() as p:
        ctx = _browser(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        log("글쓰기 화면 여는 중…")
        page.goto(f"https://blog.naver.com/{blog_id()}/postwrite", wait_until="domcontentloaded")
        if "nidlogin" in page.url:
            ctx.close()
            raise RuntimeError("네이버 로그인이 필요합니다: python publisher.py login")
        fr = _editor(page)
        time.sleep(2)
        _click_if(fr, SEL["popup_cancel"])
        _click_if(fr, SEL["help_close"], 1500)

        log("제목 입력")
        fr.click(SEL["title"])
        page.keyboard.type(post["title"], delay=15)

        log("본문 입력")
        fr.click(SEL["body"])
        for kind, val in blocks:
            if kind == "html":
                _paste_html(page, fr, val)
            else:
                log(f"이미지 업로드: {os.path.basename(val)}")
                _upload_image(page, fr, val)

        if mode == "draft":
            if not _click_if(fr, SEL["save_btn"], 5000):
                ctx.close()
                raise RuntimeError("네이버 임시저장 버튼을 찾지 못했어요. 네이버 화면이 바뀌었을 수 있어요.")
            log("네이버 임시저장 완료. 브라우저에서 확인 후 직접 발행하세요. (창은 2분 뒤 닫힘)")
            time.sleep(120)
            ctx.close()
            return ""

        log("발행 설정 (태그)")
        fr.click(SEL["publish_btn"])
        time.sleep(1.5)
        try:
            tag = fr.wait_for_selector(SEL["tag_input"], timeout=5000)
            for t in post.get("tags", [])[:10]:
                tag.click()
                page.keyboard.type(t.replace("#", "").replace(" ", ""), delay=20)
                page.keyboard.press("Enter")
                time.sleep(0.3)
        except PWTimeout:
            log("태그 입력란을 못 찾아 태그 없이 진행합니다.")
        fr.click(SEL["confirm_btn"])
        log("발행 버튼 클릭, 완료 대기…")
        url = ""
        for _ in range(60):
            if re.search(r"(logNo=|/\d{9,})", page.url) and "postwrite" not in page.url:
                url = page.url
                break
            time.sleep(0.5)
        time.sleep(2)
        ctx.close()
        if not url:
            raise RuntimeError("발행 완료 화면을 확인하지 못했습니다. 블로그에서 직접 확인하세요.")
        return url


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "login":
        login()
    else:
        print("사용법: python publisher.py login")
