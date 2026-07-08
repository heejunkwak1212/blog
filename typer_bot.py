# -*- coding: utf-8 -*-
"""Playwright 로 네이버 스마트에디터 ONE 에 post JSON 을 서식 포함 자동 입력한다.

- 로그인: 절대 ID/PW 를 자동 입력하지 않는다. 영구 프로필 + 사용자 수동 로그인.
- 발행하지 않는다. "저장"(임시저장)까지만.
- 항상 headless=False.
- CLI 와 웹앱(app.py) 양쪽에서 쓸 수 있도록 진행 상태 콜백(on_status)과
  로그인 대기 함수(login_prompt)를 주입받는다.
"""
import json
import os
import random
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

# 주의: 파일명을 selectors.py 로 두면 파이썬 표준 라이브러리 selectors 를 가려
# asyncio/Playwright 가 깨진다. 그래서 naver_selectors.py 로 명명.
import naver_selectors as sel

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

IMAGES_DIR = BASE_DIR / "images"
PROFILE_DIR = BASE_DIR / "browser_profile"


def human_pause(a=0.05, b=0.2):
    time.sleep(random.uniform(a, b))


def block_pause():
    time.sleep(random.uniform(0.5, 1.5))


def _console_login_prompt():
    """CLI 기본 로그인 대기: 터미널에서 Enter."""
    print("\n" + "=" * 60)
    print("네이버 로그인이 필요합니다.")
    print("열린 브라우저에서 직접 로그인한 뒤, 이 터미널에서 Enter 를 누르세요.")
    print("(로그인 정보는 프로그램에 저장되지 않으며 browser_profile 세션만 유지됩니다)")
    print("=" * 60)
    input("로그인 완료 후 Enter → ")


