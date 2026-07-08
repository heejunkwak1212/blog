# -*- coding: utf-8 -*-
"""프롬나우 블로그 스튜디오 — 로컬 웹앱 서버.

브라우저 탭(http://127.0.0.1:8777)에서 글 생성 → 편집 → 이미지 첨부 →
네이버 자동 입력까지 버튼으로 조작한다.

보안: 127.0.0.1 에만 바인딩 — 이 컴퓨터에서만 접속 가능하다.
네이버 자동 입력은 CLI 와 동일하게 이 파이썬 프로세스가 로컬 크롬을 조종한다.
"""
import json
import os
import re
import threading
import time
import webbrowser
from datetime import date, datetime
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_from_directory

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

POSTS_DIR = BASE_DIR / "posts"
IMAGES_DIR = BASE_DIR / "images"
POSTS_DIR.mkdir(exist_ok=True)
IMAGES_DIR.mkdir(exist_ok=True)

HOST = "127.0.0.1"
PORT = 8777

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 30 * 1024 * 1024  # 이미지 업로드 상한 30MB

ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}


# ---------------- 유틸 ----------------

def _slugify(text: str, max_len: int = 30) -> str:
    slug = re.sub(r'[\\/:*?"<>|\s]+', "_", (text or "").strip()).strip("_")
    return slug[:max_len] or "post"


def _safe_post_path(name: str) -> Path:
    """posts/ 밖으로 나가는 경로 조작을 차단한다."""
    if not name or not name.endswith(".json"):
        raise ValueError("잘못된 파일명입니다.")
    path = (POSTS_DIR / Path(name).name).resolve()
    if path.parent != POSTS_DIR.resolve():
        raise ValueError("잘못된 경로입니다.")
    return path


# ---------------- 자동 입력 잡 (한 번에 하나) ----------------

JOB = {
    "state": "idle",   # idle | running | need_login | done | error
    "message": "",
    "log": [],
    "skipped": [],
    "manual_images": [],
    "post_title": "",
}
_job_lock = threading.Lock()
_login_event = threading.Event()
_close_event = threading.Event()


def _set_job(**kwargs):
    with _job_lock:
        log_msg = kwargs.pop("log_append", None)
        JOB.update(kwargs)
        if log_msg:
            JOB["log"].append(f"{datetime.now().strftime('%H:%M:%S')}  {log_msg}")
            JOB["log"] = JOB["log"][-100:]


def _web_login_prompt():
    """typer_bot 이 로그인 필요를 감지하면 여기로 온다.
    웹 화면의 [로그인 완료] 버튼이 눌릴 때까지 대기."""
    _login_event.clear()
    _set_job(state="need_login",
             message="열린 크롬 창에서 네이버에 로그인한 뒤, 여기서 [로그인 완료] 버튼을 눌러 주세요.",
             log_append="네이버 로그인 대기 중...")
    _login_event.wait()
    _set_job(state="running", message="로그인 확인 — 계속 진행합니다.", log_append="로그인 확인")


def _typing_job(post: dict, format_mode: str | None):
    """자동 입력 전체 과정. Playwright 는 스레드 간 공유가 안 되므로
    시작부터 브라우저 닫기까지 전부 이 스레드 안에서 처리한다."""
    from typer_bot import TyperBot

    _close_event.clear()
    bot = TyperBot(
        format_mode=format_mode,
        on_status=lambda m: _set_job(message=m, log_append=m),
        login_prompt=_web_login_prompt,
    )
    try:
        _set_job(state="running", message="브라우저를 시작합니다...",
                 log_append="브라우저 시작", skipped=[], manual_images=[])
        result = bot.run(post)
        _set_job(state="done",
                 message="임시저장 완료 — 열린 크롬 창에서 검수 후 직접 발행하세요.",
                 skipped=result["skipped"], manual_images=result["manual_images"],
                 log_append="임시저장 완료")
    except Exception as e:
        _set_job(state="error", message=f"오류: {e}", log_append=f"오류: {e}")
    # 검수를 위해 브라우저를 열어 둔다. [브라우저 닫기] 클릭 또는 2시간 후 정리.
    _close_event.wait(timeout=7200)
    bot.close()
    _set_job(state="idle", message="", log=[])


# ---------------- 페이지 ----------------

@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/config")
def api_config():
    load_dotenv(BASE_DIR / ".env", override=True)  # 앱 실행 중 .env 수정 반영
    return jsonify({
        "api_key_set": bool(os.getenv("OPENROUTER_API_KEY") or os.getenv("ANTHROPIC_API_KEY")),
        "provider": "openrouter" if os.getenv("OPENROUTER_API_KEY")
                    else ("anthropic" if os.getenv("ANTHROPIC_API_KEY") else None),
        "blog_id": os.getenv("NAVER_BLOG_ID", ""),
        "format_mode": os.getenv("FORMAT_MODE", "A"),
    })


# ---------------- 글 목록 / 불러오기 / 저장 ----------------

