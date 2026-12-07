"""배포 파일 만들기 (build.bat 이 실행)
결과: release\\이미지뷰어_설치_<버전>.exe  (설치 파일 하나 — 이것만 나눠 주면 됨)
      release\\이미지뷰어_포터블_<버전>.zip (설치 없이 압축 풀어 쓰는 버전)
"""
import os
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.abspath(__file__))
os.chdir(ROOT)
PY = sys.executable
VERSION = re.search(r'"(.+?)"', open("iv/__init__.py", encoding="utf-8").read()).group(1)


def run(args):
    print(">", " ".join(args), flush=True)
    subprocess.check_call(args)


def pyinstaller(*args):
    run([PY, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN", *args])


def zip_dir(src, dst, prefix=""):
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for root, _, files in os.walk(src):
            for f in files:
                full = os.path.join(root, f)
                z.write(full, os.path.join(prefix, os.path.relpath(full, src)))


def main():
    # 버전 정보 파일에 버전 반영
    vi = open("version_info.txt", encoding="utf-8").read()
    nums = tuple(int(x) for x in VERSION.split(".")) + (0,) * (4 - len(VERSION.split(".")))
    vi = re.sub(r"filevers=\([^)]*\)", f"filevers={nums}", vi)
    vi = re.sub(r"prodvers=\([^)]*\)", f"prodvers={nums}", vi)
    vi = re.sub(r"'(File|Product)Version', '[^']*'", lambda m: f"'{m.group(1)}Version', '{VERSION}'", vi)
    vfile = os.path.join(ROOT, "version_info_build.txt")
    open(vfile, "w", encoding="utf-8").write(vi)

    print(f"\n[1/3] 프로그램 만드는 중 (버전 {VERSION})", flush=True)
    pyinstaller("--windowed", "--name", "ImageViewer", "--icon", "icon.ico",
                "--add-data", f"icon.ico{os.pathsep}.", "--version-file", vfile,
                "--exclude-module", "tkinter", "--exclude-module", "numpy",
                "--exclude-module", "PySide6.QtNetwork", "--exclude-module", "PySide6.QtDBus", "main.py")
    app = os.path.join("dist", "ImageViewer")
    shutil.copy2("icon.ico", app)

    print("\n[2/3] 설치 파일 만드는 중", flush=True)
    os.makedirs("build", exist_ok=True)
    zip_dir(app, os.path.join("installer", "app.zip"))
    with open(os.path.join("installer", "_version.py"), "w", encoding="utf-8") as f:
        f.write(f'VERSION = "{VERSION}"\n')
    icon = os.path.join(ROOT, "icon.ico")
    appzip = os.path.join(ROOT, "installer", "app.zip")
    pyinstaller("--onefile", "--windowed", "--name", "ImageViewer_Setup", "--icon", icon,
                "--add-data", f"{appzip}{os.pathsep}.", "--add-data", f"{icon}{os.pathsep}.",
                "--paths", os.path.join(ROOT, "installer"), "--distpath", os.path.join("build", "setup_dist"),
                "--workpath", os.path.join("build", "setup_work"), "--specpath", "build",
                os.path.join(ROOT, "installer", "setup.py"))

    print("\n[3/3] 배포 폴더 정리", flush=True)
    os.makedirs("release", exist_ok=True)
    setup_out = os.path.join("release", f"이미지뷰어_설치_{VERSION}.exe")
    shutil.copy2(os.path.join("build", "setup_dist", "ImageViewer_Setup.exe"), setup_out)
    portable = os.path.join("release", f"이미지뷰어_포터블_{VERSION}.zip")
    zip_dir(app, portable, prefix="이미지뷰어")
    os.remove(os.path.join("installer", "app.zip"))
    for p in (setup_out, portable):
        print(f"  {p}  ({os.path.getsize(p) / 1024 / 1024:.1f} MB)")
    print("\nBUILD_OK", flush=True)


if __name__ == "__main__":
    main()
