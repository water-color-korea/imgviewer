"""이미지 뷰어 설치 프로그램 (배포용 설치 파일 하나로 만들어짐)
- 관리자 권한 없이 사용자 폴더(%LOCALAPPDATA%\\Programs\\ImageViewer)에 설치
- 시작 메뉴/바탕화면 바로가기, 사진 연결 프로그램 등록, 제어판 '앱 제거' 등록
- 같은 파일을 uninstall.exe 로 복사해 두고 --uninstall 로 제거
"""
import os
import shutil
import subprocess
import sys
import threading
import tkinter as tk
import zipfile
from tkinter import filedialog, messagebox, ttk

APP_NAME = "이미지 뷰어"
APP_ID = "WaterImageViewer"
EXE = "ImageViewer.exe"
try:
    from _version import VERSION
except Exception:
    VERSION = "1.0.0"
PUBLISHER = "블루로켓(전종근)"
UNINST_KEY = rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_ID}"
NO_WINDOW = 0x08000000


def res(name):
    return os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), name)


def default_dir():
    return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "Programs", "ImageViewer")


def shell_folder(name):
    """바탕화면·시작메뉴 실제 위치 (OneDrive 로 옮겨진 경우도 대응)"""
    ps = f"[Environment]::GetFolderPath('{name}')"
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                             text=True, creationflags=NO_WINDOW, timeout=20).stdout.strip()
        if out:
            return out
    except Exception:
        pass
    return os.path.join(os.path.expanduser("~"), "Desktop" if name == "Desktop" else "")


def make_shortcut(lnk, target, workdir):
    def q(s):
        return s.replace("'", "''")
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(lnk)}');"
          f"$s.TargetPath='{q(target)}';$s.WorkingDirectory='{q(workdir)}';"
          f"$s.IconLocation='{q(target)},0';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=NO_WINDOW, timeout=30)


def start_menu_lnk():
    return os.path.join(shell_folder("Programs"), APP_NAME + ".lnk")


def desktop_lnk():
    return os.path.join(shell_folder("Desktop"), APP_NAME + ".lnk")


def kill_running():
    subprocess.run(["taskkill", "/f", "/im", EXE], capture_output=True, creationflags=NO_WINDOW)


