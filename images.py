"""GPT(OpenAI) 이미지 생성 - 선택 기능."""
import base64, uuid
import requests
from config import IMAGES_DIR, env

def available():
    return bool(env("OPENAI_API_KEY"))

def generate(prompt, size="1536x1024"):
    key, model = env("OPENAI_API_KEY"), env("OPENAI_IMAGE_MODEL", "gpt-image-1")
    if not key:
        raise RuntimeError("[⚙ 설정]에 OpenAI API 키를 넣어 주세요.")
    full = prompt + ". Photorealistic or clean illustration for a Korean lifestyle blog, no text, no letters, no watermark."
    r = requests.post("https://api.openai.com/v1/images/generations",
                      headers={"Authorization": f"Bearer {key}"},
                      json={"model": model, "prompt": full, "size": size, "n": 1}, timeout=180)
    if r.status_code != 200:
        raise RuntimeError(f"이미지 생성 실패: {r.status_code} {r.text[:300]}")
    d = r.json()["data"][0]
    if d.get("b64_json"):
        raw = base64.b64decode(d["b64_json"])
    else:
        raw = requests.get(d["url"], timeout=60).content
    name = f"gpt_{uuid.uuid4().hex[:8]}.png"
    (IMAGES_DIR / name).write_bytes(raw)
    return name
