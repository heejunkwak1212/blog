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

try:
    sys.stdout.reconfigure(encoding='utf-8')
except Exception:
    pass
import unicodedata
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


# ---- 이모지/결합문자 안전 처리 ----
# 커서(화살표 키)는 "그래핌" 단위로 움직이는데 파이썬 len() 은 코드포인트 단위라,
# ❤️(하트+VS16)·👨‍👩‍👧(ZWJ 결합) 같은 문자가 있으면 이동 횟수가 어긋난다.
_EXTEND_CPS = set(range(0xFE00, 0xFE10)) | set(range(0x1F3FB, 0x1F400)) | {0x200D, 0x200B}


def _is_extend(prev_ch, ch) -> bool:
    """ch 가 앞 글자에 붙는 결합 문자(단독 커서 이동 없음)인지."""
    cp = ord(ch)
    if cp in _EXTEND_CPS or unicodedata.combining(ch):
        return True
    return prev_ch is not None and ord(prev_ch) == 0x200D  # ZWJ 뒤 글자는 앞과 결합


def _split_graphemes(text: str) -> list[str]:
    """이모지 및 ZWJ 결합 문자열을 실제 화면에 보이는 문자 단위(Grapheme)로 쪼갠다.
    React 상태 업데이트 경합 방지를 위해 이모지 단어는 그래핌 단위로 나누어 타이핑해야 한다."""
    graphemes = []
    current = []
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        cp = ord(c)
        if not current:
            current.append(c)
            i += 1
            continue
        prev_cp = ord(current[-1])
        # ZWJ(0x200D), 변형 선택자(0xFE00~0xFE0F), 피부톤 선택자(0x1F3FB~0x1F3FF) 등 결합
        if cp == 0x200D or (0xFE00 <= cp <= 0xFE0F) or (0x1F3FB <= cp <= 0x1F3FF):
            current.append(c)
            i += 1
            if cp == 0x200D and i < n:
                current.append(text[i])
                i += 1
            continue
        # 국기 이모지 등 RI(Regional Indicator) 페어
        if (0x1F1E6 <= cp <= 0x1F1FF) and (0x1F1E6 <= prev_cp <= 0x1F1FF):
            current.append(c)
            i += 1
            graphemes.append("".join(current))
            current = []
            continue
        graphemes.append("".join(current))
        current = [c]
        i += 1
    if current:
        graphemes.append("".join(current))
    return graphemes


def _norm_text(s: str) -> str:
    """에디터가 끼워 넣는 NBSP/제로폭 문자를 일반화해 비교 가능하게 만든다."""
    return (s or "").replace(" ", " ").replace("​", "").replace("﻿", "")


