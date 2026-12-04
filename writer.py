"""Claude로 주제 추천 / 자료 조사 / 블로그 글 작성."""
import json
import anthropic
from config import CLAUDE_MODEL, env, blog_concept, niches


def _client():
    return anthropic.Anthropic(api_key=env("ANTHROPIC_API_KEY") or "missing")


def check_key():
    """API 키 연결 테스트. 성공하면 None, 실패하면 오류 메시지."""
    if not env("ANTHROPIC_API_KEY").startswith("sk-"):
        return "키가 비어 있거나 형식이 다릅니다. 'sk-'로 시작하는 키 전체를 붙여넣으세요."
    try:
        _client().models.retrieve(CLAUDE_MODEL)
        return None
    except anthropic.AuthenticationError:
        return ("Claude 서버가 이 키를 거부했습니다(401). platform.claude.com → API Keys 에서 "
                "[Create Key]로 새 키를 만들어, 만들 때 한 번만 보이는 키 전체를 복사해 붙여넣으세요.")
    except anthropic.APIConnectionError:
        return "Claude 서버에 연결하지 못했습니다. 인터넷 연결을 확인하세요."
    except anthropic.APIStatusError as e:
        return f"확인 중 오류: {e.status_code} {str(e)[:200]}"
BETAS = ["server-side-fallback-2026-07-01"]  # 거절 시 서버측 대체 모델로 자동 재시도
WEB_SEARCH = {"type": "web_search_20260209", "name": "web_search", "max_uses": 6,
              "user_location": {"type": "approximate", "country": "KR", "timezone": "Asia/Seoul"}}


class WriterError(Exception):
    pass


def _text(resp):
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


def _check(resp):
    if resp.stop_reason == "refusal":
        raise WriterError("모델이 이 주제의 작성을 거절했습니다. 다른 주제를 선택하세요.")
    if resp.stop_reason == "max_tokens":
        raise WriterError("응답이 너무 길어 잘렸습니다. 다시 시도하세요.")


def _create(**kw):
    if not env("ANTHROPIC_API_KEY").startswith("sk-"):
        raise WriterError("Claude API 키가 없습니다. 대시보드 오른쪽 위 [⚙ 설정]에서 키를 붙여넣으세요.")
    try:
        return _client().beta.messages.create(model=CLAUDE_MODEL, betas=BETAS, fallbacks="default", **kw)
    except anthropic.AuthenticationError:
        raise WriterError("Claude API 키가 거부되었습니다(401). [⚙ 설정]에서 키를 다시 붙여넣으세요.")
    except anthropic.PermissionDeniedError:
        raise WriterError("이 API 키로는 사용 권한이 없습니다(403). platform.claude.com에서 키/조직 설정을 확인하세요.")
    except anthropic.RateLimitError:
        raise WriterError("요청이 너무 많습니다(429). 잠시 후 다시 시도하세요.")
    except anthropic.BadRequestError as e:
        msg = str(e)
        if "credit" in msg.lower() or "billing" in msg.lower():
            raise WriterError("API 크레딧(잔액)이 없습니다. platform.claude.com → Billing에서 충전하세요.")
        raise WriterError(f"요청 오류: {msg[:300]}")
    except anthropic.APIConnectionError:
        raise WriterError("Claude 서버에 연결하지 못했습니다. 인터넷 연결을 확인하세요.")


# ---------------------------------------------------------------- 주제 추천
TOPIC_SCHEMA = {
    "type": "object",
    "properties": {"topics": {"type": "array", "items": {
        "type": "object",
        "properties": {
            "keyword": {"type": "string", "description": "핵심 검색 키워드"},
            "title_idea": {"type": "string", "description": "검색 유입을 노린 글 제목 아이디어"},
            "reason": {"type": "string", "description": "추천 이유 (검색 수요, 블로그 적합도)"},
            "fit_score": {"type": "integer", "description": "블로그 콘셉트 적합도 1~10"},
            "evergreen": {"type": "boolean", "description": "이슈가 지나도 꾸준히 검색될 주제인지"},
        },
        "required": ["keyword", "title_idea", "reason", "fit_score", "evergreen"],
        "additionalProperties": False}}},
    "required": ["topics"], "additionalProperties": False}


def recommend_topics(candidates, n=8):
    listing = "\n".join(f"- {c['keyword']} ({c.get('source','')}, {c.get('traffic','')}) 관련뉴스: {' / '.join(c.get('news', []))}"
                        for c in candidates) or "(수집된 트렌드 없음 - 웹 검색 결과와 관심 분야로 판단)"
    prompt = f"""너는 네이버 블로그 수익화 전문 에디터다.
블로그 콘셉트: {blog_concept()}
관심 분야: {', '.join(niches())}

오늘 수집한 이슈 후보:
{listing}

이 블로그에 쓸 글 주제 {n}개를 추천해라. 기준:
- 블로그 콘셉트와 맞고 독자가 실제로 검색할 만한 정보성 주제 (연예 가십·사건사고·정치 논쟁은 제외)
- 이슈성 주제와 꾸준히 검색되는(에버그린) 주제를 섞을 것
- 애드포스트 광고 단가가 높은 분야(금융·보험·건강·정부지원)를 우선
필요하면 웹 검색으로 최신 상황을 확인해라."""
    msgs = [{"role": "user", "content": prompt}]
    resp = _create(max_tokens=16000, tools=[WEB_SEARCH], messages=msgs,
                   output_config={"effort": "medium", "format": {"type": "json_schema", "schema": TOPIC_SCHEMA}})
    while resp.stop_reason == "pause_turn":
        msgs = msgs + [{"role": "assistant", "content": resp.content}]
        resp = _create(max_tokens=16000, tools=[WEB_SEARCH], messages=msgs,
                       output_config={"effort": "medium", "format": {"type": "json_schema", "schema": TOPIC_SCHEMA}})
    _check(resp)
    topics = json.loads(_text(resp))["topics"]
    return sorted(topics, key=lambda t: -t["fit_score"])


