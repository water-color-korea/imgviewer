"""이미지 목록(폴더/압축파일)과 이미지 읽기를 담당합니다."""
import io
import os
import re
import threading
import zipfile
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QSize
from PySide6.QtGui import QImage, QImageReader

try:
    from PIL import Image, ImageOps
    try:
        import pillow_heif  # HEIC/HEIF (아이폰 사진)
        pillow_heif.register_heif_opener()
    except Exception:
        pass
except Exception:  # Pillow 가 없어도 기본 형식은 열립니다
    Image = None
    ImageOps = None

# 보기 가능한 이미지 확장자
IMAGE_EXTS = {
    ".jpg", ".jpeg", ".jpe", ".jfif", ".png", ".gif", ".bmp", ".dib", ".webp",
    ".tif", ".tiff", ".tga", ".ico", ".cur", ".svg", ".svgz", ".psd", ".pcx",
    ".ppm", ".pgm", ".pbm", ".heic", ".heif", ".avif", ".jp2", ".icns", ".dds",
}
ARCHIVE_EXTS = {".zip", ".cbz"}
ANIM_EXTS = {".gif", ".webp", ".png", ".apng"}


def ext_of(name):
    return os.path.splitext(name)[1].lower()


def is_image(name):
    return ext_of(name) in IMAGE_EXTS


def is_archive(name):
    return ext_of(name) in ARCHIVE_EXTS


def natural_key(s):
    """'2.jpg' 가 '10.jpg' 보다 앞에 오도록 자연스럽게 정렬"""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


class Entry:
    """이미지 한 장"""

    def __init__(self, name, path=None, archive=None, member=None, size=0, mtime=0):
        self.name = name          # 화면에 보일 이름
        self.path = path          # 실제 파일 경로 (폴더 안의 파일일 때)
        self.archive = archive    # 압축파일 경로 (압축 안의 파일일 때)
        self.member = member      # 압축 안의 ZipInfo
        self.size = size
        self.mtime = mtime

    @property
    def key(self):
        return self.path or f"{self.archive}|{self.member.filename}"

    @property
    def ext(self):
        return ext_of(self.name)

    @property
    def in_archive(self):
        return self.archive is not None


def _zip_display_name(info):
    """윈도우에서 만든 압축파일의 한글 이름 깨짐 복구"""
    name = info.filename
    if not (info.flag_bits & 0x800):
        try:
            name = name.encode("cp437").decode("cp949")
        except Exception:
            pass
    return name


class Source:
    """이미지 묶음 (폴더 또는 압축파일)"""

    def __init__(self, location, entries, kind):
        self.location = location  # 폴더 경로 또는 압축파일 경로
        self.entries = entries
        self.kind = kind          # 'folder' | 'zip'
        self._zip = None
        self._zip_lock = threading.Lock()

    @property
    def title(self):
        return os.path.basename(self.location.rstrip("\\/")) or self.location

    def read_bytes(self, entry):
        if entry.path:
            with open(entry.path, "rb") as f:
                return f.read()
        with self._zip_lock:
            if self._zip is None:
                self._zip = zipfile.ZipFile(self.location)
            return self._zip.read(entry.member)

    def close(self):
        if self._zip is not None:
            try:
                self._zip.close()
            except Exception:
                pass
            self._zip = None

    def index_of_path(self, path):
        if not path:
            return 0
        norm = os.path.normcase(os.path.abspath(path))
        for i, e in enumerate(self.entries):
            if e.path and os.path.normcase(os.path.abspath(e.path)) == norm:
                return i
        return 0


def open_folder(folder):
    entries = []
    try:
        with os.scandir(folder) as it:
            for d in it:
                try:
                    if d.is_file() and is_image(d.name):
                        st = d.stat()
                        entries.append(Entry(d.name, path=d.path, size=st.st_size, mtime=st.st_mtime))
                except OSError:
                    pass
    except OSError:
        pass
    entries.sort(key=lambda e: natural_key(e.name))
    return Source(os.path.abspath(folder), entries, "folder")


def open_zip(path):
    entries = []
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = _zip_display_name(info)
            if "__MACOSX" in name or os.path.basename(name).startswith("._"):
                continue
            if is_image(name):
                mt = 0
                try:
                    import datetime
                    mt = datetime.datetime(*info.date_time).timestamp()
                except Exception:
                    pass
                entries.append(Entry(name, archive=os.path.abspath(path), member=info,
                                     size=info.file_size, mtime=mt))
    entries.sort(key=lambda e: natural_key(e.name))
    return Source(os.path.abspath(path), entries, "zip")


def open_any(path):
    """파일/폴더/압축 경로를 받아 (Source, 시작 위치) 반환"""
    path = os.path.abspath(path)
    if os.path.isdir(path):
        return open_folder(path), 0
    if is_archive(path):
        return open_zip(path), 0
    src = open_folder(os.path.dirname(path))
    return src, src.index_of_path(path)