class TyperBot:
    """네이버 스마트에디터 자동 타이핑.

    설계 원칙 (에디터 계측으로 확정):
    - 스마트에디터는 숨은 iframe 에 진짜 편집 모델을 두고 화면은 미러다.
      화살표 키로 커서를 "걷는" 조작은 내부 모델과 어긋나는 순간 문단이
      통째로 깨지므로 **커서 이동을 아예 하지 않는다**.
    - 서식은 "켜기(Ctrl+B/팔레트) → 타이핑 → 끄기(Ctrl+B/색상 없음)"만 쓴다.
      접힌 커서에서의 서식 토글 + insert_text 상속은 실측으로 검증된 경로다.
    - 입력이 끝나면 화면 DOM 에서 결과를 추출해 원본 post 와 자동 대조한다.
    """

    def __init__(self, format_mode: str | None = None,
                 on_status=None, login_prompt=None):
        self.blog_id = os.getenv("NAVER_BLOG_ID", "fromnowstudio")
        # format_mode 는 하위 호환용 파라미터 — 항상 안전한 B(켜고 타이핑) 방식만 쓴다.
        self.format_mode = "B"
        self.on_status = on_status          # fn(message: str) — 웹 UI 진행 표시용
        self.login_prompt = login_prompt    # 선택: 지정 시 자동 감지 대신 호출 (미사용 시 자동 감지)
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

    def _current_page(self):
        """사용자가 탭을 닫거나 새 탭에서 로그인하는 경우에 대비해 살아있는 페이지를 반환."""
        try:
            if self.page and not self.page.is_closed():
                return self.page
        except Exception:
            pass
        pages = [p for p in (self.context.pages if self.context else []) if not p.is_closed()]
        self.page = pages[0] if pages else self.context.new_page()
        return self.page

    def _is_login_page(self) -> bool:
        return "nid.naver.com" in self._current_page().url

    def _wait_for_login(self, timeout_sec: int = 600):
        """열린 크롬 창에서 사용자가 로그인을 마치면 자동 감지하고 리턴한다.
        (버튼 클릭·Enter 등 별도 확인 절차 없음 — URL 이 로그인 페이지를
        벗어나는 순간 계속 진행)"""
        self._log("네이버 로그인 대기 중 — 열린 크롬 창에서 로그인하면 자동으로 이어서 진행됩니다.")
        deadline = time.time() + timeout_sec
        while time.time() < deadline:
            try:
                if not self._is_login_page():
                    self._log("로그인 감지 — 자동 입력을 계속 진행합니다.")
                    time.sleep(1.5)  # 로그인 직후 리다이렉트 안정화
                    return
            except Exception:
                pass
            time.sleep(2)
        raise RuntimeError("로그인 대기 시간(10분)을 초과했습니다. 다시 시도해 주세요.")

    def ensure_login_and_open_editor(self):
        """글쓰기 페이지 진입. 세션 만료 시 로그인 자동 감지 후 재시도."""
        url = sel.WRITE_URL.format(blog_id=self.blog_id)
        for attempt in range(4):
            self._log("네이버 글쓰기 페이지로 이동 중...")
            self.page = self._current_page()
            self.page.goto(url, wait_until="domcontentloaded")
            self.page.wait_for_timeout(3000)
            if self._is_login_page():
                if self.login_prompt:
                    self.login_prompt()
                else:
                    self._wait_for_login()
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
        """사람다운 속도로 텍스트 입력(봇 탐지 우회) 및 에디터 경합 방지를 위해
        랜덤 글자수가 아닌 '어절(띄어쓰기) 단위'로 쪼개어 입력한다.

        모든 입력은 insert_text(Playwright 내장)로 통일한다.
        이모지 포함 청크는 렌더링 완료 대기 시간을 그래핌 단위로 주어 유실 없이 입력한다."""
        words = text.split(" ")
        for i, word in enumerate(words):
            chunk = word + (" " if i < len(words) - 1 else "")
            if not chunk:
                continue

            # 이모지나 하트, 별, 국기 등 특수문자 대응
            has_emoji = any(
                (0x1F300 <= ord(c) <= 0x1FAFF)
                or (0x2600 <= ord(c) <= 0x27BF)
                or (0xFE00 <= ord(c) <= 0xFE0F)
                or (0x200D == ord(c))
                or (0x1F1E0 <= ord(c) <= 0x1F1FF)
                for c in chunk
            )
            
            if has_emoji:
                # 이모지가 포함된 단어는 글자가 잘리는 현상을 완벽하게 방지하기 위해
                # 실제 화면에 표시되는 문자(그래핌) 단위로 쪼개어 입력하고 대기합니다.
                graphemes = _split_graphemes(chunk)
                for g in graphemes:
                    self.page.keyboard.insert_text(g)
                    time.sleep(random.uniform(0.1, 0.2))  # 이모지 문자간 충분한 렌더링 렉 대기
                time.sleep(random.uniform(0.3, 0.5))  # 이모지 단어 입력 후 추가 대기
            else:
                self.page.keyboard.insert_text(chunk)
                time.sleep(random.uniform(0.08, 0.2))

    def _press(self, key: str, times: int = 1):
        for _ in range(times):
            self.page.keyboard.press(key)
            human_pause(0.01, 0.04)

    # ---------- 커서 유틸 ----------
    # 주의 1: End 키는 절대 쓰지 않는다. End 는 "문단 끝"이 아니라 "보이는 줄 끝"으로만
    #   이동해서, 줄바꿈된 긴 문단 중간에 Enter 가 들어가 문단이 쪼개지는 원인이었다.
    # 주의 2: Shift+화살표 선택 조작도 금지. 진짜 선택 상태는 숨은 iframe 안에 있어
    #   화면 DOM 에선 읽을 수 없고, 보이지 않는 선택이 남으면 다음 입력이
    #   기존 텍스트를 통째로 교체해 버린다.

    def _caret_at_document_end(self) -> bool:
        """캐럿이 본문 마지막 문단의 맨 끝에 있는지 DOM 으로 검증."""
        try:
            return bool(self.frame.evaluate(
                """(paraSel) => {
                    const s = document.getSelection();
                    if (!s || !s.rangeCount || !s.isCollapsed) return false;
                    const ps = document.querySelectorAll(paraSel);
                    if (!ps.length) return false;
                    const last = ps[ps.length - 1];
                    let el = s.anchorNode.nodeType === 1 ? s.anchorNode : s.anchorNode.parentElement;
                    if (el !== last && !last.contains(el)) return false;
                    const r = document.createRange();
                    r.selectNodeContents(last);
                    const c = s.getRangeAt(0);
                    r.setStart(c.endContainer, c.endOffset);
                    return r.toString().replace(/[\\u200b\\s]/g, '').length === 0;
                }""",
                sel.BODY_PARAGRAPHS,
            ))
        except Exception:
            return False

    def _caret_to_document_end(self):
        """커서를 본문 맨 끝으로 확실히 이동한다.

        Ctrl+End 는 에디터 내부 모델이 처리하는 검증된 키다. 실패 시 마지막
        문단 클릭(내부 캐럿 설정) 후 재시도. JS 로 DOM 선택을 직접 세팅하는
        방식은 내부 모델이 무시하므로 쓰지 않는다 (계측으로 확인)."""
        for attempt in range(3):
            try:
                self.page.keyboard.press("Control+End")
            except Exception:
                pass
            human_pause(0.15, 0.3)
            if self._caret_at_document_end():
                return
            # 포커스가 에디터 밖일 수 있다 — 마지막 문단을 클릭해 캐럿을 넣고 재시도
            try:
                self.frame.locator(sel.BODY_PARAGRAPHS).last.click(timeout=2000)
            except Exception:
                self._click_first(sel.BODY_AREA, timeout=2000, quiet=True)
            human_pause(0.1, 0.2)
        self._log("⚠ 문서 끝 커서 확정 실패 — 현재 위치에서 계속합니다.")

    def _focus_body_end(self):
        """본문 맨 끝으로 커서 이동. 클릭은 포커스 확보용일 뿐이고
        (클릭 지점=문단 중간에 커서가 남는 사고 방지) 실제 위치는 문서 끝으로 강제한다."""
        try:
            self.frame.locator(sel.BODY_PARAGRAPHS).last.click(timeout=3000)
        except Exception:
            self._click_first(sel.BODY_AREA)
        self._caret_to_document_end()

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
                        if (want.startsWith('#')) {
                            const wantHex = want.replace('#', '').toLowerCase();
                            if (c.toLowerCase() === wantHex) {
                                score = 10000;
                            } else {
                                // fallback to yellow if exact hex not found
                                score = r + g - 2*b - Math.abs(r-g);
                            }
                        }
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

    def _pick_palette_none(self, toolbar_candidates: list[str]) -> bool:
        """팔레트를 열고 '색상 없음' 스와치를 클릭해 해당 서식을 끈다.
        (배경색/글자색 팔레트 공통 — se-color-palette-no-color, 계측으로 확인)"""
        if not self._click_first(toolbar_candidates):
            return False
        self.page.wait_for_timeout(400)
        try:
            clicked = self.frame.evaluate(
                """() => {
                    const els = Array.from(document.querySelectorAll(
                        '.se-color-palette-no-color, button[data-color=""]'))
                        .filter(el => el.offsetParent !== null);
                    if (!els.length) return false;
                    els[0].click();
                    return true;
                }"""
            )
        except Exception:
            clicked = False
        if clicked:
            human_pause()
            return True
        self._press("Escape")
        print("[typer] 팔레트에서 '색상 없음'을 찾지 못했습니다.")
        return False

    # ---------- 서식 적용 ----------
    # 유일한 방식: run 마다 "서식 켜기 → 타이핑 → 서식 끄기".
    # 접힌 커서에서의 토글(Ctrl+B, 팔레트 색/색상 없음)은 insert_text 에
    # 그대로 상속·해제됨을 실측으로 검증했다. 선택/커서 이동이 없어서
    # 문단 구조가 깨질 경로 자체가 없다.

    def _write_paragraph_runs(self, runs: list[dict]):
        for run in runs:
            text = run.get("text", "")
            if not text:
                continue
            bold = bool(run.get("bold"))
            highlight = bool(run.get("highlight"))
            red = run.get("color") == "red"

            # 형광펜(노란색) 적용된 텍스트는 볼드 표시를 해제한다
            if highlight:
                bold = False

            if bold:
                self.page.keyboard.press("Control+b")
                human_pause()
            if highlight:
                if not self._pick_palette_color(sel.TOOLBAR_BG_COLOR, "#fff8b2"):
                    highlight = False
                    self.skipped.append(f"형광펜 적용 실패: {text[:20]}")
            if red:
                if not self._pick_palette_color(sel.TOOLBAR_FONT_COLOR, "red"):
                    red = False
                    self.skipped.append(f"빨간 글자 적용 실패: {text[:20]}")
            self._type_text(text)
            if bold:
                self.page.keyboard.press("Control+b")
                human_pause()
            if highlight:
                if not self._pick_palette_none(sel.TOOLBAR_BG_COLOR):
                    self.skipped.append(f"형광펜 끄기 실패 — 이후 형광펜이 이어질 수 있음: {text[:20]}")
            if red:
                if not self._pick_palette_none(sel.TOOLBAR_FONT_COLOR):
                    self.skipped.append(f"글자색 복귀 실패 — 이후 빨간 글자가 이어질 수 있음: {text[:20]}")

    # ---------- 블록 입력 ----------

    def write_title(self, title: str):
        if not self._click_first(sel.TITLE_AREA):
            raise RuntimeError("제목 영역을 찾지 못했습니다.")
        self._type_text(title)
        block_pause()

    def _last_para_text(self):
        try:
            return self.frame.evaluate(
                """(paraSel) => {
                    const ps = document.querySelectorAll(paraSel);
                    return ps.length ? ps[ps.length - 1].textContent : null;
                }""", sel.BODY_PARAGRAPHS)
        except Exception:
            return None

    def write_paragraph(self, block: dict):
        """문단 입력. 서식(볼드/색상/형광펜)을 보존하기 위해 재입력은 하지 않는다.
        불일치 시 경고 로그만 남기고 다음 블록으로 진행한다."""
        runs = block.get("runs", [])
        self._write_paragraph_runs(runs)
        human_pause(0.2, 0.4)
        self._press("Enter")

    def write_blank(self):
        self._press("Enter")

    def write_section_quote(self, block: dict):
        text = block.get("text", "")

        # [핵심] 인용구 탈출 공간 사전 확보
        # 인용구 생성 전에 미리 엔터를 1번 쳐서 아래쪽에 예비용 빈 문단을 확실하게 확보하고 위로 올라갑니다.
        self._focus_body_end()
        self._press("Enter")
        self._press("ArrowUp")
        self.page.wait_for_timeout(200)

        # 인용구 버튼 클릭 → 현재 커서 위치의 빈 문단이 인용구로 변환됨
        if not self._click_first(sel.TOOLBAR_QUOTE):
            raise RuntimeError("인용구 버튼을 찾지 못했습니다.")
        self.page.wait_for_timeout(400)
        # 드롭다운에서 "세로 라인" 선택 (드롭다운 없이 바로 삽입되는 버전도 있음)
        self._click_first(sel.QUOTE_VERTICAL_LINE, timeout=2000, quiet=True)
        self.page.wait_for_timeout(400)
        self._type_text(text)
        self.page.wait_for_timeout(300)

        # 탈출: 미리 확보해둔 빈 문단이 바로 아래에 있으므로, 방향키(ArrowDown) 2번으로 탈출합니다.
        self._press("ArrowDown", 2)
        self.page.wait_for_timeout(200)

        # 만약 갇혀있다면 최후의 보루로 문서 끝 이동
        if self._caret_in_quote():
            self._caret_to_document_end()

    def _has_paragraph_after_quote(self) -> bool:
        """마지막 인용구 컴포넌트 '뒤'에 본문 텍스트 문단이 존재하는지."""
        try:
            return bool(self.frame.evaluate(
                """() => {
                    const comps = Array.from(document.querySelectorAll('.se-component'));
                    let qi = -1;
                    comps.forEach((c, i) => { if (/se-quotation/.test(c.className)) qi = i; });
                    if (qi < 0) return false;
                    return comps.slice(qi + 1).some(c =>
                        /se-text/.test(c.className) && c.querySelector('.se-text-paragraph'));
                }"""))
        except Exception:
            return False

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
        self._press("Enter")
        self._type_text(" ".join(f"#{t}" for t in tags))
        self._log("태그는 본문 하단에 #텍스트로 입력했습니다. 발행 시 태그란에 옮겨 주세요.")

    # ---------- 결과 검증 (DOM 추출 → 원본 대조) ----------

    _EXTRACT_JS = r"""() => {
        const main = document.querySelector('.se-main-container') || document;
        const out = [];
        for (const c of main.querySelectorAll('.se-component')) {
            const cl = c.className || '';
            if (/se-documentTitle/.test(cl)) continue;
            if (/se-horizontalLine/.test(cl)) { out.push({kind:'divider'}); continue; }
            if (/se-quotation/.test(cl)) {
                // 인용구 본문만 추출 (출처란 '.se-quotation-source' 플레이스홀더 제외)
                const body = c.querySelector('.se-quotation-body, .se-text-paragraph');
                const txt = body ? body.textContent : c.textContent;
                // '출처 입력' 등 에디터 기본 플레이스홀더 텍스트 제거
                const clean = txt.replace(/출처\s*입력/g, '').replace(/내용을\s*입력하세요\.?/g, '');
                out.push({kind:'quote', text: clean});
                continue;
            }
            if (/se-image/.test(cl)) { out.push({kind:'image'}); continue; }
            if (!/se-text/.test(cl)) continue;
            for (const p of c.querySelectorAll('.se-text-paragraph')) {
                const runs = [];
                const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
                let n;
                while ((n = walker.nextNode())) {
                    const t = n.textContent;
                    if (!t) continue;
                    const el = n.parentElement;
                    const cs = getComputedStyle(el);
                    const bold = !!el.closest('b,strong') || parseInt(cs.fontWeight, 10) >= 700;
                    const hl = !!el.closest('mark, .se-highlight');
                    const m = (cs.color || '').match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)/);
                    const red = !!(m && +m[1] > 180 && +m[2] < 100 && +m[3] < 100);
                    runs.push({text: t, bold, hl, red});
                }
                out.push({kind:'para', runs});
            }
        }
        const titleEl = main.querySelector('.se-documentTitle .se-text-paragraph');
        return {title: titleEl ? titleEl.textContent : '', blocks: out};
    }"""

    @staticmethod
    def _merge_runs(runs: list[dict]) -> list[dict]:
        """같은 서식이 이어지는 조각을 합치고 텍스트를 정규화한다."""
        merged = []
        for r in runs:
            t = _norm_text(r.get("text", ""))
            if not t:
                continue
            key = (bool(r.get("bold")), bool(r.get("hl")), bool(r.get("red")))
            if merged and merged[-1][0] == key:
                merged[-1] = (key, merged[-1][1] + t)
            else:
                merged.append((key, t))
        return [{"bold": k[0], "hl": k[1], "red": k[2], "text": t} for k, t in merged]

    @classmethod
    def _expected_blocks(cls, post: dict) -> list[dict]:
        """post JSON → 기대 블록 시퀀스 (추출 결과와 같은 꼴)."""
        seq = []
        for block in post.get("blocks", []):
            t = block.get("type")
            if t == "paragraph":
                runs = []
                for r in block.get("runs", []):
                    bold_val = bool(r.get("bold"))
                    hl_val = bool(r.get("highlight"))
                    # 형광펜이면 볼드는 무조건 해제됨을 기대값에도 반영
                    if hl_val:
                        bold_val = False
                    
                    runs.append({"text": r.get("text", ""), "bold": bold_val,
                             "hl": hl_val, "red": r.get("color") == "red"})
                seq.append({"kind": "para", "runs": cls._merge_runs(runs)})
            elif t == "blank":
                seq.append({"kind": "para", "runs": []})
            elif t == "section_quote":
                seq.append({"kind": "quote", "text": block.get("text", "")})
            elif t == "divider":
                seq.append({"kind": "divider"})
            elif t == "image":
                if block.get("filename"):
                    seq.append({"kind": "image"})
                else:
                    seq.append({"kind": "para", "runs": []})  # 자리만 빈 줄로
        tags = post.get("tags") or []
        if tags:
            seq.append({"kind": "para", "runs": []})
            seq.append({"kind": "para", "runs": cls._merge_runs(
                [{"text": " ".join(f"#{t}" for t in tags), "bold": False, "hl": False, "red": False}])})
        return seq

    def verify_against(self, post: dict) -> list[str]:
        """화면 DOM 에서 결과를 추출해 원본 post 와 대조. 불일치 목록을 반환한다."""
        try:
            got = self.frame.evaluate(self._EXTRACT_JS)
        except Exception as e:
            return [f"검증 추출 실패: {e}"]
        diffs: list[str] = []
        # 제목
        want_title = _norm_text(post.get("title", "")).strip()
        got_title = _norm_text(got.get("title", "")).strip()
        if want_title and got_title != want_title:
            diffs.append(f"제목 불일치: 기대 '{want_title}' / 실제 '{got_title}'")
        # 본문 (뒤쪽 빈 문단은 양쪽 모두 무시)
        def strip_tail(blocks):
            b = list(blocks)
            while b and b[-1].get("kind") == "para" and not b[-1].get("runs"):
                b.pop()
            return b
        want = strip_tail(self._expected_blocks(post))
        actual = []
        for blk in got.get("blocks", []):
            if blk.get("kind") == "para":
                actual.append({"kind": "para", "runs": self._merge_runs(blk.get("runs", []))})
            elif blk.get("kind") == "quote":
                actual.append({"kind": "quote", "text": blk.get("text", "")})
            else:
                actual.append(blk)
        actual = strip_tail(actual)
        if len(want) != len(actual):
            diffs.append(f"블록 수 불일치: 기대 {len(want)} / 실제 {len(actual)}")
        for i in range(max(len(want), len(actual))):
            w = want[i] if i < len(want) else None
            a = actual[i] if i < len(actual) else None
            pos = f"[{i + 1}]"
            if w is None:
                diffs.append(f"{pos} 원본에 없는 블록: {str(a)[:60]}")
                continue
            if a is None:
                diffs.append(f"{pos} 누락된 블록: {str(w)[:60]}")
                continue
            if w["kind"] != a["kind"]:
                diffs.append(f"{pos} 종류 불일치: 기대 {w['kind']} / 실제 {a['kind']}")
                continue
            if w["kind"] == "quote":
                if _norm_text(w.get("text", "")).strip() != _norm_text(a.get("text", "")).strip():
                    diffs.append(f"{pos} 인용구 불일치: 기대 '{w.get('text', '')[:30]}' / 실제 '{_norm_text(a.get('text', ''))[:30]}'")
            elif w["kind"] == "para":
                if w["runs"] != a["runs"]:
                    wt = "".join(r["text"] for r in w["runs"])
                    at = "".join(r["text"] for r in a["runs"])
                    if wt != at:
                        diffs.append(f"{pos} 문단 텍스트 불일치: 기대 '{wt[:40]}' / 실제 '{at[:40]}'")
                    else:
                        diffs.append(f"{pos} 문단 서식 불일치: '{wt[:30]}'")
        return diffs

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

        # [전처리] 인용구 직후에 불필요한 빈 간격(blank)이 들어가는 현상 원천 차단
        blocks = post.get("blocks", [])
        filtered_blocks = []
        prev_was_quote = False
        for b in blocks:
            bt = b.get("type")
            if prev_was_quote and bt == "blank":
                continue
            if prev_was_quote and bt == "paragraph" and not b.get("runs"):
                continue
            
            filtered_blocks.append(b)
            if bt in ("section_quote", "quote"):
                prev_was_quote = True
            else:
                prev_was_quote = False
        post["blocks"] = filtered_blocks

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

        self._log("입력 결과를 원본과 대조 검증 중...")
        diffs = self.verify_against(post)
        if diffs:
            self._log(f"⚠ 검증에서 불일치 {len(diffs)}건 발견")
            for d in diffs[:20]:
                self._log(f"  · {d}")
                self.skipped.append(f"검증: {d}")
        else:
            self._log("✅ 검증 통과 — 원본과 완전히 일치합니다.")

        self._with_retry("임시저장", self.temp_save)
        self._report()
        return {"skipped": self.skipped, "manual_images": self.manual_images,
                "verify_diffs": diffs}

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
