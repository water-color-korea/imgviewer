"""윈도우 관련 기능: 탐색기 열기, 배경화면, 휴지통, 연결 프로그램 등록"""
import os
import subprocess
import sys

APP_ID = "WaterImageViewer"
APP_NAME = "이미지 뷰어"
PROG_ID = APP_ID + ".Image"
IS_WIN = sys.platform.startswith("win")

ASSOC_EXTS = [".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".bmp", ".webp", ".tif", ".tiff",
              ".tga", ".ico", ".psd", ".heic", ".heif", ".avif", ".svg", ".zip", ".cbz"]


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def icon_path():
    for base in (app_dir(), getattr(sys, "_MEIPASS", "")):
        p = os.path.join(base, "icon.ico")
        if base and os.path.exists(p):
            return p
    return ""


def open_folder(path):
    if IS_WIN:
        os.startfile(path)
    else:
        subprocess.Popen(["xdg-open", path])


def show_in_explorer(path):
    """탐색기에서 파일을 선택한 상태로 열기"""
    if IS_WIN:
        subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
    else:
        open_folder(os.path.dirname(path))


def move_to_trash(path):
    from send2trash import send2trash
    send2trash(path)


def set_wallpaper(path):
    if not IS_WIN:
        raise RuntimeError("윈도우에서만 됩니다")
    import ctypes
    ok = ctypes.windll.user32.SystemParametersInfoW(20, 0, os.path.abspath(path), 3)
    if not ok:
        raise RuntimeError("배경화면을 바꾸지 못했습니다")


def _launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" "%1"'
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    main = os.path.join(app_dir(), "main.py")
    return f'"{exe}" "{main}" "%1"'


def register_associations():
    """'연결 프로그램' 목록과 윈도우 '기본 앱' 설정에 이 뷰어를 등록 (관리자 권한 필요 없음)"""
    if not IS_WIN:
        raise RuntimeError("윈도우에서만 됩니다")
    import winreg as R
    HK = R.HKEY_CURRENT_USER
    cmd = _launch_command()
    icon = icon_path()

    def setv(path, name, value, kind=R.REG_SZ):
        with R.CreateKey(HK, path) as k:
            R.SetValueEx(k, name, 0, kind, value)

    base = rf"Software\Classes\{PROG_ID}"
    setv(base, "", f"{APP_NAME} 파일")
    setv(base, "FriendlyTypeName", f"{APP_NAME} 파일")
    if icon:
        setv(base + r"\DefaultIcon", "", icon)
    setv(base + r"\shell\open", "FriendlyAppName", APP_NAME)
    setv(base + r"\shell\open\command", "", cmd)
    if getattr(sys, "frozen", False):
        exe_name = os.path.basename(sys.executable)
        ap = rf"Software\Classes\Applications\{exe_name}"
        setv(ap, "FriendlyAppName", APP_NAME)
        setv(ap + r"\shell\open\command", "", cmd)
        for ext in ASSOC_EXTS:
            setv(ap + r"\SupportedTypes", ext, "")

    cap = rf"Software\{APP_ID}\Capabilities"
    setv(cap, "ApplicationName", APP_NAME)
    setv(cap, "ApplicationDescription", "빠르고 가벼운 이미지·만화 뷰어 - 블루로켓(전종근) 개발")
    if icon:
        setv(cap, "ApplicationIcon", icon)
    for ext in ASSOC_EXTS:
        setv(cap + r"\FileAssociations", ext, PROG_ID)
        setv(rf"Software\Classes\{ext}\OpenWithProgids", PROG_ID, b"", R.REG_NONE)
    setv(r"Software\RegisteredApplications", APP_NAME, cap)
    _notify()


def unregister_associations():
    if not IS_WIN:
        return
    import winreg as R
    HK = R.HKEY_CURRENT_USER

    def delete_tree(path):
        try:
            with R.OpenKey(HK, path, 0, R.KEY_ALL_ACCESS) as k:
                while True:
                    try:
                        sub = R.EnumKey(k, 0)
                    except OSError:
                        break
                    delete_tree(path + "\\" + sub)
            R.DeleteKey(HK, path)
        except OSError:
            pass

    delete_tree(rf"Software\Classes\{PROG_ID}")
    delete_tree(rf"Software\{APP_ID}")
    if getattr(sys, "frozen", False):
        delete_tree(rf"Software\Classes\Applications\{os.path.basename(sys.executable)}")
    for ext in ASSOC_EXTS:
        try:
            with R.OpenKey(HK, rf"Software\Classes\{ext}\OpenWithProgids", 0, R.KEY_SET_VALUE) as k:
                R.DeleteValue(k, PROG_ID)
        except OSError:
            pass
    try:
        with R.OpenKey(HK, r"Software\RegisteredApplications", 0, R.KEY_SET_VALUE) as k:
            R.DeleteValue(k, APP_NAME)
    except OSError:
        pass
    _notify()


def _notify():
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception:
        pass


def open_default_apps_settings():
    if IS_WIN:
        try:
            os.startfile(f"ms-settings:defaultapps?registeredAppUser={APP_NAME}")
        except Exception:
            os.startfile("ms-settings:defaultapps")
