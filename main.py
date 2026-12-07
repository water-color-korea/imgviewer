"""이미지 뷰어 — 실행 파일
사용법: python main.py [이미지/폴더/압축파일 경로]
"""
import os
import sys
import traceback

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox

from iv import winutil
from iv.mainwindow import MainWindow

LOG = os.path.join(winutil.app_dir(), "error.log")


def excepthook(et, ev, tb):
    text = "".join(traceback.format_exception(et, ev, tb))
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(text + "\n")
    except OSError:
        pass
    try:
        QMessageBox.critical(None, "오류", f"문제가 생겼습니다. (error.log 에 기록됨)\n\n{ev}")
    except Exception:
        pass


def main():
    sys.excepthook = excepthook
    if sys.platform.startswith("win"):
        try:  # 작업 표시줄에 파이썬 아이콘 대신 이 프로그램 아이콘이 보이게
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(winutil.APP_ID)
        except Exception:
            pass
    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setApplicationName(winutil.APP_NAME)
    f = app.font()
    if sys.platform.startswith("win"):
        f.setFamily("Malgun Gothic")
    f.setPointSize(10)
    app.setFont(f)

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--register" in sys.argv:
        winutil.register_associations()
        return
    if "--unregister" in sys.argv:
        winutil.unregister_associations()
        return

    w = MainWindow()
    w.show()
    if args:
        QTimer.singleShot(0, lambda: w.open_path(args[0]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
