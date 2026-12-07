@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo GitHub 에서 최신 버전을 받아옵니다...
git pull
if errorlevel 1 (
    echo 업데이트를 받지 못했습니다.
    pause
    exit /b 1
)
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt -q
)
if exist "dist\ImageViewer\ImageViewer.exe" (
    echo 실행 파일을 다시 만듭니다...
    call build.bat nopause
)
echo.
echo 업데이트 완료!
pause
