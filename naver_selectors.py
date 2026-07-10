# -*- coding: utf-8 -*-
"""네이버 스마트에디터 ONE 셀렉터 모음.

(파일명이 selectors.py 가 아닌 이유: 표준 라이브러리 selectors 모듈을 가리면
 asyncio/Playwright 가 임포트 단계에서 깨지기 때문)

스마트에디터는 업데이트로 클래스명이 바뀔 수 있으므로 모든 셀렉터를
"후보 리스트"로 관리한다. typer_bot 은 리스트를 앞에서부터 순차 시도한다.
실제 화면에서 안 맞으면 headless=False 창에서 F12 로 inspect 해서
이 파일의 후보만 고치면 된다.
"""

WRITE_URL = "https://blog.naver.com/{blog_id}?Redirect=Write"
LOGIN_URL = "https://nid.naver.com/nidlogin.login"

# 에디터가 로드된 frame 을 찾기 위한 단서 (frame URL 에 포함되는 문자열)
EDITOR_FRAME_URL_HINTS = ["PostWriteForm", "postwrite", "Redirect=Write"]
# frame 내부에 존재하면 에디터 frame 으로 판정하는 셀렉터
EDITOR_READY = [
    ".se-content",
    ".se-container",
    "div.se-component",
]

# "작성 중인 글이 있습니다" 팝업 → "취소" = 새로 작성
DRAFT_POPUP = [
    ".se-popup-container",
    ".se-popup",
]
DRAFT_POPUP_NEW_POST = [
    ".se-popup-button-cancel",
    ".se-popup .se-popup-button-cancel",
    ".se-popup-container button:has-text('취소')",
]

# 최초 진입 시 뜨는 도움말/가이드 패널 닫기
HELP_PANEL_CLOSE = [
    "button.se-help-panel-close-button",
    ".se-help-panel-close-button",
    "article.se-help-panel button[aria-label*='닫기']",
]

# 제목 영역
TITLE_AREA = [
    ".se-section-documentTitle .se-text-paragraph",
    ".se-documentTitle .se-text-paragraph",
    ".se-title-text",
]

# 본문 텍스트 영역 (첫 문단)
BODY_AREA = [
    ".se-section-text .se-text-paragraph",
    ".se-component.se-text .se-text-paragraph",
    ".se-main-container .se-text-paragraph",
]
# 본문 마지막 문단 (커서 복귀용) — typer_bot 에서 .last 로 사용
BODY_PARAGRAPHS = ".se-section-text .se-text-paragraph, .se-component.se-text .se-text-paragraph"

# ---- 툴바 ----
TOOLBAR_BOLD = [
    "button[data-name='bold']",
    ".se-toolbar-item-bold button",
    "button[aria-label*='굵게']",
    "button[title*='굵게']",
]
# 글자색 (빨간 글씨)
TOOLBAR_FONT_COLOR = [
    "button.se-font-color-toolbar-button",
    "button[data-log='prt.color']",
    "button[data-name='font-color']",
    ".se-toolbar-item-font-color button.se-toolbar-option-expand-button",
    ".se-toolbar-item-font-color button",
    "button[aria-label*='글자색']",
]
# 글자 배경색 (형광펜)
TOOLBAR_BG_COLOR = [
    "button.se-background-color-toolbar-button",
    "button[data-log='prt.bgcolor']",
    "button[data-name='background-color']",
    ".se-toolbar-item-background-color button.se-toolbar-option-expand-button",
    ".se-toolbar-item-background-color button",
    "button[aria-label*='배경색']",
]
# 색상 팔레트 레이어 (글자색/배경색 공통)
COLOR_PALETTE_LAYER = [
    ".se-color-palette",
    ".se-toolbar-option-color-layer",
    "[class*='color-palette']",
]
# 팔레트 안 색상 버튼들 (data-color 속성 스캔용)
COLOR_SWATCHES = "button[data-color], .se-color-palette button"

# 인용구
TOOLBAR_QUOTE = [
    "button[data-name='quotation']",
    ".se-toolbar-item-quotation button.se-toolbar-option-expand-button",
    ".se-toolbar-item-quotation button",
    "button[aria-label*='인용구']",
]
# 인용구 드롭다운에서 "세로 라인" 스타일
QUOTE_VERTICAL_LINE = [
    "button[data-value='quotation_line']",
    "button[data-log='quotation.line']",
    ".se-toolbar-option-quotation button:nth-child(2)",
    "button:has-text('세로 라인')",
]
# 커서가 인용구 블록 안에 있는지 판정할 때 쓰는 컴포넌트 셀렉터
QUOTE_COMPONENT = ".se-component.se-quotation, .se-quotation"

# 구분선
TOOLBAR_DIVIDER = [
    "button[data-name='horizontal-line']",
    ".se-toolbar-item-horizontal-line button.se-toolbar-option-expand-button",
    ".se-toolbar-item-horizontal-line button",
    "button[aria-label*='구분선']",
]
DIVIDER_STYLE_OPTION = [
    "button[data-value='line1']",
    ".se-toolbar-option-horizontal-line button",
]

# 사진 업로드
TOOLBAR_IMAGE = [
    "button[data-name='image']",
    ".se-toolbar-item-image button",
    "button[aria-label*='사진']",
]
IMAGE_COMPONENT = ".se-component.se-image, .se-image"

# 임시저장 ("저장" 버튼. "발행"은 절대 클릭하지 않는다)
SAVE_BUTTON = [
    "button.save_btn__bzc5B",
    "[class*='save_btn']",
    "button:has-text('저장'):not(:has-text('발행'))",
]
# 저장 완료 확인 (토스트 / 저장 횟수 카운트)
SAVE_CONFIRM = [
    ".se-toast",
    "[class*='toast']",
    "[class*='save_count']",
    "span.text__d09H7",
]
