@echo off
chcp 65001 >nul
cd /d "%~dp0"
title 프롬나우 블로그 스튜디오
echo.
echo   프롬나우 블로그 스튜디오를 시작합니다...
echo   잠시 후 브라우저가 자동으로 열립니다. (http://127.0.0.1:8777)
echo   이 검은 창은 앱이 도는 엔진이니 닫지 마세요. 끝낼 때 닫으면 됩니다.
echo.
py app.py
pause