def sibling_containers(location):
    """같은 위치에 있는 다른 폴더·압축파일 목록 (다음 폴더로 넘어가기용)"""
    parent = os.path.dirname(location.rstrip("\\/"))
    items = []
    try:
        with os.scandir(parent) as it:
            for d in it:
                try:
                    if d.is_dir() and not d.name.startswith("."):
                        items.append(d.path)
                    elif d.is_file() and is_archive(d.name):
                        items.append(d.path)
                except OSError:
                    pass
    except OSError:
        return []
    items.sort(key=lambda p: natural_key(os.path.basename(p)))
    return items


# ---------------------------------------------------------------- 이미지 디코딩

def decode_image(data, ext, max_size=None):
    """바이트 → QImage. Qt 로 먼저 시도하고 안 되면 Pillow 로 엽니다.
    max_size(QSize)를 주면 그 크기 안으로 줄여서 읽습니다(썸네일용)."""
    ba = QByteArray(data)
    buf = QBuffer(ba)
    buf.open(QIODevice.ReadOnly)
    reader = QImageReader(buf)
    reader.setAutoTransform(True)  # 사진의 회전 정보(EXIF) 반영
    reader.setAllocationLimit(0)
    if max_size is not None:
        sz = reader.size()
        if sz.isValid() and (sz.width() > max_size.width() or sz.height() > max_size.height()):
            reader.setScaledSize(sz.scaled(max_size, _KEEP))
    img = reader.read()
    buf.close()
    if not img.isNull():
        return img
    return _decode_with_pillow(data, max_size)


def _decode_with_pillow(data, max_size=None):
    if Image is None:
        return QImage()
    try:
        im = Image.open(io.BytesIO(data))
        try:
            im = ImageOps.exif_transpose(im)
        except Exception:
            pass
        if max_size is not None:
            im.thumbnail((max_size.width(), max_size.height()))
        if im.mode not in ("RGB", "RGBA"):
            im = im.convert("RGBA" if ("A" in im.getbands() or im.mode == "P") else "RGB")
        if im.mode == "RGB":
            raw = im.tobytes("raw", "RGB")
            qimg = QImage(raw, im.width, im.height, im.width * 3, QImage.Format_RGB888)
        else:
            raw = im.tobytes("raw", "RGBA")
            qimg = QImage(raw, im.width, im.height, im.width * 4, QImage.Format_RGBA8888)
        return qimg.copy()  # raw 버퍼와 분리
    except Exception:
        return QImage()


def image_size(data, ext):
    """이미지를 다 읽지 않고 가로·세로 크기만 알아냄"""
    ba = QByteArray(data)
    buf = QBuffer(ba)
    buf.open(QIODevice.ReadOnly)
    reader = QImageReader(buf)
    reader.setAutoTransform(True)
    sz = reader.size()
    if sz.isValid():
        t = reader.transformation()
        # 90도 회전 정보가 있으면 가로세로 바꿈
        from PySide6.QtGui import QImageIOHandler
        if t & QImageIOHandler.TransformationRotate90:
            sz = QSize(sz.height(), sz.width())
        return sz
    if Image is not None:
        try:
            im = Image.open(io.BytesIO(data))
            w, h = im.size
            try:
                o = im.getexif().get(0x0112, 1)
                if o in (5, 6, 7, 8):
                    w, h = h, w
            except Exception:
                pass
            return QSize(w, h)
        except Exception:
            pass
    return QSize(0, 0)


from PySide6.QtCore import Qt  # noqa: E402
_KEEP = Qt.KeepAspectRatio


class ImageCache:
    """최근 이미지 몇 장을 기억하고, 다음/이전 이미지를 미리 읽어 둡니다(빠른 넘김)."""

    def __init__(self, capacity=8):
        self.capacity = capacity
        self._cache = OrderedDict()
        self._futures = {}
        self._lock = threading.Lock()
        self._pool = ThreadPoolExecutor(max_workers=2)

    def clear(self):
        with self._lock:
            self._cache.clear()
            self._futures.clear()

    def _load(self, source, entry):
        try:
            data = source.read_bytes(entry)
        except Exception:
            return QImage(), b""
        return decode_image(data, entry.ext), data

    def get(self, source, entry):
        """(QImage, 원본 바이트) 를 돌려줍니다."""
        key = entry.key
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                return self._cache[key]
            fut = self._futures.pop(key, None)
        result = fut.result() if fut is not None else self._load(source, entry)
        self._put(key, result)
        return result

    def _put(self, key, result):
        with self._lock:
            self._cache[key] = result
            self._cache.move_to_end(key)
            while len(self._cache) > self.capacity:
                self._cache.popitem(last=False)

    def prefetch(self, source, entry):
        key = entry.key
        with self._lock:
            if key in self._cache or key in self._futures:
                return
            while len(self._futures) >= 6:  # 오래된 미리읽기는 버림
                self._futures.pop(next(iter(self._futures)))
            self._futures[key] = self._pool.submit(self._load, source, entry)

    def forget(self, entry):
        with self._lock:
            self._cache.pop(entry.key, None)
            self._futures.pop(entry.key, None)