# ---------------------------------------------------------------- 자료 조사
def research(topic, news=None):
    extra = ""
    if news:
        extra = "\n참고 뉴스:\n" + "\n".join(f"- {x['title']} ({x['link']}) {x['desc']}" for x in news)
    prompt = f"""다음 주제로 블로그 글을 쓰기 위한 자료를 조사해라: "{topic}"
{extra}
웹 검색으로 최신·정확한 사실(날짜, 금액, 신청 방법, 자격 요건, 수치, 공식 출처)을 확인하고,
글쓰기에 바로 쓸 수 있도록 핵심 사실과 출처 URL을 정리해라. 확인되지 않은 내용은 '미확인'으로 표시해라."""
    msgs = [{"role": "user", "content": prompt}]
    resp = _create(max_tokens=16000, tools=[WEB_SEARCH], messages=msgs, output_config={"effort": "medium"})
    while resp.stop_reason == "pause_turn":
        msgs = msgs + [{"role": "assistant", "content": resp.content}]
        resp = _create(max_tokens=16000, tools=[WEB_SEARCH], messages=msgs, output_config={"effort": "medium"})
    _check(resp)
    return _text(resp)


# ---------------------------------------------------------------- 본문 작성
POST_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "summary": {"type": "string", "description": "글 핵심 요약 2~3문장"},
        "body": {"type": "string", "description": "마크다운 본문. 이미지 위치에 {{IMG:1}}, {{IMG:2}} 형식 표식"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "images": {"type": "array", "items": {
            "type": "object",
            "properties": {
                "marker": {"type": "integer"},
                "alt": {"type": "string", "description": "이미지 설명(한국어)"},
                "prompt": {"type": "string", "description": "이미지 생성 AI용 영어 프롬프트. 글자 없는 사진/일러스트"},
            },
            "required": ["marker", "alt", "prompt"], "additionalProperties": False}},
        "sources": {"type": "array", "items": {"type": "string"}, "description": "참고 출처 URL"},
    },
    "required": ["title", "summary", "body", "tags", "images", "sources"],
    "additionalProperties": False}

def style():
    return f"""너는 '{blog_concept()}' 블로그를 운영하는 작가다. 네이버 검색(C-Rank, D.I.A.)에 잘 노출되는 글을 쓴다.
작성 규칙:
- 제목: 핵심 키워드를 앞쪽에, 25~35자, 낚시성·과장 금지
- 분량: 본문 2,000~3,000자. 도입부 3~4문장 안에 독자가 얻을 정보를 밝힐 것
- 구조: ## 소제목 4~6개, 표·목록·체크리스트를 적극 활용, 마지막에 '정리' 소제목
- 문체: 친근한 존댓말(~요/~습니다 혼용), 어려운 용어는 쉽게 풀어서
- 사실: 자료 조사 내용에 있는 사실만 사용. 금액·날짜·조건은 정확히, 불확실하면 '공식 사이트에서 확인' 안내
- 경험: 실제 경험을 지어내지 말 것. 대신 블로그 주인이 직접 채울 자리를 `> ✍️ [직접 경험 추가: 무엇을 쓰면 좋은지]` 형식으로 1~2곳 남겨라
- 이미지: 본문 흐름상 적절한 3~4곳에 {{{{IMG:1}}}} 형식 표식을 단독 줄로 넣고 images 목록과 번호를 맞출 것 (첫 이미지는 도입부 직후)
- 태그: 검색 키워드 위주 8~10개, # 없이
- 의료·금융 주제는 끝에 '개인 상황에 따라 다를 수 있으니 전문가와 상담하세요' 안내
- 본문 맨 끝에 출처 목록을 쓰지 말 것 (sources 필드에만)"""


def write_post(topic, notes, angle=""):
    prompt = f"""주제: {topic}
{('글의 방향: ' + angle) if angle else ''}

[자료 조사 결과]
{notes}

위 자료로 블로그 글을 작성해라."""
    resp = _create(max_tokens=16000, system=style(), messages=[{"role": "user", "content": prompt}],
                   output_config={"effort": "high", "format": {"type": "json_schema", "schema": POST_SCHEMA}})
    _check(resp)
    return json.loads(_text(resp))


def revise_post(post, instruction):
    """사용자 지시로 기존 초안 수정."""
    prompt = f"""아래 블로그 글을 다음 지시에 맞게 수정해라: {instruction}
이미지 표식({{{{IMG:n}}}})과 '직접 경험 추가' 자리는 유지해라.

제목: {post['title']}
태그: {', '.join(post['tags'])}
본문:
{post['body']}"""
    resp = _create(max_tokens=16000, system=style(), messages=[{"role": "user", "content": prompt}],
                   output_config={"effort": "high", "format": {"type": "json_schema", "schema": POST_SCHEMA}})
    _check(resp)
    return json.loads(_text(resp))