def folder_size_kb(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total // 1024


def write_uninstall_entry(target):
    import winreg as R
    with R.CreateKey(R.HKEY_CURRENT_USER, UNINST_KEY) as k:
        exe = os.path.join(target, EXE)
        R.SetValueEx(k, "DisplayName", 0, R.REG_SZ, APP_NAME)
        R.SetValueEx(k, "DisplayVersion", 0, R.REG_SZ, VERSION)
        R.SetValueEx(k, "Publisher", 0, R.REG_SZ, PUBLISHER)
        R.SetValueEx(k, "DisplayIcon", 0, R.REG_SZ, exe)
        R.SetValueEx(k, "InstallLocation", 0, R.REG_SZ, target)
        R.SetValueEx(k, "UninstallString", 0, R.REG_SZ,
                     f'"{os.path.join(target, "uninstall.exe")}" --uninstall')
        R.SetValueEx(k, "EstimatedSize", 0, R.REG_DWORD, folder_size_kb(target))
        R.SetValueEx(k, "NoModify", 0, R.REG_DWORD, 1)
        R.SetValueEx(k, "NoRepair", 0, R.REG_DWORD, 1)


def installed_dir():
    try:
        import winreg as R
        with R.OpenKey(R.HKEY_CURRENT_USER, UNINST_KEY) as k:
            return R.QueryValueEx(k, "InstallLocation")[0]
    except OSError:
        return None


# ------------------------------------------------------------------ 설치 화면
class Installer(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"{APP_NAME} 설치")
        self.resizable(False, False)
        try:
            self.iconbitmap(res("icon.ico"))
        except Exception:
            pass
        self.configure(bg="white", padx=24, pady=20)
        font = ("Malgun Gothic", 10)
        tk.Label(self, text=f"{APP_NAME} {VERSION}", font=("Malgun Gothic", 16, "bold"),
                 bg="white").grid(row=0, column=0, columnspan=2, sticky="w")
        tk.Label(self, text="빠르고 가벼운 사진·만화 뷰어를 설치합니다.", font=font, bg="white",
                 fg="#555").grid(row=1, column=0, columnspan=2, sticky="w", pady=(2, 14))

        tk.Label(self, text="설치 위치", font=font, bg="white").grid(row=2, column=0, columnspan=2, sticky="w")
        self.path = tk.StringVar(value=installed_dir() or default_dir())
        tk.Entry(self, textvariable=self.path, width=48, font=font).grid(row=3, column=0, sticky="we")
        tk.Button(self, text="찾아보기", font=font, command=self.browse).grid(row=3, column=1, padx=(6, 0))

        self.v_desk = tk.BooleanVar(value=True)
        self.v_assoc = tk.BooleanVar(value=True)
        self.v_run = tk.BooleanVar(value=True)
        opts = [(self.v_desk, "바탕화면에 바로가기 만들기"),
                (self.v_assoc, "사진 파일 '연결 프로그램'에 등록"),
                (self.v_run, "설치가 끝나면 바로 실행")]
        for i, (v, t) in enumerate(opts):
            tk.Checkbutton(self, text=t, variable=v, font=font, bg="white",
                           activebackground="white").grid(row=4 + i, column=0, columnspan=2, sticky="w",
                                                          pady=(10 if i == 0 else 0, 0))

        self.bar = ttk.Progressbar(self, length=420, mode="determinate")
        self.bar.grid(row=7, column=0, columnspan=2, sticky="we", pady=(16, 4))
        self.status = tk.Label(self, text="", font=font, bg="white", fg="#555")
        self.status.grid(row=8, column=0, columnspan=2, sticky="w")
        btns = tk.Frame(self, bg="white")
        btns.grid(row=9, column=0, columnspan=2, sticky="we", pady=(12, 0))
        tk.Label(btns, text="블루로켓(전종근) 개발", font=("Malgun Gothic", 10, "bold"), bg="white",
                 fg="#2f6fde").pack(side="left")
        self.btn = tk.Button(btns, text="설치", width=12, font=font, bg="#2f6fde", fg="white",
                             activebackground="#2559b5", activeforeground="white", command=self.start)
        tk.Button(btns, text="취소", width=10, font=font, command=self.destroy).pack(side="right", padx=(6, 0))
        self.btn.pack(side="right")

    def browse(self):
        d = filedialog.askdirectory(initialdir=os.path.dirname(self.path.get()))
        if d:
            self.path.set(os.path.join(os.path.normpath(d), "ImageViewer"))

    def start(self):
        self.btn.config(state="disabled")
        threading.Thread(target=self.install, daemon=True).start()

    def set_status(self, text, value=None):
        def f():
            self.status.config(text=text)
            if value is not None:
                self.bar["value"] = value
        self.after(0, f)

    def install(self):
        target = os.path.normpath(self.path.get().strip())
        try:
            self.set_status("실행 중인 뷰어를 닫는 중…", 0)
            kill_running()
            if os.path.isdir(target) and os.listdir(target) and \
                    not os.path.exists(os.path.join(target, EXE)):
                raise RuntimeError("이 폴더에는 다른 파일이 있습니다.\n빈 폴더나 기존 설치 폴더를 골라 주세요.")
            if os.path.isdir(target):
                # 예전 버전 파일 정리 (사용자 파일은 없는 폴더)
                for name in os.listdir(target):
                    p = os.path.join(target, name)
                    if name.lower() == "uninstall.exe":
                        continue
                    shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)
            os.makedirs(target, exist_ok=True)
            with zipfile.ZipFile(res("app.zip")) as z:
                items = z.infolist()
                for i, it in enumerate(items):
                    z.extract(it, target)
                    if i % 20 == 0:
                        self.set_status(f"파일 복사 중… {i}/{len(items)}", i * 85 / len(items))
            exe = os.path.join(target, EXE)
            if not os.path.exists(exe):
                raise RuntimeError("설치 파일이 손상되었습니다.")
            self.set_status("바로가기 만드는 중…", 88)
            shutil.copy2(sys.executable, os.path.join(target, "uninstall.exe"))
            make_shortcut(start_menu_lnk(), exe, target)
            if self.v_desk.get():
                make_shortcut(desktop_lnk(), exe, target)
            if self.v_assoc.get():
                self.set_status("연결 프로그램 등록 중…", 94)
                subprocess.run([exe, "--register"], timeout=60)
            write_uninstall_entry(target)
            self.set_status("설치 완료!", 100)
            self.after(0, lambda: self.done(exe))
        except Exception as e:
            msg = str(e)
            self.after(0, lambda: (messagebox.showerror("설치 실패", msg), self.btn.config(state="normal")))

    def done(self, exe):
        if self.v_run.get():
            subprocess.Popen([exe], cwd=os.path.dirname(exe))
        msg = f"{APP_NAME} 설치가 끝났습니다."
        if self.v_assoc.get():
            msg += ("\n\n사진을 더블클릭할 때 바로 열리게 하려면\n"
                    "사진 우클릭 → 연결 프로그램 → 다른 앱 선택 → '이미지 뷰어' → '항상' 을 누르세요.")
        messagebox.showinfo("설치 완료", msg)
        self.destroy()


# ------------------------------------------------------------------ 제거
def uninstall():
    root = tk.Tk()
    root.withdraw()
    target = os.path.dirname(os.path.abspath(sys.executable))
    if not messagebox.askyesno(f"{APP_NAME} 제거", f"{APP_NAME}을(를) 컴퓨터에서 제거할까요?"):
        return
    exe = os.path.join(target, EXE)
    if not os.path.exists(exe):
        messagebox.showerror(f"{APP_NAME} 제거", "설치 폴더를 찾지 못했습니다.")
        return
    kill_running()
    if os.path.exists(exe):
        subprocess.run([exe, "--unregister"], timeout=60)
    for lnk in (start_menu_lnk(), desktop_lnk()):
        try:
            os.remove(lnk)
        except OSError:
            pass
    try:
        import winreg as R
        R.DeleteKey(R.HKEY_CURRENT_USER, UNINST_KEY)
    except OSError:
        pass
    for name in os.listdir(target):
        if name.lower() == "uninstall.exe":
            continue
        p = os.path.join(target, name)
        shutil.rmtree(p, ignore_errors=True) if os.path.isdir(p) else os.remove(p)
    messagebox.showinfo(f"{APP_NAME} 제거", "제거가 끝났습니다.")
    # 자기 자신(uninstall.exe)과 폴더는 프로그램이 끝난 뒤 지움
    subprocess.Popen(f'cmd /c ping 127.0.0.1 -n 4 >nul & rmdir /s /q "{target}"',
                     creationflags=NO_WINDOW, cwd=os.environ.get("TEMP", "C:\\"))


if __name__ == "__main__":
    if "--uninstall" in sys.argv:
        uninstall()
    else:
        Installer().mainloop()