@app.get("/api/posts")
def api_posts():
    items = []
    for p in sorted(POSTS_DIR.glob("*.json"), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            title = data.get("title", p.stem)
        except Exception:
            title = p.stem
        items.append({
            "name": p.name,
            "title": title,
            "mtime": datetime.fromtimestamp(p.stat().st_mtime).strftime("%m/%d %H:%M"),
        })
    return jsonify(items)


@app.get("/api/post")
def api_post():
    try:
        path = _safe_post_path(request.args.get("name", ""))
        return jsonify({"name": path.name, "post": json.loads(path.read_text(encoding="utf-8"))})
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as e:
        return jsonify({"error": str(e)}), 400


@app.post("/api/save")
def api_save():
    body = request.get_json(force=True)
    post = body.get("post")
    if not post or not isinstance(post.get("blocks"), list):
        return jsonify({"error": "post 데이터가 올바르지 않습니다."}), 400
    name = body.get("name")
    if not name:
        name = f"{date.today().isoformat()}_{_slugify(post.get('title', ''))}.json"
        n = 2
        while (POSTS_DIR / name).exists():
            name = f"{date.today().isoformat()}_{_slugify(post.get('title', ''))}-{n}.json"
            n += 1
    try:
        path = _safe_post_path(name)
    except ValueError as e:
        return jsonify({"error": str(e)}), 400
    path.write_text(json.dumps(post, ensure_ascii=False, indent=2), encoding="utf-8")
    return jsonify({"name": path.name})


@app.post("/api/delete")
def api_delete():
    try:
        path = _safe_post_path(request.get_json(force=True).get("name", ""))
        path.unlink(missing_ok=True)
        path.with_suffix(".html").unlink(missing_ok=True)
        return jsonify({"ok": True})
    except ValueError as e:
        return jsonify({"error": str(e)}), 400


# ---------------- 글 생성 (Claude API) ----------------

@app.post("/api/generate")
def api_generate():
    load_dotenv(BASE_DIR / ".env", override=True)
    if not (os.getenv("OPENROUTER_API_KEY") or os.getenv("ANTHROPIC_API_KEY")):
        return jsonify({"error": ".env 파일에 OPENROUTER_API_KEY 를 넣어 주세요. (openrouter.ai → Keys 에서 발급)"}), 400
    body = request.get_json(force=True)
    topic = (body.get("topic") or "").strip()
    if not topic:
        return jsonify({"error": "주제를 입력해 주세요."}), 400
    try:
        from generator import generate_post, save_post
        post = generate_post(topic, extra=(body.get("extra") or "").strip() or None)
        path = save_post(post, topic)
        return jsonify({"name": path.name, "post": post})
    except Exception as e:
        return jsonify({"error": f"글 생성 실패: {e}"}), 500


# ---------------- 이미지 ----------------

@app.post("/api/upload-image")
def api_upload_image():
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "파일이 없습니다."}), 400
    ext = Path(f.filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXT:
        return jsonify({"error": f"지원하지 않는 형식입니다: {ext}"}), 400
    stem = _slugify(Path(f.filename).stem, 40)
    filename = f"{stem}{ext}"
    n = 2
    while (IMAGES_DIR / filename).exists():
        filename = f"{stem}-{n}{ext}"
        n += 1
    f.save(IMAGES_DIR / filename)
    return jsonify({"filename": filename})


@app.get("/images/<path:filename>")
def serve_image(filename):
    return send_from_directory(IMAGES_DIR, filename)


# ---------------- 미리보기 ----------------

@app.get("/preview/<path:name>")
def preview_page(name):
    try:
        path = _safe_post_path(name)
        from preview import build_html
        return build_html(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as e:
        return f"미리보기 오류: {e}", 400


# ---------------- 네이버 자동 입력 ----------------

@app.post("/api/type")
def api_type_start():
    with _job_lock:
        if JOB["state"] not in ("idle",):
            return jsonify({"error": "이미 자동 입력 작업이 진행 중입니다. 완료 후 다시 시도하세요."}), 409
        JOB.update(state="running", message="준비 중...", log=[], skipped=[], manual_images=[])
    body = request.get_json(force=True)
    try:
        path = _safe_post_path(body.get("name", ""))
        post = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as e:
        _set_job(state="idle", message="")
        return jsonify({"error": str(e)}), 400
    _set_job(post_title=post.get("title", ""))
    threading.Thread(
        target=_typing_job,
        args=(post, body.get("format_mode")),
        daemon=True,
    ).start()
    return jsonify({"ok": True})


@app.get("/api/type/status")
def api_type_status():
    with _job_lock:
        return jsonify(dict(JOB))


@app.post("/api/type/login-done")
def api_login_done():
    _login_event.set()
    return jsonify({"ok": True})


@app.post("/api/type/close")
def api_type_close():
    _close_event.set()
    # 로그인 대기 중 취소하는 경우도 풀어준다 (잡이 계속 진행되다 실패 → 정리됨)
    return jsonify({"ok": True})


if __name__ == "__main__":
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    threading.Timer(1.2, lambda: webbrowser.open(f"http://{HOST}:{PORT}")).start()
    print(f"\n  프롬나우 블로그 스튜디오 → http://{HOST}:{PORT}")
    print("  (이 창을 닫으면 앱이 종료됩니다)\n")
    app.run(host=HOST, port=PORT, debug=False)
