"""아래쪽 썸네일 줄"""
import threading
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import QAbstractItemView, QListView, QListWidget, QListWidgetItem

from . import loader

THUMB = 96


class _Bus(QObject):
    done = Signal(int, int, QImage)


class ThumbBar(QListWidget):
    picked = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFocusPolicy(Qt.NoFocus)
        self.setViewMode(QListView.IconMode)
        self.setFlow(QListView.LeftToRight)
        self.setWrapping(False)
        self.setMovement(QListView.Static)
        self.setResizeMode(QListView.Adjust)
        self.setUniformItemSizes(True)
        self.setIconSize(QSize(THUMB, THUMB))
        self.setGridSize(QSize(THUMB + 14, THUMB + 30))
        self.setFixedHeight(THUMB + 50)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setTextElideMode(Qt.ElideMiddle)
        self.setStyleSheet(
            "QListWidget{background:#141416;border:none;border-top:1px solid #2a2a2e;color:#9a9aa0}"
            "QListWidget::item{border-radius:6px;padding:2px}"
            "QListWidget::item:selected{background:#2f6fde;color:white}"
            "QListWidget::item:hover:!selected{background:#2a2a30}")
        self.source = None
        self._gen = 0
        self._requested = set()
        self._pool = ThreadPoolExecutor(max_workers=2)
        self._lock = threading.Lock()
        self._bus = _Bus()
        self._bus.done.connect(self._on_done)
        self._placeholder = self._make_placeholder()
        self._timer = QTimer(self, singleShot=True, interval=60, timeout=self._load_visible)
        self.horizontalScrollBar().valueChanged.connect(lambda *_: self._timer.start())
        self.itemClicked.connect(lambda it: self.picked.emit(self.row(it)))

    def _make_placeholder(self):
        pm = QPixmap(THUMB, THUMB)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.fillRect(8, 8, THUMB - 16, THUMB - 16, QColor("#26262a"))
        p.end()
        return QIcon(pm)

    def set_source(self, source):
        self._gen += 1
        self.source = source
        self._requested.clear()
        self.clear()
        if source is None:
            return
        self.setUpdatesEnabled(False)
        for e in source.entries:
            it = QListWidgetItem(self._placeholder, e.name.rsplit("/", 1)[-1])
            it.setToolTip(e.name)
            it.setSizeHint(QSize(THUMB + 10, THUMB + 26))
            self.addItem(it)
        self.setUpdatesEnabled(True)
        self._timer.start()

    def set_current(self, i, count=1):
        if not (0 <= i < self.count()):
            return
        self.blockSignals(True)
        self.clearSelection()
        for k in range(i, min(i + count, self.count())):
            self.item(k).setSelected(True)
        self.blockSignals(False)
        self.scrollToItem(self.item(i), QAbstractItemView.PositionAtCenter)
        self._timer.start()

    def remove_row(self, i):
        it = self.takeItem(i)
        del it
        # 번호가 밀리므로 다시 그림
        self._gen += 1
        self._requested.clear()
        self._timer.start()

    def showEvent(self, ev):
        super().showEvent(ev)
        self._timer.start()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._timer.start()

    def _load_visible(self):
        if self.source is None or not self.isVisible() or self.count() == 0:
            return
        vp = self.viewport().rect()
        y = vp.height() // 2
        first = self.indexAt(QPoint(5, y)).row()
        last = self.indexAt(QPoint(vp.right() - 5, y)).row()
        if first < 0:
            first = 0
        if last < 0:
            last = self.count() - 1
        for i in range(max(0, first - 8), min(self.count(), last + 9)):
            if i not in self._requested:
                self._requested.add(i)
                self._submit(i)

    def _submit(self, i):
        gen = self._gen
        src = self.source
        if i >= len(src.entries):
            return
        entry = src.entries[i]

        def work():
            if gen != self._gen:
                return
            try:
                img = loader.decode_image(src.read_bytes(entry), entry.ext, QSize(THUMB, THUMB))
            except Exception:
                img = QImage()
            self._bus.done.emit(i, gen, img)

        self._pool.submit(work)

    def _on_done(self, i, gen, img):
        if gen != self._gen or i >= self.count() or img.isNull():
            return
        pm = QPixmap(THUMB, THUMB)
        pm.fill(Qt.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        sc = img.scaled(THUMB, THUMB, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        p.drawImage((THUMB - sc.width()) // 2, (THUMB - sc.height()) // 2, sc)
        p.end()
        icon = QIcon(pm)
        icon.addPixmap(pm, QIcon.Selected)  # 선택돼도 색이 덮이지 않게
        self.item(i).setIcon(icon)
