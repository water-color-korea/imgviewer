"""한 장(또는 두 쪽) 보기 화면 — 확대/축소, 이동, 회전"""
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPixmap, QTransform
from PySide6.QtWidgets import QWidget

ZOOM_STEPS = [0.05, 0.1, 0.15, 0.2, 0.25, 0.33, 0.5, 0.67, 0.75, 0.85, 1.0, 1.25, 1.5,
              2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 16.0, 24.0, 32.0]


class Canvas(QWidget):
    navigate = Signal(int)        # +1 다음, -1 이전
    zoomChanged = Signal()
    toggleFullscreen = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WA_OpaquePaintEvent)
        self.bg = QColor("#1b1b1d")
        self.src = QImage()       # 원본
        self.pix = QPixmap()      # 회전/뒤집기 적용된 이미지
        self.rotation = 0
        self.flip_h = False
        self.mode = "fit"         # fit | width | original | custom
        self.custom_scale = 1.0
        self.upscale_small = False
        self.off = QPointF(0, 0)
        self._scaled = None       # (크기, QPixmap) 축소본 캐시
        self._drag = None
        self.error_text = ""
        self.hint_text = "이미지를 끌어다 놓거나 Ctrl+O 로 여세요"
        self.logo = None          # 시작 화면 로고 (QPixmap)
        self._osd = ""
        self._osd_timer = QTimer(self, singleShot=True, timeout=self._clear_osd)

    # ------------------------------------------------------------ 이미지 설정
    def set_image(self, img, keep_view=False):
        self.src = img if img is not None else QImage()
        self.error_text = ""
        if not keep_view:
            self.rotation = 0
            self.flip_h = False
            if self.mode == "custom":
                self.mode = "fit"
        self._rebuild()
        if not keep_view:
            self._reset_offset()
        self._clamp()
        self.update()
        self.zoomChanged.emit()

    def set_frame(self, img):
        """움직이는 이미지의 다음 프레임 (보기 상태 유지)"""
        self.src = img
        self._rebuild()
        self.update()

    def set_error(self, text):
        self.src = QImage()
        self.pix = QPixmap()
        self._scaled = None
        self.error_text = text
        self.update()

    def _rebuild(self):
        self._scaled = None
        if self.src.isNull():
            self.pix = QPixmap()
            return
        img = self.src
        if self.rotation or self.flip_h:
            t = QTransform()
            if self.flip_h:
                t.scale(-1, 1)
            if self.rotation:
                t.rotate(self.rotation)
            img = img.transformed(t, Qt.SmoothTransformation)
        self.pix = QPixmap.fromImage(img)

    def has_image(self):
        return not self.pix.isNull()

    # ------------------------------------------------------------ 회전/뒤집기
    def rotate(self, deg):
        self.rotation = (self.rotation + deg) % 360
        self._rebuild()
        self._reset_offset()
        self.update()
        self.zoomChanged.emit()

    def flip(self):
        self.flip_h = not self.flip_h
        self._rebuild()
        self.update()

    # ------------------------------------------------------------ 배율 계산
    def _dpr(self):
        return self.devicePixelRatioF() or 1.0

    def _view_px(self):
        d = self._dpr()
        return self.width() * d, self.height() * d

    def scale(self):
        if self.pix.isNull():
            return 1.0
        vw, vh = self._view_px()
        w, h = self.pix.width(), self.pix.height()
        if self.mode == "original":
            return 1.0
        if self.mode == "custom":
            return self.custom_scale
        if self.mode == "width":
            s = vw / w
        else:
            s = min(vw / w, vh / h)
        if not self.upscale_small:
            s = min(s, 1.0)
        return max(s, 0.001)

    def set_mode(self, mode):
        self.mode = mode
        self._scaled = None
        self._reset_offset()
        self.update()
        self.zoomChanged.emit()

    def zoom_step(self, direction, anchor=None):
        cur = self.scale()
        if direction > 0:
            nxt = next((z for z in ZOOM_STEPS if z > cur * 1.001), ZOOM_STEPS[-1])
        else:
            nxt = next((z for z in reversed(ZOOM_STEPS) if z < cur * 0.999), ZOOM_STEPS[0])
        self.zoom_to(nxt, anchor)

    def zoom_to(self, s, anchor=None):
        if self.pix.isNull():
            return
        old = self.scale()
        if anchor is None:
            anchor = QPointF(self.width() / 2, self.height() / 2)
        # 마우스 아래 지점이 그대로 있도록 위치 보정
        center = QPointF(self.width() / 2, self.height() / 2) + self.off
        rel = anchor - center
        self.mode = "custom"
        self.custom_scale = s
        self.off = self.off - rel * (s / old) + rel
        self._scaled = None
        self._clamp()
        self.update()
        self.zoomChanged.emit()

    # ------------------------------------------------------------ 위치(이동)
    def _disp_size(self):
        s = self.scale() / self._dpr()
        return self.pix.width() * s, self.pix.height() * s

    def _reset_offset(self):
        self.off = QPointF(0, 0)
        if self.pix.isNull():
            return
        dw, dh = self._disp_size()
        if dh > self.height():   # 세로로 길면 위쪽부터 보여줌
            self.off.setY((dh - self.height()) / 2)
        self._clamp()

    def _clamp(self):
        if self.pix.isNull():
            return
        dw, dh = self._disp_size()
        mx = max(0.0, (dw - self.width()) / 2)
        my = max(0.0, (dh - self.height()) / 2)
        self.off.setX(min(mx, max(-mx, self.off.x())))
        self.off.setY(min(my, max(-my, self.off.y())))

    def overflow(self):
        """(가로로 넘침, 세로로 넘침)"""
        if self.pix.isNull():
            return False, False
        dw, dh = self._disp_size()
        return dw > self.width() + 1, dh > self.height() + 1

    def pan_by(self, dx, dy):
        """이동하고, 실제로 움직였으면 True"""
        before = QPointF(self.off)
        self.off += QPointF(-dx, -dy)
        self._clamp()
        self.update()
        return (self.off - before).manhattanLength() > 0.5

    # ------------------------------------------------------------ 안내 문구
    def osd(self, text, ms=1400):
        self._osd = text
        self._osd_timer.start(ms)
        self.update()

    def _clear_osd(self):
        self._osd = ""
        self.update()

    # ------------------------------------------------------------ 그리기
    def paintEvent(self, ev):
        p = QPainter(self)
        p.fillRect(self.rect(), self.bg)
        if self.pix.isNull():
            if self.error_text:
                p.setPen(QColor("#8a8a8f"))
                f = QFont(self.font())
                f.setPointSize(13)
                p.setFont(f)
                p.drawText(self.rect(), Qt.AlignCenter, self.error_text)
            else:
                self._draw_welcome(p)
        else:
            dw, dh = self._disp_size()
            x = (self.width() - dw) / 2 + self.off.x()
            y = (self.height() - dh) / 2 + self.off.y()
            target = QRectF(x, y, dw, dh)
            s = self.scale()
            if s < 0.999:
                # 축소할 때는 고품질 축소본을 만들어 둠
                size = (max(1, round(self.pix.width() * s)), max(1, round(self.pix.height() * s)))
                if self._scaled is None or self._scaled[0] != size:
                    sp = self.pix.scaled(size[0], size[1], Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
                    sp.setDevicePixelRatio(self._dpr())
                    self._scaled = (size, sp)
                p.drawPixmap(target.topLeft(), self._scaled[1])
            else:
                p.setRenderHint(QPainter.SmoothPixmapTransform, s < 4.0)
                p.drawPixmap(target, self.pix, QRectF(self.pix.rect()))
        if self._osd:
            self._draw_osd(p)
        p.end()

    def _draw_welcome(self, p):
        """처음 화면: 로고 + 이름 + 만든 이"""
        from . import CREDIT, __version__
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        cx, cy = self.width() / 2, self.height() / 2
        if self.logo is not None and not self.logo.isNull():
            p.drawPixmap(QRectF(cx - 48, cy - 130, 96, 96), self.logo, QRectF(self.logo.rect()))
        f = QFont(self.font())
        f.setPointSize(20)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#f2f2f5"))
        p.drawText(QRectF(0, cy - 26, self.width(), 40), Qt.AlignCenter, "이미지 뷰어")
        f.setPointSize(11)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor("#8a8a8f"))
        p.drawText(QRectF(0, cy + 18, self.width(), 26), Qt.AlignCenter, self.hint_text)
        f.setPointSize(10)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor("#5b8ff0"))
        p.drawText(QRectF(0, self.height() - 46, self.width(), 24), Qt.AlignCenter,
                   f"{CREDIT}  ·  v{__version__}")

    def _draw_osd(self, p):
        f = QFont(self.font())
        f.setPointSize(12)
        f.setBold(True)
        p.setFont(f)
        fm = p.fontMetrics()
        w = fm.horizontalAdvance(self._osd) + 36
        h = fm.height() + 20
        r = QRectF((self.width() - w) / 2, self.height() - h - 30, w, h)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(0, 0, 0, 170))
        p.drawRoundedRect(r, 10, 10)
        p.setPen(QColor("#ffffff"))
        p.drawText(r, Qt.AlignCenter, self._osd)

    def resizeEvent(self, ev):
        self._clamp()
        super().resizeEvent(ev)
        self.zoomChanged.emit()

    # ------------------------------------------------------------ 마우스
    def wheelEvent(self, ev):
        dy = ev.angleDelta().y()
        if dy == 0:
            return
        if ev.modifiers() & Qt.ControlModifier:
            self.zoom_step(1 if dy > 0 else -1, ev.position())
            return
        ox, oy = self.overflow()
        if oy:
            # 크게 보고 있을 때는 휠로 위아래 이동, 끝에 닿으면 다음/이전 장
            if not self.pan_by(0, -dy * 1.2):
                self.navigate.emit(-1 if dy > 0 else 1)
            return
        self.navigate.emit(-1 if dy > 0 else 1)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._drag = ev.position()
            if any(self.overflow()):
                self.setCursor(Qt.ClosedHandCursor)
        elif ev.button() == Qt.BackButton:
            self.navigate.emit(-1)
        elif ev.button() == Qt.ForwardButton:
            self.navigate.emit(1)
        elif ev.button() == Qt.MiddleButton:
            self.toggleFullscreen.emit()

    def mouseMoveEvent(self, ev):
        if self._drag is not None and ev.buttons() & Qt.LeftButton:
            d = ev.position() - self._drag
            self._drag = ev.position()
            self.pan_by(-d.x(), -d.y())
        elif not ev.buttons():
            self.setCursor(Qt.OpenHandCursor if any(self.overflow()) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, ev):
        self._drag = None
        self.setCursor(Qt.OpenHandCursor if any(self.overflow()) else Qt.ArrowCursor)

    def mouseDoubleClickEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.toggleFullscreen.emit()
