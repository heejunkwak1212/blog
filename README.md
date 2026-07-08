# 프롬나우 블로그 스튜디오

주제 입력 → Claude API 글 생성 → 화면에서 편집(서식·이미지) → 버튼 클릭으로
네이버 스마트에디터 ONE 에 서식 포함 자동 입력 → **임시저장까지만**.
발행은 항상 사용자가 검수 후 크롬 창에서 직접 한다.

**구조**: 내 컴퓨터에서만 도는 파이썬 프로그램이며, 조작 화면만 브라우저 탭
(`http://127.0.0.1:8777`, 외부 접속 불가)이다. 네이버 자동 타이핑은 이 프로그램이
내 PC의 크롬을 직접 조종하는 방식으로, 외부 서버는 일절 없다.

## 1. 최초 설정 (한 번만)

```bash
pip install -r requirements.txt
playwright install chromium
```

`.env` 파일을 열어 API 키를 넣는다 (오픈라우터 권장):

```
OPENROUTER_API_KEY=sk-or-...   ← openrouter.ai → 로그인 → Keys 에서 발급 (크레딧 충전 필요)
NAVER_BLOG_ID=fromnowstudio
```

오픈라우터 키가 비어 있으면 `ANTHROPIC_API_KEY` 를 대신 사용한다.
모델은 `OPENROUTER_MODEL`(기본 `anthropic/claude-sonnet-4.6`)로 바꿀 수 있다.

⚠ 네이버 계정 ID/PW 는 어디에도 저장하지 않는다. 최초 자동 입력 때 크롬 창에서
직접 로그인하면 이후에는 `browser_profile/` 세션이 유지되어 생략된다.

## 2. 실행

**`블로그스튜디오 시작.bat` 더블클릭** → 브라우저가 자동으로 열린다.

화면 사용 흐름:

1. 왼쪽에서 주제 입력 → **✦ 글 생성**
2. 가운데 편집기에서 수정 — 텍스트 드래그 후 상단 툴바로 **굵게/형광펜/빨강**,
   블록 추가/이동/삭제, 이미지 블록에서 **사진 선택**으로 첨부
3. **미리보기**로 네이버에서 보일 모습 확인
4. **네이버에 자동 입력 ▸** → 크롬 창이 열리고 자동 타이핑 → 임시저장
   (최초 1회 로그인 필요 시 화면의 [로그인 완료] 버튼 사용)
5. 완료 후 크롬 창에서 검수하고 **직접 발행**

터미널(CLI)로도 동일하게 쓸 수 있다:

```bash
python run.py --topic "겨울방학 중등 문법 특강 안내"          # 전체 파이프라인
python run.py --topic "..." --generate-only                    # 생성+미리보기만
python run.py --type-only --post posts/2026-07-07_겨울방학.json # 입력만
```

## 3. 글 스타일 바꾸기

글의 톤/구조/강조 규칙은 **전부 `prompts/blog_style.md` 한 파일**에 있다.
이 파일만 수정하면 생성되는 글이 바뀐다. 코드는 건드릴 필요 없다.

## 4. 자동 입력이 일부 실패할 때

네이버가 에디터 클래스명을 바꾸면 특정 서식이 스킵될 수 있다. 작업 완료 패널에
"스킵된 블록"이 표시되며, 셀렉터는 전부 `naver_selectors.py` 한 파일의 후보
리스트에 있으니 크롬 창에서 F12 로 확인해 해당 리스트만 고치면 된다.

서식 입력이 불안정하면 `.env` 의 `FORMAT_MODE` 를 `A` ↔ `B` 로 바꿔 시도한다.

## 5. 파일 구조

```
블로그스튜디오 시작.bat   ★ 더블클릭 실행
app.py                  로컬 웹앱 서버 (127.0.0.1 전용)
templates/index.html    웹 화면 (편집기 + 작업 패널)
run.py                  CLI 진입점 (웹 없이도 사용 가능)
generator.py            Claude API 호출 → post JSON 생성
preview.py              post JSON → HTML 미리보기
typer_bot.py            Playwright 스마트에디터 자동 입력 (임시저장까지만)
naver_selectors.py      에디터 셀렉터 후보 모음 (유지보수 지점)
prompts/blog_style.md   ★ 글 스타일 프롬프트 (자유롭게 수정)
posts/                  생성된 글 JSON + 미리보기 HTML
images/                 첨부 이미지 저장소 (화면에서 업로드하면 여기 저장됨)
browser_profile/        네이버 로그인 세션 (절대 공유/커밋 금지)
```
