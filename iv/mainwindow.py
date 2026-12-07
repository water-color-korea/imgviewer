"""메인 창"""
import os

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QMimeData, QSettings, Qt, QTimer, QUrl
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QImage, QKeySequence, QMovie, QPainter
from PySide6.QtWidgets import (QApplication, QFileDialog, QInputDialog, QLabel, QMainWindow,
                               QMenu, QMessageBox, QStackedWidget, QVBoxLayout, QWidget)

from . import loader, winutil
from .canvas import Canvas
from .dialogs import ConvertDialog, InfoDialog, human_size, image_info_text
from .thumbs import ThumbBar
from .webtoon import WebtoonView

OPEN_FILTER = ("이미지·압축 (" + " ".join("*" + e for e in sorted(loader.IMAGE_EXTS | loader.ARCHIVE_EXTS))
               + ");;모든 파일 (*.*)")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.settings = QSettings("WaterColorKorea", "ImageViewer")
        self.setWindowTitle(winutil.APP_NAME)
        ic = winutil.icon_path()
        if ic:
            self.setWindowIcon(QIcon(ic))
        self.setAcceptDrops(True)
        self.resize(1200, 820)

        self.source = None
        self.index = 0
        self.shown = 1            # 지금 화면에 보이는 장 수 (두 쪽 보기면 2)
        self.cache = loader.ImageCache()
        self.cur_img = QImage()
        self.cur_data = b""
        self.movie = None
        self._movie_buf = None
        self.direction = 1

        s = self.settings
        self.two_page = s.value("two_page", False, bool)
        self.rtl = s.value("rtl", False, bool)
        self.cover_single = s.value("cover_single", True, bool)
        self.webtoon = False
        self.sort_by = s.value("sort_by", "name")
        self.slide_ms = int(s.value("slide_ms", 3000))

        # 화면 구성
        self.canvas = Canvas()
        self.canvas.upscale_small = s.value("upscale_small", False, bool)
        self.canvas.mode = s.value("fit_mode", "fit")
        if ic:
            self.canvas.logo = QIcon(ic).pixmap(256, 256)
        self.web = WebtoonView()
        self.stack = QStackedWidget()
        self.stack.addWidget(self.canvas)
        self.stack.addWidget(self.web)
        self.thumbs = ThumbBar()
        central = QWidget()
        lay = QVBoxLayout(central)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.stack, 1)
        lay.addWidget(self.thumbs)
        self.setCentralWidget(central)
        self.thumbs.setVisible(False)  # 이미지를 열면 보임

        self.lbl_pos = QLabel()
        self.lbl_info = QLabel()
        self.lbl_zoom = QLabel()
        self.lbl_mode = QLabel()
        for w in (self.lbl_pos, self.lbl_info):
            self.statusBar().addWidget(w)
        self.statusBar().addPermanentWidget(self.lbl_mode)
        self.statusBar().addPermanentWidget(self.lbl_zoom)
        from . import CREDIT
        self.lbl_credit = QLabel(CREDIT)
        self.lbl_credit.setStyleSheet("color:#5b8ff0;font-weight:bold")
        self.statusBar().addPermanentWidget(self.lbl_credit)
        self.statusBar().setSizeGripEnabled(False)

        self.slide_timer = QTimer(self, timeout=self._slide_next)
        self._cursor_timer = QTimer(self, singleShot=True, interval=2000, timeout=self._hide_cursor)

        self.canvas.navigate.connect(self.go)
        self.canvas.zoomChanged.connect(self._update_status)
        self.canvas.toggleFullscreen.connect(self.toggle_fullscreen)
        self.web.toggleFullscreen.connect(self.toggle_fullscreen)
        self.web.currentChanged.connect(self._on_webtoon_index)
        self.thumbs.picked.connect(self._on_thumb)
        self.canvas.setContextMenuPolicy(Qt.CustomContextMenu)
        self.canvas.customContextMenuRequested.connect(self._context_menu)
        self.web.setContextMenuPolicy(Qt.CustomContextMenu)
        self.web.customContextMenuRequested.connect(self._context_menu)

        self._build_actions()
        self._build_menus()
        self._apply_style()
        geo = s.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        self._update_status()
        QApplication.instance().installEventFilter(self)

    # ================================================================ 메뉴/단축키
    def _act(self, text, slot, keys=(), checkable=False, checked=False):
        a = QAction(text, self)
        if keys:
            a.setShortcuts([QKeySequence(k) for k in keys])
        a.setShortcutContext(Qt.WindowShortcut)
        if checkable:
            a.setCheckable(True)
            a.setChecked(checked)
            a.toggled.connect(slot)
        else:
            a.triggered.connect(slot)
        self.addAction(a)
        return a

    def _build_actions(self):
        A = self._act
        self.a_open = A("열기…", self.open_dialog, ["Ctrl+O"])
        self.a_open_folder = A("폴더 열기…", self.open_folder_dialog, ["Ctrl+Shift+O"])
        self.a_explorer = A("탐색기에서 보기", self.show_in_explorer, ["Ctrl+E"])
        self.a_convert = A("변환 / 크기 줄이기…", self.convert, ["Ctrl+S"])
        self.a_rename = A("이름 바꾸기…", self.rename, ["F2"])
        self.a_delete = A("휴지통으로 삭제", self.delete, ["Del"])
        self.a_copy = A("이미지 복사", self.copy_image, ["Ctrl+C"])
        self.a_copy_path = A("파일 경로 복사", self.copy_path, ["Ctrl+Shift+C"])
        self.a_wall = A("바탕화면 배경으로 설정", self.set_wallpaper)
        self.a_info = A("이미지 정보", self.show_info, ["I", "Ctrl+I"])
        self.a_quit = A("끝내기", self.close, ["Alt+F4"])

        self.a_next = A("다음 이미지", lambda: self.key_nav(1), ["Right", "PgDown"])
        self.a_prev = A("이전 이미지", lambda: self.key_nav(-1), ["Left", "PgUp", "Backspace"])
        self.a_space = A("다음 (스페이스)", self.space, ["Space"])
        self.a_space_b = A("이전 (Shift+스페이스)", self.space_back, ["Shift+Space"])
        self.a_up = A("위로", lambda: self.arrow_v(-1), ["Up"])
        self.a_down = A("아래로", lambda: self.arrow_v(1), ["Down"])
        self.a_first = A("처음 이미지", self.go_first, ["Home"])
        self.a_last = A("마지막 이미지", self.go_last, ["End"])
        self.a_next_dir = A("다음 폴더/압축파일", lambda: self.sibling(1), ["Ctrl+Right", "]"])
        self.a_prev_dir = A("이전 폴더/압축파일", lambda: self.sibling(-1), ["Ctrl+Left", "["])
        self.a_goto = A("이동할 번호…", self.goto_dialog, ["Ctrl+G"])

        self.a_fit = A("창에 맞추기", lambda: self.set_fit("fit"), ["0", "/"])
        self.a_width = A("가로 폭에 맞추기", lambda: self.set_fit("width"), ["F"])
        self.a_orig = A("원본 크기 (100%)", lambda: self.set_fit("original"), ["1", "*"])
        self.a_zin = A("확대", lambda: self.zoom(1), ["+", "=", "Ctrl+="])
        self.a_zout = A("축소", lambda: self.zoom(-1), ["-", "Ctrl+-"])
        self.a_upscale = A("작은 이미지도 창에 맞게 키우기", self._set_upscale, checkable=True,
                           checked=self.canvas.upscale_small)
        self.a_rot_r = A("오른쪽으로 회전", lambda: self.rotate(90), ["R", "Ctrl+R"])
        self.a_rot_l = A("왼쪽으로 회전", lambda: self.rotate(-90), ["L", "Shift+R", "Ctrl+L"])
        self.a_flip = A("좌우 뒤집기", self.flip, ["H"])

        self.a_full = A("전체 화면", self.toggle_fullscreen, ["Return", "F11"])
        self.a_esc = A("전체 화면 해제 / 닫기", self.escape, ["Esc"])
        self.a_thumbs = A("썸네일 줄 보이기", self._set_thumbs, ["T"], checkable=True,
                          checked=self.settings.value("thumbs", True, bool))
        self.a_two = A("두 쪽 보기 (만화책)", self._set_two_page, ["D"], checkable=True,
                       checked=self.two_page)
        self.a_rtl = A("오른쪽부터 읽기 (일본 만화)", self._set_rtl, ["Ctrl+D"], checkable=True,
                       checked=self.rtl)
        self.a_cover = A("첫 장(표지)은 한 쪽만", self._set_cover, checkable=True,
                         checked=self.cover_single)
        self.a_web = A("웹툰 보기 (세로로 이어 보기)", self._set_webtoon, ["W"], checkable=True)
        self.a_slide = A("슬라이드쇼", self._set_slideshow, ["F5", "S"], checkable=True)

        self.a_register = A("윈도우 연결 프로그램으로 등록…", self.register_assoc)
        self.a_unregister = A("연결 프로그램 등록 해제", self.unregister_assoc)
        self.a_keys = A("단축키 보기", self.show_keys, ["F1"])
        self.a_about = A("프로그램 정보", self.show_about)

    def _build_menus(self):
        mb = self.menuBar()
        m = mb.addMenu("파일(&F)")
        m.addActions([self.a_open, self.a_open_folder])
        self.recent_menu = m.addMenu("최근 연 파일")
        self.recent_menu.aboutToShow.connect(self._fill_recent)
        m.addSeparator()
        m.addActions([self.a_explorer, self.a_convert, self.a_rename, self.a_delete])
        m.addSeparator()
        m.addActions([self.a_copy, self.a_copy_path, self.a_wall, self.a_info])
        m.addSeparator()
        m.addAction(self.a_quit)

        m = mb.addMenu("이동(&G)")
        m.addActions([self.a_next, self.a_prev, self.a_first, self.a_last])
        m.addSeparator()
        m.addActions([self.a_next_dir, self.a_prev_dir, self.a_goto])
        m.addSeparator()
        sm = m.addMenu("정렬")
        g = QActionGroup(self)
        for key, label in (("name", "이름순"), ("date", "수정 날짜순 (오래된 것부터)"),
                           ("date_desc", "수정 날짜순 (최근 것부터)"), ("size", "파일 크기순")):
            a = QAction(label, self, checkable=True, checked=(self.sort_by == key))
            a.triggered.connect(lambda _=False, k=key: self._set_sort(k))
            g.addAction(a)
            sm.addAction(a)

        m = mb.addMenu("보기(&V)")
        m.addActions([self.a_fit, self.a_width, self.a_orig, self.a_zin, self.a_zout, self.a_upscale])
        m.addSeparator()
        m.addActions([self.a_two, self.a_rtl, self.a_cover, self.a_web])
        m.addSeparator()
        m.addActions([self.a_full, self.a_thumbs, self.a_slide])
        im = m.addMenu("슬라이드쇼 간격")
        g = QActionGroup(self)
        for sec in (1, 2, 3, 5, 10, 20):
            a = QAction(f"{sec}초", self, checkable=True, checked=(self.slide_ms == sec * 1000))
            a.triggered.connect(lambda _=False, v=sec: self._set_slide_ms(v * 1000))
            g.addAction(a)
            im.addAction(a)

        m = mb.addMenu("이미지(&I)")
        m.addActions([self.a_rot_r, self.a_rot_l, self.a_flip])

        m = mb.addMenu("도움말(&H)")
        m.addActions([self.a_keys, self.a_about])
        m.addSeparator()
        m.addActions([self.a_register, self.a_unregister])

    def _context_menu(self, pos):
        m = QMenu(self)
        m.addActions([self.a_open, self.a_explorer])
        m.addSeparator()
        m.addActions([self.a_fit, self.a_width, self.a_orig])
        m.addActions([self.a_rot_r, self.a_rot_l])
        m.addSeparator()
        m.addActions([self.a_two, self.a_rtl, self.a_web, self.a_slide, self.a_full, self.a_thumbs])
        m.addSeparator()
        m.addActions([self.a_copy, self.a_copy_path, self.a_wall, self.a_convert])
        m.addActions([self.a_rename, self.a_delete, self.a_info])
        m.exec(self.sender().mapToGlobal(pos))

    def _apply_style(self):
        self.setStyleSheet("""
            QMainWindow{background:#1b1b1d}
            QMenuBar{background:#232327;color:#e6e6ea;border-bottom:1px solid #2e2e33}
            QMenuBar::item{padding:4px 10px;background:transparent}
            QMenuBar::item:selected{background:#34343a;border-radius:4px}
            QMenu{background:#26262b;color:#e6e6ea;border:1px solid #3a3a40;padding:4px}
            QMenu::item{padding:5px 26px 5px 22px;border-radius:4px}
            QMenu::item:selected{background:#2f6fde}
            QMenu::item:disabled{color:#6a6a70}
            QMenu::separator{height:1px;background:#3a3a40;margin:4px 8px}
            QStatusBar{background:#232327;color:#b8b8be;border-top:1px solid #2e2e33}
            QStatusBar QLabel{padding:0 8px}
            QScrollBar:vertical{background:#1b1b1d;width:12px}
            QScrollBar::handle:vertical{background:#45454c;border-radius:5px;min-height:30px;margin:2px}
            QScrollBar:horizontal{background:#141416;height:10px}
            QScrollBar::handle:horizontal{background:#45454c;border-radius:4px;min-width:30px;margin:2px}
            QScrollBar::add-line,QScrollBar::sub-line{width:0;height:0}
        """)

    # ================================================================ 열기
    def open_path(self, path):
        path = os.path.abspath(path)
        if not os.path.exists(path):
            QMessageBox.warning(self, "열기", f"파일을 찾을 수 없습니다.\n{path}")
            return
        try:
            src, idx = loader.open_any(path)
        except Exception as e:
            QMessageBox.warning(self, "열기", f"열 수 없습니다.\n{e}")
            return
        self._add_recent(path)
        self._set_source(src, idx)

    def _set_source(self, src, idx=0, from_end=False):
        if self.source is not None:
            self.source.close()
        self.cache.clear()
        self.source = src
        self._sort_entries(keep=src.entries[idx] if src.entries and 0 <= idx < len(src.entries) else None)
        if src.entries and from_end:
            self.index = len(src.entries) - 1
        self.thumbs.set_source(src)
        if not self.isFullScreen():
            self.thumbs.setVisible(self.a_thumbs.isChecked())
        if not src.entries:
            self._stop_movie()
            self.canvas.set_error(f"'{src.title}' 에 볼 수 있는 이미지가 없습니다")
            self.web.clear()
            self._update_status()
            return
        if self.webtoon:
            self.web.set_source(src, self.index)
        self.show_index(self.index)

    def _sort_entries(self, keep=None):
        if self.source is None:
            return
        es = self.source.entries
        if self.sort_by == "date":
            es.sort(key=lambda e: (e.mtime, loader.natural_key(e.name)))
        elif self.sort_by == "date_desc":
            es.sort(key=lambda e: (-e.mtime, loader.natural_key(e.name)))
        elif self.sort_by == "size":
            es.sort(key=lambda e: (e.size, loader.natural_key(e.name)))
        else:
            es.sort(key=lambda e: loader.natural_key(e.name))
        self.index = es.index(keep) if keep in es else 0

    def _set_sort(self, key):
        self.sort_by = key
        self.settings.setValue("sort_by", key)
        if self.source and self.source.entries:
            keep = self.source.entries[self.index]
            self._sort_entries(keep)
            self.thumbs.set_source(self.source)
            if self.webtoon:
                self.web.set_source(self.source, self.index)
            self.show_index(self.index)

    def open_dialog(self):
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        path, _ = QFileDialog.getOpenFileName(self, "이미지 열기", start, OPEN_FILTER)
        if path:
            self.settings.setValue("last_dir", os.path.dirname(path))
            self.open_path(path)

    def open_folder_dialog(self):
        start = self.settings.value("last_dir", os.path.expanduser("~"))
        d = QFileDialog.getExistingDirectory(self, "폴더 열기", start)
        if d:
            self.settings.setValue("last_dir", d)
            self.open_path(d)

    def _add_recent(self, path):
        rec = self.settings.value("recent", [], list) or []
        rec = [p for p in rec if os.path.normcase(p) != os.path.normcase(path)]
        rec.insert(0, path)
        self.settings.setValue("recent", rec[:15])

    def _fill_recent(self):
        self.recent_menu.clear()
        rec = self.settings.value("recent", [], list) or []
        if not rec:
            a = self.recent_menu.addAction("(없음)")
            a.setEnabled(False)
            return
        for p in rec:
            a = self.recent_menu.addAction(p)
            a.triggered.connect(lambda _=False, x=p: self.open_path(x))
        self.recent_menu.addSeparator()
        self.recent_menu.addAction("목록 지우기", lambda: self.settings.setValue("recent", []))

    # ================================================================ 보여주기
    def _entries(self):
        return self.source.entries if self.source else []

    def _get(self, i):
        e = self._entries()[i]
        return self.cache.get(self.source, e)

    def _is_portrait(self, img):
        return not img.isNull() and img.height() >= img.width()

    def _pair_ok(self, i):
        """i 번째와 i+1 번째를 나란히 보여줄 수 있는지"""
        es = self._entries()
        if not self.two_page or i + 1 >= len(es):
            return False
        if self.cover_single and i == 0:
            return False
        a, _ = self._get(i)
        b, _ = self._get(i + 1)
        return self._is_portrait(a) and self._is_portrait(b)

    def show_index(self, i, keep_view=False):
        es = self._entries()
        if not es:
            return
        i = max(0, min(i, len(es) - 1))
        self.index = i
        if self.webtoon:
            self._update_status()
            return
        self._stop_movie()
        img, data = self._get(i)
        self.cur_img, self.cur_data = img, data
        self.shown = 1
        if self._pair_ok(i):
            img2, _ = self._get(i + 1)
            img = self._compose(img2, img) if self.rtl else self._compose(img, img2)
            self.shown = 2
        if img.isNull():
            self.canvas.set_error(f"열 수 없는 이미지입니다\n{es[i].name}")
        else:
            self.canvas.set_image(img, keep_view)
            if self.shown == 1 and es[i].ext in loader.ANIM_EXTS and data:
                self._try_movie(data)
        self.thumbs.set_current(i, self.shown)
        self._update_status()
        self._prefetch()

    def _compose(self, left, right):
        h = max(left.height(), right.height())
        lw = round(left.width() * h / left.height())
        rw = round(right.width() * h / right.height())
        out = QImage(lw + rw, h, QImage.Format_ARGB32_Premultiplied)
        out.fill(QColor("#1b1b1d"))
        p = QPainter(out)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawImage(0, 0, left.scaled(lw, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        p.drawImage(lw, 0, right.scaled(rw, h, Qt.IgnoreAspectRatio, Qt.SmoothTransformation))
        p.end()
        return out

    def _try_movie(self, data):
        ba = QByteArray(data)
        buf = QBuffer()
        buf.setData(ba)
        buf.open(QIODevice.ReadOnly)
        mv = QMovie(buf)
        mv.setCacheMode(QMovie.CacheAll)
        if not mv.isValid() or mv.frameCount() == 1:
            return
        mv.jumpToFrame(0)
        if mv.frameCount() == 0 and not mv.jumpToNextFrame():
            return
        mv.jumpToFrame(0)
        self.movie, self._movie_buf = mv, buf
        mv.frameChanged.connect(lambda _: self.canvas.set_frame(mv.currentImage()))
        mv.start()

    def _stop_movie(self):
        if self.movie is not None:
            self.movie.stop()
            self.movie.deleteLater()
            self.movie = None
            self._movie_buf = None

    def _prefetch(self):
        es = self._entries()
        n = len(es)
        order = [self.index + self.shown, self.index + self.shown + 1, self.index - 1, self.index - 2] \
            if self.direction >= 0 else [self.index - 1, self.index - 2, self.index + self.shown]
        for k in order:
            if 0 <= k < n:
                self.cache.prefetch(self.source, es[k])

    # ================================================================ 이동
    def go(self, step):
        """step=+1 다음, -1 이전 (두 쪽 보기면 두 장씩)"""
        es = self._entries()
        if not es:
            return
        self.direction = step
        if self.webtoon:
            self.web.page(step)
            return
        if step > 0:
            nxt = self.index + self.shown
            if nxt >= len(es):
                self._at_end(1)
                return
            self.show_index(nxt)
        else:
            if self.index <= 0:
                self._at_end(-1)
                return
            j = self.index - 2
            self.show_index(j if j >= 0 and self._pair_ok(j) else self.index - 1)

    def _at_end(self, d):
        """끝에서 한 번 더 넘기면 다음 폴더/압축파일로"""
        key = "end" if d > 0 else "start"
        if getattr(self, "_end_warned", None) == (key, self.index, self.source.location):
            self._end_warned = None
            self.sibling(d)
            return
        self._end_warned = (key, self.index, self.source.location)
        if self.slide_timer.isActive():
            self.show_index(0)
            return
        self.canvas.osd("마지막 이미지입니다 · 한 번 더 넘기면 다음 폴더로" if d > 0
                        else "첫 이미지입니다 · 한 번 더 넘기면 이전 폴더로")

    def key_nav(self, d):
        if self.rtl and self.two_page and not self.webtoon:
            d = -d
        self.go(d)

    def space(self):
        if self.webtoon:
            self.web.page(1)
            return
        ox, oy = self.canvas.overflow()
        if oy and self.canvas.pan_by(0, self.canvas.height() * 0.85):
            return
        self.go(1)

    def space_back(self):
        if self.webtoon:
            self.web.page(-1)
            return
        ox, oy = self.canvas.overflow()
        if oy and self.canvas.pan_by(0, -self.canvas.height() * 0.85):
            return
        self.go(-1)

    def arrow_v(self, d):
        if self.webtoon:
            self.web.scroll_by(d * 120)
            return
        ox, oy = self.canvas.overflow()
        if oy:
            self.canvas.pan_by(0, d * 120)
        else:
            self.go(d)

    def go_first(self):
        if self.webtoon:
            self.web.scroll_to_index(0)
        else:
            self.show_index(0)

    def go_last(self):
        es = self._entries()
        if not es:
            return
        if self.webtoon:
            self.web.scroll_to_index(len(es) - 1)
            return
        last = len(es) - 1
        self.show_index(last - 1 if last > 0 and self._pair_ok(last - 1) else last)

    def goto_dialog(self):
        es = self._entries()
        if not es:
            return
        n, ok = QInputDialog.getInt(self, "이동", f"몇 번째 이미지로 갈까요? (1 ~ {len(es)})",
                                    self.index + 1, 1, len(es))
        if ok:
            if self.webtoon:
                self.web.scroll_to_index(n - 1)
            else:
                self.show_index(n - 1)

    def sibling(self, d):
        if self.source is None:
            return
        items = loader.sibling_containers(self.source.location)
        norm = os.path.normcase(self.source.location)
        pos = next((k for k, p in enumerate(items) if os.path.normcase(p) == norm), None)
        if pos is None:
            return
        k = pos + d
        while 0 <= k < len(items):
            try:
                src, _ = loader.open_any(items[k])
            except Exception:
                src = None
            if src and src.entries:
                self._set_source(src, 0, from_end=(d < 0))
                self.canvas.osd(f"📁 {src.title}")
                return
            k += d
        self.canvas.osd("더 이상 폴더가 없습니다")

    def _on_thumb(self, i):
        if self.webtoon:
            self.web.scroll_to_index(i)
        else:
            self.show_index(i)

    def _on_webtoon_index(self, i):
        self.index = i
        self.thumbs.set_current(i)
        self._update_status()

    # ================================================================ 보기 설정
    def set_fit(self, mode):
        if self.webtoon:
            self.web.set_zoom(1.0)
            return
        self.canvas.set_mode(mode)
        self.settings.setValue("fit_mode", mode)
        names = {"fit": "창에 맞추기", "width": "가로 폭에 맞추기", "original": "원본 크기"}
        self.canvas.osd(names.get(mode, ""), 900)

    def zoom(self, d):
        if self.webtoon:
            self.web.set_zoom(self.web.zoom * (1.15 if d > 0 else 1 / 1.15))
            return
        self.canvas.zoom_step(d)
        self.canvas.osd(f"{self.canvas.scale() * 100:.0f}%", 700)

    def rotate(self, deg):
        self.canvas.rotate(deg)

    def flip(self):
        self.canvas.flip()

    def _set_upscale(self, on):
        self.canvas.upscale_small = on
        self.settings.setValue("upscale_small", on)
        self.canvas.set_mode(self.canvas.mode)

    def _set_thumbs(self, on):
        self.settings.setValue("thumbs", on)
        if not self.isFullScreen() and self.source is not None:
            self.thumbs.setVisible(on)

    def _set_two_page(self, on):
        self.two_page = on
        self.settings.setValue("two_page", on)
        if on and self.webtoon:
            self.a_web.setChecked(False)
        self.show_index(self.index)
        self.canvas.osd("두 쪽 보기 켬" if on else "두 쪽 보기 끔", 900)

    def _set_rtl(self, on):
        self.rtl = on
        self.settings.setValue("rtl", on)
        self.show_index(self.index)
        self.canvas.osd("오른쪽부터 읽기" if on else "왼쪽부터 읽기", 900)

    def _set_cover(self, on):
        self.cover_single = on
        self.settings.setValue("cover_single", on)
        self.show_index(self.index)

    def _set_webtoon(self, on):
        self.webtoon = on
        if on:
            if self.a_two.isChecked():
                self.a_two.setChecked(False)
            self._stop_movie()
            self.stack.setCurrentWidget(self.web)
            if self.source:
                self.web.set_source(self.source, self.index)
        else:
            self.stack.setCurrentWidget(self.canvas)
            idx = self.web.current_index()
            self.web.clear()
            self.show_index(idx)
        self._update_status()

    def _set_slideshow(self, on):
        if on:
            self.slide_timer.start(self.slide_ms)
            self.canvas.osd(f"슬라이드쇼 시작 ({self.slide_ms // 1000}초)", 1000)
        else:
            self.slide_timer.stop()
            self.canvas.osd("슬라이드쇼 멈춤", 900)
        self._update_status()

    def _set_slide_ms(self, ms):
        self.slide_ms = ms
        self.settings.setValue("slide_ms", ms)
        if self.slide_timer.isActive():
            self.slide_timer.start(ms)

    def _slide_next(self):
        es = self._entries()
        if not es:
            return
        if self.webtoon:
            self.web.page(1)
            return
        nxt = self.index + self.shown
        self.show_index(nxt if nxt < len(es) else 0)

    # ================================================================ 전체 화면
    def toggle_fullscreen(self):
        if self.isFullScreen():
            self._leave_fullscreen()
        else:
            self._was_max = self.isMaximized()
            self.menuBar().hide()
            self.statusBar().hide()
            self.thumbs.hide()
            self.canvas.bg = QColor("#000000")
            self.showFullScreen()
            self._cursor_timer.start()

    def _leave_fullscreen(self):
        self.menuBar().show()
        self.statusBar().show()
        self.thumbs.setVisible(self.a_thumbs.isChecked() and self.source is not None)
        self.canvas.bg = QColor("#1b1b1d")
        if getattr(self, "_was_max", False):
            self.showMaximized()
        else:
            self.showNormal()
        self._show_cursor()

    def escape(self):
        if self.isFullScreen():
            self._leave_fullscreen()
        elif self.slide_timer.isActive():
            self.a_slide.setChecked(False)
        else:
            self.close()

    def _hide_cursor(self):
        if self.isFullScreen():
            QApplication.setOverrideCursor(Qt.BlankCursor)

    def _show_cursor(self):
        while QApplication.overrideCursor() is not None:
            QApplication.restoreOverrideCursor()

    def eventFilter(self, obj, ev):
        if ev.type() == ev.Type.MouseMove and self.isFullScreen():
            self._show_cursor()
            self._cursor_timer.start()
        return False

    # ================================================================ 파일 작업
    def _cur_entry(self):
        es = self._entries()
        return es[self.index] if es else None

    def show_in_explorer(self):
        e = self._cur_entry()
        if e:
            winutil.show_in_explorer(e.path or e.archive)
        elif self.source:
            winutil.open_folder(self.source.location)

    def copy_image(self):
        e = self._cur_entry()
        if e is None:
            return
        img, _ = self._get(self.index)
        md = QMimeData()
        md.setImageData(img)
        if e.path:
            md.setUrls([QUrl.fromLocalFile(e.path)])
        QApplication.clipboard().setMimeData(md)
        self.canvas.osd("이미지를 복사했습니다", 900)

    def copy_path(self):
        e = self._cur_entry()
        if e:
            QApplication.clipboard().setText(e.path or f"{e.archive}\\{e.name}")
            self.canvas.osd("경로를 복사했습니다", 900)

    def show_info(self):
        e = self._cur_entry()
        if e is None:
            return
        img, data = self._get(self.index)
        InfoDialog(image_info_text(e, data, img), self).exec()

    def convert(self):
        if not self._entries():
            return
        ConvertDialog(self.source, self.index, parent=self).exec()

    def set_wallpaper(self):
        e = self._cur_entry()
        if e is None:
            return
        if not e.path:
            QMessageBox.information(self, "배경화면", "압축파일 안의 이미지는 배경화면으로 지정할 수 없습니다.")
            return
        try:
            winutil.set_wallpaper(e.path)
            self.canvas.osd("배경화면으로 설정했습니다")
        except Exception as ex:
            QMessageBox.warning(self, "배경화면", str(ex))

    def rename(self):
        e = self._cur_entry()
        if e is None or not e.path:
            return
        old = os.path.basename(e.path)
        stem, ext = os.path.splitext(old)
        dlg = QInputDialog(self)
        dlg.setWindowTitle("이름 바꾸기")
        dlg.setLabelText("새 이름:")
        dlg.setTextValue(old)
        dlg.resize(420, dlg.sizeHint().height())
        if not dlg.exec():
            return
        new = dlg.textValue().strip()
        if not new or new == old:
            return
        if not os.path.splitext(new)[1]:
            new += ext
        target = os.path.join(os.path.dirname(e.path), new)
        if os.path.exists(target):
            QMessageBox.warning(self, "이름 바꾸기", "같은 이름의 파일이 이미 있습니다.")
            return
        try:
            self._stop_movie()
            os.rename(e.path, target)
        except OSError as ex:
            QMessageBox.warning(self, "이름 바꾸기", f"바꿀 수 없습니다.\n{ex}")
            return
        self.cache.forget(e)
        e.path = target
        e.name = new
        it = self.thumbs.item(self.index)
        if it:
            it.setText(new)
        self.show_index(self.index, keep_view=True)

    def delete(self):
        e = self._cur_entry()
        if e is None:
            return
        if not e.path:
            QMessageBox.information(self, "삭제", "압축파일 안의 이미지는 지울 수 없습니다.")
            return
        r = QMessageBox.question(self, "휴지통으로 삭제",
                                 f"'{os.path.basename(e.path)}' 을(를) 휴지통으로 보낼까요?",
                                 QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r != QMessageBox.Yes:
            return
        try:
            self._stop_movie()
            winutil.move_to_trash(e.path)
        except Exception as ex:
            QMessageBox.warning(self, "삭제", f"삭제하지 못했습니다.\n{ex}")
            return
        self.cache.forget(e)
        i = self.index
        del self.source.entries[i]
        self.thumbs.remove_row(i)
        if not self.source.entries:
            self.canvas.set_error("폴더에 이미지가 더 없습니다")
            self._update_status()
            return
        if self.webtoon:
            self.web.set_source(self.source, min(i, len(self.source.entries) - 1))
        self.show_index(min(i, len(self.source.entries) - 1))
        self.canvas.osd("휴지통으로 보냈습니다", 900)

    # ================================================================ 등록/도움말
    def register_assoc(self):
        try:
            winutil.register_associations()
        except Exception as e:
            QMessageBox.warning(self, "등록", f"등록하지 못했습니다.\n{e}")
            return
        r = QMessageBox.question(
            self, "등록 완료",
            "이제 사진 파일을 마우스 오른쪽 버튼 → '연결 프로그램'에서\n"
            f"'{winutil.APP_NAME}'을(를) 고를 수 있습니다.\n\n"
            "윈도우 '기본 앱' 설정을 열어서 기본 뷰어로 지정할까요?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes)
        if r == QMessageBox.Yes:
            winutil.open_default_apps_settings()

    def unregister_assoc(self):
        winutil.unregister_associations()
        QMessageBox.information(self, "등록 해제", "연결 프로그램 등록을 해제했습니다.")

    def show_about(self):
        from . import CREDIT, HOMEPAGE, __version__
        box = QMessageBox(self)
        box.setWindowTitle("프로그램 정보")
        ic = winutil.icon_path()
        if ic:
            box.setIconPixmap(QIcon(ic).pixmap(72, 72))
        box.setTextFormat(Qt.RichText)
        box.setText(f"<h2 style='margin:0'>이미지 뷰어</h2>"
                    f"<p>버전 {__version__}</p>"
                    f"<p style='font-size:13pt;color:#2f6fde'><b>{CREDIT}</b></p>"
                    f"<p>빠르고 가벼운 사진·만화 뷰어</p>"
                    f"<p><a href='{HOMEPAGE}'>{HOMEPAGE}</a></p>")
        box.setStyleSheet("QLabel{color:#e6e6ea} QMessageBox{background:#26262b}")
        box.exec()

    def show_keys(self):
        QMessageBox.information(self, "단축키", KEY_HELP)

    # ================================================================ 상태 표시
    def _update_status(self):
        es = self._entries()
        if not es:
            self.lbl_pos.setText("")
            self.lbl_info.setText("")
            self.lbl_zoom.setText("")
            self.setWindowTitle(winutil.APP_NAME)
            self._update_mode_label()
            return
        e = es[self.index]
        n = len(es)
        if self.shown == 2 and not self.webtoon:
            self.lbl_pos.setText(f"{self.index + 1}-{self.index + 2} / {n}")
        else:
            self.lbl_pos.setText(f"{self.index + 1} / {n}")
        img = self.cur_img
        parts = [os.path.basename(e.name)]
        if not img.isNull() and not self.webtoon:
            parts.append(f"{img.width()}×{img.height()}")
        parts.append(human_size(e.size))
        self.lbl_info.setText("   ·   ".join(parts))
        if self.webtoon:
            self.lbl_zoom.setText(f"웹툰 {self.web.zoom * 100:.0f}%")
        else:
            self.lbl_zoom.setText(f"{self.canvas.scale() * 100:.0f}%")
        where = self.source.title
        self.setWindowTitle(f"{os.path.basename(e.name)}  [{where}]  - {winutil.APP_NAME}")
        self._update_mode_label()

    def _update_mode_label(self):
        tags = []
        if self.webtoon:
            tags.append("웹툰")
        elif self.two_page:
            tags.append("두 쪽" + (" ←" if self.rtl else ""))
        if self.slide_timer.isActive():
            tags.append("▶ 슬라이드쇼")
        self.lbl_mode.setText("  ".join(tags))

    # ================================================================ 끌어다 놓기 / 종료
    def dragEnterEvent(self, ev):
        if ev.mimeData().hasUrls():
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        urls = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        if urls:
            self.open_path(urls[0])

    def closeEvent(self, ev):
        if self.isFullScreen():
            self._show_cursor()
        else:
            self.settings.setValue("geometry", self.saveGeometry())
        self._stop_movie()
        if self.source:
            self.source.close()
        super().closeEvent(ev)


KEY_HELP = """[ 넘기기 ]
→ / PageDown / 스페이스 / 휠 아래 : 다음
← / PageUp / Backspace / 휠 위 : 이전
Home / End : 처음 / 마지막
Ctrl+→ / Ctrl+← ( ] / [ ) : 다음 / 이전 폴더·압축파일
Ctrl+G : 번호로 이동
(마지막 장에서 한 번 더 넘기면 다음 폴더로 넘어갑니다)

[ 크기 ]
0 : 창에 맞추기     F : 가로 폭에 맞추기     1 : 원본 크기
+ / - / Ctrl+휠 : 확대 / 축소
마우스로 끌기 : 크게 본 이미지 움직이기

[ 보기 ]
Enter / F11 / 더블클릭 : 전체 화면      Esc : 전체 화면 해제(창일 때는 닫기)
D : 두 쪽 보기(만화책)      Ctrl+D : 오른쪽부터 읽기
W : 웹툰 보기(세로로 이어 보기)
T : 썸네일 줄      F5 / S : 슬라이드쇼
R / L : 오른쪽 / 왼쪽 회전      H : 좌우 뒤집기

[ 파일 ]
Ctrl+O : 열기      Ctrl+E : 탐색기에서 보기
Ctrl+C : 이미지 복사      Ctrl+Shift+C : 경로 복사
Ctrl+S : 변환 / 크기 줄이기      F2 : 이름 바꾸기
Delete : 휴지통으로      I : 이미지 정보(촬영 정보·AI 프롬프트)"""
