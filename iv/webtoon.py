"""웹툰 보기 — 모든 이미지를 세로로 이어서 스크롤"""
import bisect
import threading
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QImageReader, QPainter
from PySide6.QtWidgets import QAbstractScrollArea

from . import loader


def entry_size(source, entry):
    """이미지 크기만 빠르게 읽기"""
    if entry.path:
        r = QImageReader(entry.path)
        r.setAutoTransform(True)
        sz = r.size()
        if sz.isValid():
            from PySide6.QtGui import QImageIOHandler
            if r.transformation() & QImageIOHandler.TransformationRotate90:
                sz = QSize(sz.height(), sz.width())
            return sz
    try:
        return loader.image_size(source.read_bytes(entry), entry.ext)
    except Exception:
        return QSize(0, 0)


class _Bus(QObject):
    loaded = Signal(int, int)  # (번호, 세대)


class WebtoonView(QAbstractScrollArea):
    currentChanged = Signal(int)
    toggleFullscreen = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFrameShape(QAbstractScrollArea.NoFrame)
        self.viewport().setStyleSheet("background:#1b1b1d")
        self.source = None
        self.sizes = []
        self.tops = []
        self.total = 0
        self.zoom = 1.0
        self.gap = 0
        self._imgs = {}          # 번호 → 축소된 QImage
        self._pending = set()
        self._gen = 0
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=3)
        self._bus = _Bus()
        self._bus.loaded.connect(self._on_loaded)
        self._current = -1
        self._drag = None
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.verticalScrollBar().setSingleStep(80)

    # ------------------------------------------------------------ 설정
    def set_source(self, source, start=0):
        self._gen += 1
        self.source = source
        with self._lock:
            self._imgs.clear()
            self._pending.clear()
        self.sizes = [entry_size(source, e) for e in source.entries] if source else []
        self._layout()
        self._current = -1
        self.scroll_to_index(start)

    def clear(self):
        self.source = None
        self.sizes = []
        self._gen += 1
        with self._lock:
            self._imgs.clear()
        self._layout()

    def _display_width(self):
        vw = self.viewport().width()
        widths = [s.width() for s in self.sizes if s.width() > 0]
        base = max(widths) if widths else vw
        dpr = self.devicePixelRatioF() or 1.0
        return max(50, min(vw, base / dpr) * self.zoom)

    def _layout(self):
        dw = self._display_width()
        self.tops = []
        y = 0
        for s in self.sizes:
            self.tops.append(y)
            h = dw * s.height() / s.width() if s.width() > 0 else dw * 1.4
            y += h + self.gap
        self.tops.append(y)
        self.total = y
        sb = self.verticalScrollBar()
        sb.setRange(0, max(0, int(self.total - self.viewport().height())))
        sb.setPageStep(self.viewport().height())
        self.viewport().update()

    def set_zoom(self, z):
        old_idx, frac = self._anchor()
        self.zoom = max(0.2, min(4.0, z))
        self._layout()
        self._restore_anchor(old_idx, frac)

    def _anchor(self):
        if not self.sizes:
            return 0, 0.0
        y = self.verticalScrollBar().value()
        i = max(0, bisect.bisect_right(self.tops, y) - 1)
        i = min(i, len(self.sizes) - 1)
        h = self.tops[i + 1] - self.tops[i]
        return i, (y - self.tops[i]) / h if h else 0.0

    def _restore_anchor(self, i, frac):
        if not self.sizes:
            return
        h = self.tops[i + 1] - self.tops[i]
        self.verticalScrollBar().setValue(int(self.tops[i] + frac * h))

    def scroll_to_index(self, i):
        if not self.sizes:
            return
        i = max(0, min(i, len(self.sizes) - 1))
        self.verticalScrollBar().setValue(int(self.tops[i]))
        self._on_scroll()

    def scroll_by(self, dy):
        sb = self.verticalScrollBar()
        sb.setValue(int(sb.value() + dy))

    def page(self, direction):
        self.scroll_by(direction * self.viewport().height() * 0.9)

    def current_index(self):
        return max(0, self._current)

    # ------------------------------------------------------------ 불러오기
    def _request(self, i, width_px):
        with self._lock:
            if i in self._pending:
                return
            self._pending.add(i)
        gen = self._gen
        src = self.source
        entry = src.entries[i]

        def work():
            try:
                data = src.read_bytes(entry)
                img = loader.decode_image(data, entry.ext)
                if not img.isNull() and img.width() > width_px:
                    img = img.scaledToWidth(int(width_px), Qt.SmoothTransformation)
            except Exception:
                img = QImage()
            if gen != self._gen:
                return
            with self._lock:
                self._imgs[i] = img
                self._pending.discard(i)
            self._bus.loaded.emit(i, gen)

        self._pool.submit(work)

    def _on_loaded(self, i, gen):
        if gen == self._gen:
            self.viewport().update()

    def _visible_range(self):
        if not self.sizes:
            return 0, -1
        y0 = self.verticalScrollBar().value()
        y1 = y0 + self.viewport().height()
        a = max(0, bisect.bisect_right(self.tops, y0) - 1)
        b = min(len(self.sizes) - 1, max(0, bisect.bisect_left(self.tops, y1) - 1))
        return a, b

    def _on_scroll(self, *_):
        a, b = self._visible_range()
        if b < a:
            return
        # 화면 위쪽 1/3 지점에 있는 그림을 '현재 그림'으로 봄
        y = self.verticalScrollBar().value() + self.viewport().height() / 3
        cur = max(0, min(len(self.sizes) - 1, bisect.bisect_right(self.tops, y) - 1))
        if cur != self._current:
            self._current = cur
            self.currentChanged.emit(cur)
        # 멀리 떨어진 그림은 메모리에서 지움
        with self._lock:
            for k in list(self._imgs):
                if k < a - 6 or k > b + 6:
                    del self._imgs[k]

    # ------------------------------------------------------------ 그리기
    def paintEvent(self, ev):
        p = QPainter(self.viewport())
        p.fillRect(self.viewport().rect(), QColor("#1b1b1d"))
        if not self.sizes:
            p.setPen(QColor("#8a8a8f"))
            p.drawText(self.viewport().rect(), Qt.AlignCenter, "이미지가 없습니다")
            return
        dpr = self.devicePixelRatioF() or 1.0
        dw = self._display_width()
        x = (self.viewport().width() - dw) / 2
        y0 = self.verticalScrollBar().value()
        a, b = self._visible_range()
        want_px = dw * dpr
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        for i in range(a, b + 1):
            top = self.tops[i] - y0
            h = self.tops[i + 1] - self.tops[i] - self.gap
            rect = QRectF(x, top, dw, h)
            with self._lock:
                img = self._imgs.get(i)
            if img is None:
                p.fillRect(rect, QColor("#26262a"))
                p.setPen(QColor("#6d6d73"))
                p.drawText(rect, Qt.AlignCenter, f"{i + 1}  불러오는 중…")
                self._request(i, want_px)
            elif img.isNull():
                p.fillRect(rect, QColor("#26262a"))
                p.setPen(QColor("#a05050"))
                p.drawText(rect, Qt.AlignCenter, "열 수 없는 이미지")
            else:
                p.drawImage(rect, img)
                # 창 크기가 커져서 해상도가 모자라면 다시 읽기
                if img.width() + 2 < min(want_px, self.sizes[i].width()):
                    self._request(i, want_px)
        # 앞뒤 미리 읽기
        for i in (b + 1, b + 2, a - 1):
            if 0 <= i < len(self.sizes):
                with self._lock:
                    has = i in self._imgs
                if not has:
                    self._request(i, want_px)
        p.end()

    def resizeEvent(self, ev):
        i, frac = self._anchor()
        super().resizeEvent(ev)
        self._layout()
        self._restore_anchor(i, frac)

    # ------------------------------------------------------------ 마우스
    def wheelEvent(self, ev):
        if ev.modifiers() & Qt.ControlModifier:
            dy = ev.angleDelta().y()
            self.set_zoom(self.zoom * (1.1 if dy > 0 else 1 / 1.1))
            return
        self.scroll_by(-ev.angleDelta().y() * 1.5)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._drag = ev.position().y()
            self.viewport().setCursor(Qt.ClosedHandCursor)
        elif ev.button() == Qt.MiddleButton:
            self.toggleFullscreen.emit()

    def mouseMoveEvent(self, ev):
        if self._drag is not None:
            y = ev.position().y()
            self.scroll_by(self._drag - y)
            self._drag = y

    def mouseReleaseEvent(self, ev):
        self._drag = None
        self.viewport().setCursor(Qt.ArrowCursor)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.toggleFullscreen.emit()
