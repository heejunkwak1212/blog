import json
import os
import sys

# Windows 터미널(cp949) 환경에서 이모지(⚠, ✅ 등) 출력 시 깨짐 방지
sys.stdout.reconfigure(encoding='utf-8')

from typer_bot import TyperBot

def run_comprehensive_test():
    print("=== 스마트에디터 완벽 검증 테스트 시작 ===")
    
    # 극한의 경우의 수를 담은 테스트 페이로드
    test_post = {
        "title": "[테스트] 오차 0% 완벽 타이핑 검증 (이모지/서식/인용구)",
        "tags": ["테스트", "타이핑봇", "완벽검증"],
        "blocks": [
            # 1. 문서 시작부터 인용구가 있는 경우 (탈출 및 시작 위치 테스트)
            {
                "type": "section_quote",
                "text": "1단계: 문서의 시작부터 인용구가 등장할 때."
            },
            # 2. 극한의 이모지와 서식 조합 문단
            {
                "type": "paragraph",
                "runs": [
                    {"text": "일반 텍스트 입력 후 ", "bold": False, "color": "default", "highlight": False},
                    {"text": "극강의 이모지 폭격 👨‍👩‍👧❤️🇰🇷 ", "bold": True, "color": "red", "highlight": True},
                    {"text": "그리고 띄어쓰기 없이붙여쓰는텍스트.🤗잘리나요?", "bold": False, "color": "default", "highlight": False}
                ]
            },
            # 3. 구분선
            {
                "type": "divider"
            },
            # 4. 빈 줄 연속 3번
            {
                "type": "blank"
            },
            {
                "type": "blank"
            },
            {
                "type": "blank"
            },
            # 5. 특수문자 및 연속 띄어쓰기 문단
            {
                "type": "paragraph",
                "runs": [
                    {"text": "연속 띄어쓰기    테스트!@#$%^&*()_+~|{}[]", "bold": False, "color": "default", "highlight": False}
                ]
            },
            # 6. 연달아 나오는 인용구 (중복 생성 방지 테스트)
            {
                "type": "section_quote",
                "text": "두 번째 인용구: 연달아 나올 때 꼬이지 않는지 확인합니다."
            },
            {
                "type": "section_quote",
                "text": "세 번째 인용구: 연속 인용구 탈출 테스트입니다."
            },
            # 7. 마지막 블록이 인용구인 경우 (가장 악명 높았던 무한 갇힘 테스트)
            {
                "type": "section_quote",
                "text": "마지막 인용구: 문서의 맨 끝입니다. 여기서 안전하게 탈출해야 완벽합니다. 🤗"
            }
        ]
    }
    
    print("\n테스트 시나리오 구성 완료. 봇을 실행합니다...")
    bot = TyperBot()
    try:
        # 타이핑 봇 실행
        result = bot.run(test_post)
        
        print("\n=== 테스트 결과 분석 ===")
        diffs = result.get("verify_diffs", [])
        skipped = result.get("skipped", [])
        
        if not diffs and not skipped:
            print("✅ [성공] 100% 완벽하게 일치합니다! 오차, 유실, 꼬임이 0건입니다.")
        else:
            print("❌ [실패] 검증 과정에서 오류나 불일치가 발견되었습니다.")
            if diffs:
                print("  [불일치 내역]")
                for d in diffs:
                    print(f"   - {d}")
            if skipped:
                print("  [건너뛴/실패한 작업]")
                for s in skipped:
                    print(f"   - {s}")
                    
    except Exception as e:
        print(f"❌ [크래시 발생] 봇 실행 중 치명적 에러: {e}")
    finally:
        bot.close()

if __name__ == "__main__":
    run_comprehensive_test()
