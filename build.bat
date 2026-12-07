@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem 실행 파일(ImageViewer.exe)을 만듭니다. 시작 속도가 빨라지고, 연결 프로그램 이름이 '이미지 뷰어'로 보입니다.
if not exist ".venv\Scripts\python.exe" (
    echo 먼저 start.bat 을 한 번 실행해 주세요.
    pause
    exit /b 1
)
tasklist /fi "imagename eq ImageViewer.exe" | find /i "ImageViewer.exe" >nul
if %errorlevel%==0 (
    echo 이미지 뷰어가 켜져 있습니다. 모두 닫고 다시 실행해 주세요.
    if not "%1"=="nopause" pause
    exit /b 1
)
".venv\Scripts\python.exe" -m pip install pyinstaller -q
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --name ImageViewer --icon icon.ico --add-data "icon.ico;." --version-file version_info.txt main.py
if errorlevel 1 (
    echo 만들기에 실패했습니다.
    if not "%1"=="nopause" pause
    exit /b 1
)
copy /y icon.ico "dist\ImageViewer\" >nul
echo.
echo 완료: dist\ImageViewer\ImageViewer.exe
echo 이제 start.bat 을 실행하면 이 실행 파일로 켜집니다.
if not "%1"=="nopause" pause
