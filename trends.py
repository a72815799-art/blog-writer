"""실시간 이슈 수집: Google 트렌드(한국) RSS + 네이버 뉴스 검색 API(선택)."""
import xml.etree.ElementTree as ET
import requests
from config import env

UA = {"User-Agent": "Mozilla/5.0 (blog-autopilot)"}
NS = {"ht": "https://trends.google.com/trending/rss"}

def google_trends_kr(limit=20):
    """구글 트렌드 한국 급상승 검색어."""
    r = requests.get("https://trends.google.com/trending/rss?geo=KR", headers=UA, timeout=15)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for item in root.iter("item"):
        title = item.findtext("title", "").strip()
        traffic = item.findtext("ht:approx_traffic", "", NS)
        news = [n.findtext("ht:news_item_title", "", NS) for n in item.findall("ht:news_item", NS)]
        out.append({"keyword": title, "traffic": traffic, "news": [n for n in news if n][:3],
                    "source": "Google 트렌드"})
        if len(out) >= limit:
            break
    return out

def naver_news(query, display=5):
    """네이버 뉴스 검색 (API 키가 있을 때만)."""
    cid, sec = env("NAVER_CLIENT_ID"), env("NAVER_CLIENT_SECRET")
    if not (cid and sec):
        return []
    r = requests.get("https://openapi.naver.com/v1/search/news.json",
                     params={"query": query, "display": display, "sort": "date"},
                     headers={"X-Naver-Client-Id": cid,
                              "X-Naver-Client-Secret": sec}, timeout=15)
    r.raise_for_status()
    strip = lambda s: s.replace("<b>", "").replace("</b>", "").replace("&quot;", '"').replace("&amp;", "&")
    return [{"title": strip(i["title"]), "desc": strip(i["description"]), "link": i["originallink"] or i["link"],
             "date": i["pubDate"]} for i in r.json().get("items", [])]

def niche_news(niches, per=3):
    """블로그 관심 분야별 최신 뉴스 헤드라인 (네이버 API)."""
    out = []
    for n in niches:
        try:
            items = naver_news(n, per)
        except Exception:
            items = []
        if items:
            out.append({"keyword": n, "traffic": "", "news": [i["title"] for i in items],
                        "source": "네이버 뉴스"})
    return out

def collect(niches):
    candidates, errors = [], []
    try:
        candidates += google_trends_kr()
    except Exception as e:
        errors.append(f"Google 트렌드 수집 실패: {e}")
    candidates += niche_news(niches)
    return candidates, errors
