@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" goto run

echo 처음 실행이라 필요한 것을 설치합니다. 1~3분 정도 걸려요...
where py >nul 2>nul
if %errorlevel%==0 (
    py -3 -m venv .venv
) else (
    python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" goto nopython
".venv\Scripts\python.exe" -m pip install --upgrade pip -q
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto fail
rem 아이폰 사진(HEIC) 보기용 - 설치가 안 돼도 나머지는 정상 동작
".venv\Scripts\python.exe" -m pip install pillow-heif -q >nul 2>nul

:run
if exist "dist\ImageViewer\ImageViewer.exe" (
    start "" "dist\ImageViewer\ImageViewer.exe" %*
) else (
    start "" ".venv\Scripts\pythonw.exe" main.py %*
)
exit /b 0

:nopython
echo.
echo 파이썬이 설치되어 있지 않습니다. https://www.python.org 에서 설치한 뒤 다시 실행해 주세요.
echo 설치할 때 "Add python.exe to PATH" 를 꼭 체크하세요.
pause
exit /b 1

:fail
echo.
echo 설치 중 오류가 났습니다. 위 메시지를 확인해 주세요.
rmdir /s /q .venv
pause
exit /b 1
