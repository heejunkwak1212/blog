# -*- coding: utf-8 -*-
"""post JSON → 네이버 블로그 느낌의 로컬 HTML 미리보기 생성."""
import html
import json
import sys
import webbrowser
from pathlib import Path

CSS = """
body { background: #f5f6f8; margin: 0; font-family: 'Malgun Gothic', 'Apple SD Gothic Neo', sans-serif; }
.wrap { max-width: 520px; margin: 0 auto; background: #fff; min-height: 100vh; padding: 40px 24px 80px; box-sizing: border-box; }
h1.title { font-size: 26px; line-height: 1.4; color: #222; margin: 0 0 8px; }
.meta { color: #999; font-size: 13px; margin-bottom: 36px; }
p.para { font-size: 15px; line-height: 1.8; color: #333; margin: 0 0 4px; word-break: keep-all; }
.blank { height: 27px; }
b { font-weight: 700; }
.hl { background: #fff593; }
.red { color: #ff0010; }
.quote { border-left: 3px solid #333; padding: 2px 0 2px 16px; margin: 8px 0; font-size: 17px; font-weight: 700; color: #222; line-height: 1.6; }
hr.divider { border: none; border-top: 1px solid #d5d5d5; width: 25%; margin: 24px auto; }
.img-slot { border: 2px dashed #aac9ee; background: #f2f7fd; border-radius: 8px; padding: 40px 16px; text-align: center; color: #5b87c5; font-size: 14px; margin: 8px 0; }
.img-slot .label { font-size: 12px; color: #8aa9cf; margin-bottom: 6px; }
.tags { margin-top: 48px; padding-top: 16px; border-top: 1px solid #eee; }
.tags span { display: inline-block; color: #35a764; font-size: 14px; margin-right: 10px; }
"""


def _render_run(run: dict) -> str:
    text = html.escape(run.get("text", "")).replace("\n", "<br>")
    classes = []
    if run.get("highlight"):
        classes.append("hl")
    if run.get("color") == "red":
        classes.append("red")
    if classes:
        text = f'<span class="{" ".join(classes)}">{text}</span>'
    if run.get("bold"):
        text = f"<b>{text}</b>"
    return text


def build_html(post: dict) -> str:
    parts = []
    for block in post.get("blocks", []):
        btype = block.get("type")
        if btype == "paragraph":
            runs = "".join(_render_run(r) for r in block.get("runs", []))
            parts.append(f'<p class="para">{runs}</p>')
        elif btype == "blank":
            parts.append('<div class="blank"></div>')
        elif btype == "section_quote":
            parts.append(f'<div class="quote">{html.escape(block.get("text", ""))}</div>')
        elif btype == "divider":
            parts.append('<hr class="divider">')
        elif btype == "image":
            slot = html.escape(block.get("slot") or "")
            filename = block.get("filename")
            name = html.escape(filename) if filename else "수동 삽입 필요"
            parts.append(
                f'<div class="img-slot"><div class="label">🖼 이미지 슬롯 ({name})</div>{slot}</div>'
            )
    tags = "".join(f"<span>#{html.escape(t)}</span>" for t in post.get("tags", []))
    title = html.escape(post.get("title", ""))
    body = "\n".join(parts)
    return f"""<!DOCTYPE html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} — 미리보기</title>
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
<h1 class="title">{title}</h1>
<div class="meta">프롬나우 영어 · 미리보기</div>
{body}
<div class="tags">{tags}</div>
</div>
</body>
</html>"""


def make_preview(json_path: Path | str, open_browser: bool = True) -> Path:
    """JSON 과 같은 이름의 .html 미리보기를 생성하고 브라우저로 연다."""
    json_path = Path(json_path)
    post = json.loads(json_path.read_text(encoding="utf-8"))
    html_path = json_path.with_suffix(".html")
    html_path.write_text(build_html(post), encoding="utf-8")
    print(f"[preview] 미리보기 생성: {html_path}")
    if open_browser:
        webbrowser.open(html_path.as_uri())
    return html_path


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        print("사용법: python preview.py posts/파일명.json")
        sys.exit(1)
    make_preview(sys.argv[1])
