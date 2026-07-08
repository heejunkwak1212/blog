# -*- coding: utf-8 -*-
"""Claude API를 호출해 블로그 글 JSON을 생성한다.

스타일/톤/구조 규칙은 전부 prompts/blog_style.md 에만 존재한다.
이 파일에는 출력 데이터 형식(JSON 스키마) 계약만 하드코딩한다.
"""
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

# 앤트로픽 직접 호출용 모델명 / 오픈라우터용 모델명 (표기법이 다름)
MODEL = os.getenv("CLAUDE_MODEL", "claude-sonnet-4-6")
OPENROUTER_MODEL = os.getenv("OPENROUTER_MODEL", "anthropic/claude-sonnet-4.6")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
STYLE_PROMPT_PATH = BASE_DIR / "prompts" / "blog_style.md"
POSTS_DIR = BASE_DIR / "posts"

# 스타일이 아닌 "출력 데이터 형식" 계약. 스타일 수정은 blog_style.md 에서만 한다.
SCHEMA_PROMPT = """\
## 출력 JSON 스키마 (형식 계약 — 반드시 준수)

응답은 아래 스키마를 따르는 순수 JSON 하나만 출력한다.
마크다운 코드블록(```), 설명 문장, 인사말을 절대 붙이지 않는다.

{
  "title": "글 제목 (검색 키워드 포함)",
  "tags": ["옥정영어", "옥정공부방", "옥정영어공부방"],
  "blocks": [
    { "type": "paragraph", "runs": [
        { "text": "일반 텍스트 " },
        { "text": "볼드+노란 형광펜 강조", "bold": true, "highlight": true },
        { "text": "빨간 강조 텍스트", "bold": true, "color": "red" }
    ]},
    { "type": "blank" },
    { "type": "section_quote", "text": "1단계: 흔들리지 않는 문법 체계 정립" },
    { "type": "divider" },
    { "type": "image", "slot": "성적표 인증 사진", "filename": null }
  ]
}

블록 타입 정의:
- paragraph: 본문 문단. runs 배열로 인라인 서식 표현.
  run 서식 필드: bold(볼드), highlight(노란 형광펜 배경), color("red"만 사용 가능)
- blank: 빈 줄(여백). 연속 2개까지만 허용
- section_quote: 세로 바 인용구 스타일의 섹션 소제목. text 필드 필수
- divider: 구분선
- image: 이미지 슬롯. slot 은 어떤 사진을 넣을 자리인지 구체적 설명. filename 은 항상 null 로 출력
"""


def load_style_prompt() -> str:
    return STYLE_PROMPT_PATH.read_text(encoding="utf-8")


def _extract_json(text: str) -> dict:
    """응답 텍스트에서 JSON 객체를 파싱한다. 코드블록 등 부수 텍스트는 관대하게 제거."""
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text)
    text = re.sub(r"\s*```$", "", text)
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ValueError("응답에서 JSON 객체를 찾지 못했습니다.")
    return json.loads(text[start:end + 1])


def _validate(post: dict) -> None:
    for key in ("title", "tags", "blocks"):
        if key not in post:
            raise ValueError(f"필수 키 누락: {key}")
    if not isinstance(post["blocks"], list) or not post["blocks"]:
        raise ValueError("blocks 가 비어 있습니다.")
    for i, block in enumerate(post["blocks"]):
        btype = block.get("type")
        if btype not in ("paragraph", "blank", "section_quote", "divider", "image"):
            raise ValueError(f"blocks[{i}] 알 수 없는 타입: {btype}")
        if btype == "paragraph" and not block.get("runs"):
            raise ValueError(f"blocks[{i}] paragraph 에 runs 가 없습니다.")
        if btype == "section_quote" and not block.get("text"):
            raise ValueError(f"blocks[{i}] section_quote 에 text 가 없습니다.")


def get_provider() -> str | None:
    """사용할 API 결정: 오픈라우터 키가 있으면 오픈라우터, 없으면 앤트로픽."""
    load_dotenv(BASE_DIR / ".env", override=True)
    if os.getenv("OPENROUTER_API_KEY"):
        return "openrouter"
    if os.getenv("ANTHROPIC_API_KEY"):
        return "anthropic"
    return None


