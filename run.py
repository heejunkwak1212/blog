# -*- coding: utf-8 -*-
"""프롬나우 영어 네이버 블로그 자동 포스팅 — 엔트리포인트 CLI.

사용 예:
  python run.py --topic "겨울방학 중등 문법 특강 안내"          # 생성 → 미리보기 → 자동 입력 → 임시저장
  python run.py --topic "..." --generate-only                    # 글 생성 + 미리보기까지만
  python run.py --type-only --post posts/2026-07-07_겨울방학.json # 기존 JSON 으로 입력만
"""
import argparse
import sys
from pathlib import Path


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="프롬나우 영어 네이버 블로그 자동 포스팅")
    parser.add_argument("--topic", help="글 주제")
    parser.add_argument("--extra", help="글 생성 시 추가 지시사항 (선택)")
    parser.add_argument("--generate-only", action="store_true", help="글 생성 + 미리보기까지만 실행")
    parser.add_argument("--type-only", action="store_true", help="생성 없이 기존 JSON 으로 자동 입력만 실행")
    parser.add_argument("--post", help="--type-only 에서 사용할 post JSON 경로")
    parser.add_argument("--no-preview", action="store_true", help="미리보기 브라우저 자동 열기 생략")
    parser.add_argument("--format-mode", choices=["A", "B"], help="서식 입력 전략 (기본: .env 의 FORMAT_MODE)")
    args = parser.parse_args()

    if args.type_only:
        if not args.post:
            parser.error("--type-only 에는 --post posts/파일명.json 이 필요합니다.")
        json_path = Path(args.post)
        if not json_path.exists():
            parser.error(f"파일이 없습니다: {json_path}")
    else:
        if not args.topic:
            parser.error("--topic 이 필요합니다.")
        from generator import generate_post, save_post
        from preview import make_preview

        post = generate_post(args.topic, extra=args.extra)
        json_path = save_post(post, args.topic)
        make_preview(json_path, open_browser=not args.no_preview)

        if args.generate_only:
            print("\n[run] --generate-only: 여기서 종료합니다.")
            print(f"[run] 자동 입력은: python run.py --type-only --post \"{json_path}\"")
            return

        print("\n[run] 미리보기를 확인하세요. 이대로 네이버 에디터에 자동 입력할까요?")
        answer = input("계속하려면 Enter, 중단하려면 n 입력 → ").strip().lower()
        if answer == "n":
            print(f"[run] 중단했습니다. 나중에: python run.py --type-only --post \"{json_path}\"")
            return

    from typer_bot import type_post
    type_post(json_path, format_mode=args.format_mode)


if __name__ == "__main__":
    main()