class TyperBot:
    def __init__(self, format_mode: str | None = None,
                 on_status=None, login_prompt=None):
        self.blog_id = os.getenv("NAVER_BLOG_ID", "fromnowstudio")
        # A: 텍스트 입력 → 선택 → 서식 적용 / B: 서식 켜기 → 타이핑 → 서식 끄기
        self.format_mode = (format_mode or os.getenv("FORMAT_MODE", "A")).upper()
        self.on_status = on_status          # fn(message: str) — 웹 UI 진행 표시용
        self.login_prompt = login_prompt or _console_login_prompt
        self.playwright = None
        self.context = None
        self.page = None
        self.frame = None  # 에디터가 로드된 frame (main frame 일 수도 있음)
        self.skipped: list[str] = []
        self.manual_images: list[str] = []

    def _log(self, msg: str):
        print(f"[typer] {msg}")
        if self.on_status:
            try:
                self.on_status(msg)
            except Exception:
                pass

    # ---------- 브라우저 / 로그인 ----------

    def start(self):
        self.playwright = sync_playwright().start()
        self.context = self.playwright.chromium.launch_persistent_context(
            user_data_dir=str(PROFILE_DIR),
            headless=False,
            viewport={"width": 1400, "height": 900},
            args=["--disable-blink-features=AutomationControlled"],
        )
        self.page = self.context.pages[0] if self.context.pages else self.context.new_page()

    def close(self):
        try:
            if self.context:
                self.context.close()
        except Exception:
            pass
        finally:
            self.context = None
            try:
                if self.playwright:
                    self.playwright.stop()
            except Exception:
                pass
            self.playwright = None

    def _is_login_page(self) -> bool:
        return "nid.naver.com" in self.page.url

    def ensure_login_and_open_editor(self):
        """글쓰기 페이지 진입. 세션 만료 시 수동 로그인 안내 후 재시도."""
        url = sel.WRITE_URL.format(blog_id=self.blog_id)
        for attempt in range(3):
            self._log("네이버 글쓰기 페이지로 이동 중...")
            self.page.goto(url, wait_until="domcontentloaded")
            self.page.wait_for_timeout(3000)
            if self._is_login_page():
                self._log("네이버 로그인 대기 중 — 열린 브라우저에서 직접 로그인해 주세요.")
                self.login_prompt()
                continue
            if self._find_editor_frame():
                self._dismiss_popups()
                return
            self.page.wait_for_timeout(3000)
            if self._find_editor_frame():
                self._dismiss_popups()
                return
        raise RuntimeError("에디터 진입 실패: 글쓰기 페이지를 열 수 없습니다.")

    def _find_editor_frame(self) -> bool:
        """스마트에디터가 로드된 frame 을 런타임에 탐색한다 (mainFrame iframe 대응)."""
        candidates = [self.page.main_frame] + list(self.page.frames)
        for frame in self.page.frames:
            if any(h.lower() in frame.url.lower() for h in sel.EDITOR_FRAME_URL_HINTS):
                candidates.insert(0, frame)
        for frame in candidates:
            for ready_sel in sel.EDITOR_READY:
                try:
                    if frame.locator(ready_sel).count() > 0:
                        self.frame = frame
                        return True
                except Exception:
                    continue
        return False

    def _dismiss_popups(self):
        # "작성 중인 글이 있습니다" → 취소(새로 작성)
        for popup_sel in sel.DRAFT_POPUP:
            try:
                if self.frame.locator(popup_sel).count() > 0:
                    if self._click_first(sel.DRAFT_POPUP_NEW_POST, timeout=2000):
                        self._log("이어쓰기 팝업 → 새로 작성 선택")
                        self.page.wait_for_timeout(500)
                    break
            except Exception:
                continue
        # 도움말 패널 닫기
        self._click_first(sel.HELP_PANEL_CLOSE, timeout=1500, quiet=True)

    # ---------- 저수준 입력 유틸 ----------

    def _click_first(self, candidates: list[str], timeout=3000, quiet=False) -> bool:
        """후보 셀렉터를 순차 시도해 첫 번째로 보이는 요소를 클릭."""
        for css in candidates:
            try:
                loc = self.frame.locator(css).first
                loc.wait_for(state="visible", timeout=timeout)
                loc.click(timeout=timeout)
                human_pause()
                return True
            except Exception:
                continue
        if not quiet:
            print(f"[typer] 클릭 실패 (후보 소진): {candidates[0]} 외 {len(candidates) - 1}개")
        return False

    def _type_text(self, text: str):
        """사람다운 속도로 텍스트 입력. IME 문제를 피하려고 insert_text 를 조각 단위로 사용."""
        i = 0
        while i < len(text):
            chunk = text[i:i + random.randint(2, 5)]
            self.page.keyboard.insert_text(chunk)
            i += len(chunk)
            human_pause(0.03, 0.12)

    def _press(self, key: str, times: int = 1):
        for _ in range(times):
            self.page.keyboard.press(key)
            human_pause(0.01, 0.04)

    def _focus_body_end(self):
        """본문 마지막 문단으로 커서 이동."""
        try:
            self.frame.locator(sel.BODY_PARAGRAPHS).last.click(timeout=3000)
        except Exception:
            self._click_first(sel.BODY_AREA)
        self._press("End")

    def _pick_palette_color(self, toolbar_candidates: list[str], want: str) -> bool:
        """색상 툴바 버튼을 눌러 팔레트를 열고 노랑/빨강 계열 스와치를 선택한다.

        정확한 hex 는 에디터 버전마다 달라서, 팔레트의 data-color 값을 스캔해
        가장 노랑/빨강에 가까운 색을 고른다.
        """
        if not self._click_first(toolbar_candidates):
            return False
        self.page.wait_for_timeout(400)
        try:
            picked = self.frame.evaluate(
                """(args) => {
                    const [swatchSel, want] = args;
                    const els = Array.from(document.querySelectorAll(swatchSel))
                        .filter(el => el.offsetParent !== null);
                    let best = null, bestScore = -1;
                    for (const el of els) {
                        let c = el.getAttribute('data-color') || '';
                        if (!/^#?[0-9a-fA-F]{6}$/.test(c.replace('#',''))) continue;
                        c = c.replace('#','');
                        const r = parseInt(c.slice(0,2),16),
                              g = parseInt(c.slice(2,4),16),
                              b = parseInt(c.slice(4,6),16);
                        let score = -1;
                        if (want === 'yellow') score = r + g - 2*b - Math.abs(r-g);
                        if (want === 'red')    score = r - g - b;
                        if (score > bestScore) { bestScore = score; best = el; }
                    }
                    if (best && bestScore > 100) {
                        best.click();
                        return best.getAttribute('data-color');
                    }
                    return null;
                }""",
                [sel.COLOR_SWATCHES, want],
            )
        except Exception:
            picked = None
        if picked:
            human_pause()
            return True
        self._press("Escape")
        print(f"[typer] 색상 팔레트에서 {want} 색을 찾지 못했습니다.")
        return False

    # ---------- 서식 적용 ----------

    def _apply_formats_to_selection(self, run: dict):
        if run.get("bold"):
            self.page.keyboard.press("Control+b")
            human_pause()
        if run.get("highlight"):
            self._pick_palette_color(sel.TOOLBAR_BG_COLOR, "yellow")
        if run.get("color") == "red":
            self._pick_palette_color(sel.TOOLBAR_FONT_COLOR, "red")

    def _write_paragraph_mode_a(self, runs: list[dict]):
        """방법 A: 문단 전체를 먼저 입력 → 뒤에서부터 run 단위로 선택해 서식 적용."""
        texts = [r.get("text", "") for r in runs]
        full = "".join(texts)
        # 마지막 run 이 서식 run 이면 Enter 시 다음 문단이 서식을 상속할 수 있어
        # 평문 공백 하나를 끝에 붙여 차단한다.
        trailing = ""
        if runs and (runs[-1].get("bold") or runs[-1].get("highlight") or runs[-1].get("color")):
            trailing = " "
        self._type_text(full + trailing)
        if trailing:
            self._press("ArrowLeft")  # 공백 앞으로
        for run in reversed(runs):
            n = len(run.get("text", ""))
            if n == 0:
                continue
            has_format = run.get("bold") or run.get("highlight") or run.get("color")
            if has_format:
                for _ in range(n):
                    self.page.keyboard.press("Shift+ArrowLeft")
                    human_pause(0.005, 0.02)
                self._apply_formats_to_selection(run)
                self._press("ArrowLeft")  # 선택 해제, 커서는 run 시작으로
            else:
                self._press("ArrowLeft", n)
        self._press("End")

    def _write_paragraph_mode_b(self, runs: list[dict]):
        """방법 B: run 마다 서식 켜기 → 타이핑 → 서식 끄기."""
        for run in runs:
            text = run.get("text", "")
            if not text:
                continue
            bold = bool(run.get("bold"))
            highlight = bool(run.get("highlight"))
            red = run.get("color") == "red"
            if bold:
                self.page.keyboard.press("Control+b")
            if highlight:
                self._pick_palette_color(sel.TOOLBAR_BG_COLOR, "yellow")
            if red:
                self._pick_palette_color(sel.TOOLBAR_FONT_COLOR, "red")
            self._type_text(text)
            if bold:
                self.page.keyboard.press("Control+b")
            # 색/형광펜은 켠 채 두면 다음 텍스트가 물든다.
            # 평문 공백 경계를 만들어 흡수를 줄인다.
            if highlight or red:
                self.page.keyboard.insert_text(" ")
                self._press("Shift+ArrowLeft")
                self._press("Delete")

    # ---------- 블록 입력 ----------

    def write_title(self, title: str):
        if not self._click_first(sel.TITLE_AREA):
            raise RuntimeError("제목 영역을 찾지 못했습니다.")
        self._type_text(title)
        block_pause()

    def write_paragraph(self, block: dict):
        runs = block.get("runs", [])
        if self.format_mode == "B":
            self._write_paragraph_mode_b(runs)
        else:
            self._write_paragraph_mode_a(runs)
        self._press("Enter")

    def write_blank(self):
        self._press("Enter")

    def write_section_quote(self, block: dict):
        text = block.get("text", "")
        if not self._click_first(sel.TOOLBAR_QUOTE):
            raise RuntimeError("인용구 버튼을 찾지 못했습니다.")
        self.page.wait_for_timeout(400)
        # 드롭다운에서 "세로 라인" 선택 (드롭다운 없이 바로 삽입되는 버전도 있음)
        self._click_first(sel.QUOTE_VERTICAL_LINE, timeout=2000, quiet=True)
        self.page.wait_for_timeout(400)
        self._type_text(text)
        # 인용구 탈출: ArrowDown → 실패 시 Enter 2회 → 검증
        for attempt in range(3):
            self._press("ArrowDown")
            if not self._caret_in_quote():
                break
            self._press("Enter", 2)
            if not self._caret_in_quote():
                break
        if self._caret_in_quote():
            raise RuntimeError("인용구 블록 탈출 실패")

    def _caret_in_quote(self) -> bool:
        try:
            return bool(self.frame.evaluate(
                """(quoteSel) => {
                    const s = document.getSelection();
                    if (!s || !s.anchorNode) return false;
                    let el = s.anchorNode.nodeType === 1 ? s.anchorNode : s.anchorNode.parentElement;
                    return !!(el && el.closest(quoteSel));
                }""",
                sel.QUOTE_COMPONENT.split(",")[0].strip(),
            ))
        except Exception:
            return False

    def write_divider(self):
        if not self._click_first(sel.TOOLBAR_DIVIDER):
            raise RuntimeError("구분선 버튼을 찾지 못했습니다.")
        self.page.wait_for_timeout(300)
        self._click_first(sel.DIVIDER_STYLE_OPTION, timeout=1500, quiet=True)
        self.page.wait_for_timeout(300)
        self._focus_body_end()

    def write_image(self, block: dict):
        filename = block.get("filename")
        slot = block.get("slot", "")
        if not filename:
            msg = f"이 위치에 [{slot}] 사진을 수동으로 넣으세요"
            self.manual_images.append(msg)
            self._log(f"🖼 {msg}")
            self._press("Enter")
            return
        path = IMAGES_DIR / filename
        if not path.exists():
            raise RuntimeError(f"images/{filename} 파일이 없습니다.")
        before = self.frame.locator(sel.IMAGE_COMPONENT).count()
        with self.page.expect_file_chooser(timeout=8000) as fc_info:
            if not self._click_first(sel.TOOLBAR_IMAGE):
                raise RuntimeError("사진 버튼을 찾지 못했습니다.")
        fc_info.value.set_files(str(path))
        # 업로드 완료 대기: 이미지 컴포넌트 수 증가 확인
        deadline = time.time() + 20
        while time.time() < deadline:
            if self.frame.locator(sel.IMAGE_COMPONENT).count() > before:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError(f"이미지 업로드 시간 초과: {filename}")
        self.page.wait_for_timeout(1000)
        self._press("Escape")  # 이미지 선택 해제
        self._focus_body_end()

    def write_tags(self, tags: list[str]):
        """태그 입력란이 발행 팝업 안에 있어 임시저장 정책과 충돌하므로,
        본문 최하단에 #태그 텍스트로 대체 입력한다."""
        if not tags:
            return
        self._focus_body_end()
        self._press("Enter", 2)
        self._type_text(" ".join(f"#{t}" for t in tags))
        self._log("태그는 본문 하단에 #텍스트로 입력했습니다. 발행 시 태그란에 옮겨 주세요.")

    def temp_save(self):
        """상단 '저장'(임시저장) 클릭. '발행'은 절대 클릭하지 않는다."""
        block_pause()
        clicked = False
        for scope in (self.frame, self.page):
            for css in sel.SAVE_BUTTON:
                try:
                    loc = scope.locator(css).first
                    loc.wait_for(state="visible", timeout=2000)
                    loc.click()
                    clicked = True
                    break
                except Exception:
                    continue
            if clicked:
                break
        if not clicked:
            raise RuntimeError("저장 버튼을 찾지 못했습니다. 수동으로 '저장'을 눌러 주세요.")
        self.page.wait_for_timeout(2500)
        for css in sel.SAVE_CONFIRM:
            try:
                if self.frame.locator(css).count() > 0 or self.page.locator(css).count() > 0:
                    self._log("✅ 임시저장 완료 확인")
                    return
            except Exception:
                continue
        self._log("⚠ 저장 버튼은 눌렀으나 완료 토스트를 확인하지 못했습니다. 화면에서 확인해 주세요.")

    # ---------- 실행 ----------

    def run(self, post: dict) -> dict:
        """글 하나를 에디터에 입력하고 임시저장까지 수행. 브라우저는 닫지 않는다
        (검수를 위해 열어 둠 — 닫기는 호출자가 close() 로)."""
        if not self.context:
            self.start()
        self.ensure_login_and_open_editor()
        self._log(f"에디터 진입 완료 (서식 모드: {self.format_mode})")

        self._with_retry("제목", lambda: self.write_title(post.get("title", "")))
        self._click_first(sel.BODY_AREA)

        blocks = post.get("blocks", [])
        for i, block in enumerate(blocks):
            btype = block.get("type")
            label = f"블록 {i + 1}/{len(blocks)} ({btype})"
            self._log(f"{label} 입력 중...")
            handler = {
                "paragraph": lambda b=block: self.write_paragraph(b),
                "blank": lambda b=block: self.write_blank(),
                "section_quote": lambda b=block: self.write_section_quote(b),
                "divider": lambda b=block: self.write_divider(),
                "image": lambda b=block: self.write_image(b),
            }.get(btype)
            if handler is None:
                self.skipped.append(f"{label}: 알 수 없는 타입")
                continue
            self._with_retry(label, handler)
            block_pause()

        self._with_retry("태그", lambda: self.write_tags(post.get("tags", [])))
        self._with_retry("임시저장", self.temp_save)
        self._report()
        return {"skipped": self.skipped, "manual_images": self.manual_images}

    def _with_retry(self, label: str, fn, tries: int = 3):
        """블록 단위 3회 재시도. 최종 실패 시 스킵하고 계속 진행 (전체 크래시 금지)."""
        for attempt in range(1, tries + 1):
            try:
                fn()
                return
            except Exception as e:
                print(f"[typer] {label} 실패 ({attempt}/{tries}): {e}")
                if attempt < tries:
                    try:
                        self._dismiss_popups()
                        self._focus_body_end()
                    except Exception:
                        pass
                    time.sleep(1.0)
        self.skipped.append(label)

    def _report(self):
        print("\n" + "=" * 60)
        print("입력 결과 요약")
        print("=" * 60)
        if self.skipped:
            print("⚠ 스킵된 블록 (수동 입력 필요):")
            for s in self.skipped:
                print(f"  - {s}")
        else:
            print("✅ 모든 블록 입력 성공")
        if self.manual_images:
            print("🖼 수동으로 넣어야 할 사진:")
            for m in self.manual_images:
                print(f"  - {m}")


def type_post(json_path: str | Path, format_mode: str | None = None):
    """CLI 진입점: 입력 후 Enter 를 기다렸다가 브라우저를 닫는다."""
    post = json.loads(Path(json_path).read_text(encoding="utf-8"))
    bot = TyperBot(format_mode=format_mode)
    try:
        bot.run(post)
        print("\n검수 후 브라우저에서 직접 발행하세요. Enter 를 누르면 브라우저를 닫습니다.")
        input()
    finally:
        bot.close()


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if len(sys.argv) < 2:
        print("사용법: python typer_bot.py posts/파일명.json")
        sys.exit(1)
    type_post(sys.argv[1])