def _call_openrouter(system_text: str, messages: list[dict]) -> str:
    import httpx
    resp = httpx.post(
        OPENROUTER_URL,
        timeout=180,
        headers={
            "Authorization": f"Bearer {os.getenv('OPENROUTER_API_KEY')}",
            "HTTP-Referer": "http://127.0.0.1:8777",
            "X-Title": "fromnow-blog-studio",
        },
        json={
            "model": OPENROUTER_MODEL,
            "max_tokens": 8000,
            "messages": [{"role": "system", "content": system_text}] + messages,
        },
    )
    if resp.status_code != 200:
        try:
            detail = resp.json().get("error", {}).get("message", resp.text[:300])
        except Exception:
            detail = resp.text[:300]
        raise RuntimeError(f"오픈라우터 오류 (HTTP {resp.status_code}): {detail}")
    data = resp.json()
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError):
        raise RuntimeError(f"오픈라우터 응답 형식 오류: {str(data)[:300]}")


def _call_anthropic(system_text: str, messages: list[dict]) -> str:
    import anthropic
    client = anthropic.Anthropic()
    response = client.messages.create(
        model=MODEL,
        max_tokens=8000,
        system=system_text,
        messages=messages,
    )
    return next((b.text for b in response.content if b.type == "text"), "")


def generate_post(topic: str, extra: str | None = None) -> dict:
    """주제를 받아 LLM 으로 post JSON 을 생성한다. 파싱 실패 시 1회 재시도."""
    provider = get_provider()
    if provider is None:
        raise RuntimeError(".env 에 OPENROUTER_API_KEY (또는 ANTHROPIC_API_KEY) 가 필요합니다.")
    system_text = load_style_prompt() + "\n\n" + SCHEMA_PROMPT
    user_content = f"주제: {topic}"
    if extra:
        user_content += f"\n\n추가 지시: {extra}"

    messages = [{"role": "user", "content": user_content}]
    last_error = None
    for attempt in range(2):
        model_label = OPENROUTER_MODEL if provider == "openrouter" else MODEL
        print(f"[generator] 글 생성 중... ({provider}, 모델: {model_label}, 시도 {attempt + 1}/2)")
        if provider == "openrouter":
            raw = _call_openrouter(system_text, messages)
        else:
            raw = _call_anthropic(system_text, messages)
        try:
            post = _extract_json(raw)
            _validate(post)
            return post
        except (ValueError, json.JSONDecodeError) as e:
            last_error = e
            print(f"[generator] JSON 파싱 실패: {e} → 재시도합니다.")
            messages = messages + [
                {"role": "assistant", "content": raw},
                {
                    "role": "user",
                    "content": (
                        f"방금 응답이 JSON 파싱에 실패했다 ({e}). "
                        "마크다운 백틱이나 설명 없이, 지정된 스키마의 순수 JSON 만 다시 출력하라."
                    ),
                },
            ]
    raise RuntimeError(f"글 생성 실패 (JSON 파싱 2회 실패): {last_error}")


def _slugify(topic: str, max_len: int = 30) -> str:
    slug = re.sub(r'[\\/:*?"<>|\s]+', "_", topic.strip()).strip("_")
    return slug[:max_len] or "post"


def save_post(post: dict, topic: str) -> Path:
    """posts/YYYY-MM-DD_주제요약.json 으로 저장. 파일명 충돌 시 숫자 접미사."""
    POSTS_DIR.mkdir(exist_ok=True)
    base = f"{date.today().isoformat()}_{_slugify(topic)}"
    path = POSTS_DIR / f"{base}.json"
    n = 2
    while path.exists():
        path = POSTS_DIR / f"{base}-{n}.json"
        n += 1
    path.write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[generator] 저장 완료: {path}")
    return path


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        print("사용법: python generator.py \"글 주제\"")
        sys.exit(1)
    post = generate_post(sys.argv[1])
    json_path = save_post(post, sys.argv[1])
    from preview import make_preview
    make_preview(json_path)
