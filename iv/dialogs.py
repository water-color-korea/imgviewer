"""이미지 정보 창, 형식 변환 창"""
import datetime
import io
import os

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QMessageBox, QPlainTextEdit, QProgressDialog, QPushButton,
                               QRadioButton, QSlider, QSpinBox, QVBoxLayout, QWidget)

try:
    from PIL import ExifTags, Image, ImageOps
except Exception:
    Image = None


def human_size(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


EXIF_KO = {
    "Make": "제조사", "Model": "카메라", "LensModel": "렌즈", "DateTimeOriginal": "촬영 일시",
    "ExposureTime": "노출 시간", "FNumber": "조리개(F)", "ISOSpeedRatings": "ISO",
    "FocalLength": "초점 거리", "Flash": "플래시", "Software": "소프트웨어",
    "Artist": "작가", "Orientation": "방향", "ExposureBiasValue": "노출 보정",
    "WhiteBalance": "화이트밸런스", "FocalLengthIn35mmFilm": "35mm 환산 초점거리",
}


def image_info_text(entry, data, qimg):
    lines = [f"파일 이름 : {os.path.basename(entry.name)}"]
    if entry.path:
        lines.append(f"위치      : {os.path.dirname(entry.path)}")
    else:
        lines.append(f"압축 파일 : {entry.archive}")
        lines.append(f"압축 안 경로 : {entry.name}")
    lines.append(f"파일 크기 : {human_size(len(data) if data else entry.size)}")
    if entry.mtime:
        lines.append(f"수정 날짜 : {datetime.datetime.fromtimestamp(entry.mtime):%Y-%m-%d %H:%M:%S}")
    if not qimg.isNull():
        lines.append(f"해상도    : {qimg.width()} × {qimg.height()} 픽셀")
    if Image is None or not data:
        return "\n".join(lines)
    try:
        im = Image.open(io.BytesIO(data))
        lines.append(f"형식      : {im.format}  ({im.mode})")
        frames = getattr(im, "n_frames", 1)
        if frames > 1:
            lines.append(f"프레임 수 : {frames}")
        dpi = im.info.get("dpi")
        if dpi:
            lines.append(f"DPI       : {round(float(dpi[0]))}")
        exif = im.getexif()
        tags = {}
        for k, v in exif.items():
            tags[ExifTags.TAGS.get(k, k)] = v
        try:
            for k, v in exif.get_ifd(0x8769).items():
                tags[ExifTags.TAGS.get(k, k)] = v
        except Exception:
            pass
        exif_lines = []
        for k, ko in EXIF_KO.items():
            if k in tags and k != "Orientation":
                v = tags[k]
                if k == "ExposureTime":
                    try:
                        f = float(v)
                        v = f"1/{round(1 / f)} 초" if 0 < f < 1 else f"{f} 초"
                    except Exception:
                        pass
                elif k == "FNumber":
                    v = f"F{float(v):.1f}"
                elif k == "FocalLength":
                    v = f"{float(v):.0f} mm"
                exif_lines.append(f"{ko} : {v}")
        if exif_lines:
            lines.append("")
            lines.append("[ 촬영 정보 ]")
            lines += exif_lines
        # AI 이미지(Stable Diffusion 등)의 프롬프트
        text = im.info.get("parameters") or im.info.get("prompt") or im.info.get("Comment")
        if not text and "UserComment" in tags:
            uc = tags["UserComment"]
            if isinstance(uc, bytes):
                uc = uc[8:].decode("utf-16-be", "ignore") if uc[:8] == b"UNICODE\x00" else uc[8:].decode("utf-8", "ignore")
            text = uc
        if text:
            lines.append("")
            lines.append("[ AI 생성 정보 (프롬프트) ]")
            lines.append(str(text))
    except Exception:
        pass
    return "\n".join(lines)


class InfoDialog(QDialog):
    def __init__(self, text, parent=None):
        super().__init__(parent)
        self.setWindowTitle("이미지 정보")
        self.resize(560, 460)
        lay = QVBoxLayout(self)
        box = QPlainTextEdit(text)
        box.setReadOnly(True)
        f = box.font()
        f.setPointSize(10)
        box.setFont(f)
        lay.addWidget(box)
        row = QHBoxLayout()
        copy = QPushButton("전체 복사")
        copy.clicked.connect(lambda: QApplication.clipboard().setText(text))
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        row.addStretch(1)
        row.addWidget(copy)
        row.addWidget(close)
        lay.addLayout(row)


# ------------------------------------------------------------------ 변환
FORMATS = [("JPG", "JPEG", ".jpg"), ("PNG", "PNG", ".png"), ("WebP", "WEBP", ".webp"),
           ("BMP", "BMP", ".bmp"), ("GIF", "GIF", ".gif"), ("TIFF", "TIFF", ".tif")]
try:
    from PIL import features as _features
    if _features.check("avif"):
        FORMATS.append(("AVIF", "AVIF", ".avif"))
except Exception:
    pass


class ConvertDialog(QDialog):
    """여러 이미지의 형식·크기를 한꺼번에 바꿉니다."""

    def __init__(self, source, current_index, selected=None, parent=None):
        super().__init__(parent)
        self.source = source
        self.current_index = current_index
        self.setWindowTitle("이미지 변환 / 크기 줄이기")
        self.setMinimumWidth(480)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        tgt = QWidget()
        tl = QHBoxLayout(tgt)
        tl.setContentsMargins(0, 0, 0, 0)
        self.rb_cur = QRadioButton("지금 보는 이미지")
        self.rb_all = QRadioButton(f"목록 전체 ({len(source.entries)}장)")
        self.rb_cur.setChecked(True)
        tl.addWidget(self.rb_cur)
        tl.addWidget(self.rb_all)
        tl.addStretch(1)
        form.addRow("대상", tgt)

        self.fmt = QComboBox()
        for label, _, _ in FORMATS:
            self.fmt.addItem(label)
        self.fmt.currentIndexChanged.connect(self._fmt_changed)
        form.addRow("저장 형식", self.fmt)

        qw = QWidget()
        ql = QHBoxLayout(qw)
        ql.setContentsMargins(0, 0, 0, 0)
        self.quality = QSlider(Qt.Horizontal)
        self.quality.setRange(1, 100)
        self.quality.setValue(90)
        self.qlabel = QLabel("90")
        self.qlabel.setFixedWidth(30)
        self.quality.valueChanged.connect(lambda v: self.qlabel.setText(str(v)))
        ql.addWidget(self.quality)
        ql.addWidget(self.qlabel)
        form.addRow("품질", qw)

        rw = QWidget()
        rl = QHBoxLayout(rw)
        rl.setContentsMargins(0, 0, 0, 0)
        self.resize_mode = QComboBox()
        self.resize_mode.addItems(["원본 크기 유지", "긴 쪽을 최대", "가로를 최대", "비율(%)"])
        self.resize_val = QSpinBox()
        self.resize_val.setRange(1, 20000)
        self.resize_val.setValue(1920)
        self.resize_unit = QLabel("px")
        self.resize_mode.currentIndexChanged.connect(self._resize_changed)
        rl.addWidget(self.resize_mode)
        rl.addWidget(self.resize_val)
        rl.addWidget(self.resize_unit)
        rl.addStretch(1)
        form.addRow("크기", rw)

        ow = QWidget()
        ol = QHBoxLayout(ow)
        ol.setContentsMargins(0, 0, 0, 0)
        base = source.location if source.kind == "folder" else os.path.dirname(source.location)
        name = "변환" if source.kind == "folder" else os.path.splitext(os.path.basename(source.location))[0] + "_변환"
        self.outdir = QLineEdit(os.path.join(base, name))
        btn = QPushButton("찾아보기…")
        btn.clicked.connect(self._browse)
        ol.addWidget(self.outdir)
        ol.addWidget(btn)
        form.addRow("저장 폴더", ow)

        self.keep_meta = QCheckBox("촬영 정보(EXIF) 유지")
        self.keep_meta.setChecked(True)
        form.addRow("", self.keep_meta)
        lay.addLayout(form)

        bb = QDialogButtonBox()
        bb.addButton("변환 시작", QDialogButtonBox.AcceptRole)
        bb.addButton("취소", QDialogButtonBox.RejectRole)
        bb.accepted.connect(self._run)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self._resize_changed(0)
        self._fmt_changed(0)

    def _fmt_changed(self, i):
        lossy = FORMATS[self.fmt.currentIndex()][0] in ("JPG", "WebP", "AVIF")
        self.quality.setEnabled(lossy)

    def _resize_changed(self, i):
        self.resize_val.setEnabled(i != 0)
        if i == 3:
            self.resize_unit.setText("%")
            if self.resize_val.value() > 400:
                self.resize_val.setValue(50)
        else:
            self.resize_unit.setText("px")
            if self.resize_val.value() <= 400:
                self.resize_val.setValue(1920)

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "저장 폴더 선택", self.outdir.text())
        if d:
            self.outdir.setText(d)

    def _run(self):
        if Image is None:
            QMessageBox.warning(self, "변환", "Pillow 가 설치되어 있지 않습니다.")
            return
        entries = self.source.entries if self.rb_all.isChecked() else [self.source.entries[self.current_index]]
        label, pil_fmt, ext = FORMATS[self.fmt.currentIndex()]
        out = self.outdir.text().strip()
        try:
            os.makedirs(out, exist_ok=True)
        except OSError as e:
            QMessageBox.warning(self, "변환", f"저장 폴더를 만들 수 없습니다.\n{e}")
            return
        prog = QProgressDialog("변환 중…", "중지", 0, len(entries), self)
        prog.setWindowTitle("변환")
        prog.setWindowModality(Qt.WindowModal)
        prog.setMinimumDuration(300)
        ok = fail = 0
        for n, e in enumerate(entries):
            if prog.wasCanceled():
                break
            prog.setValue(n)
            prog.setLabelText(f"{n + 1} / {len(entries)}  {os.path.basename(e.name)}")
            QApplication.processEvents()
            try:
                self._convert_one(e, out, pil_fmt, ext)
                ok += 1
            except Exception:
                fail += 1
        prog.setValue(len(entries))
        msg = f"{ok}장 변환 완료" + (f", {fail}장 실패" if fail else "") + f"\n\n저장 위치: {out}"
        box = QMessageBox(QMessageBox.Information, "변환 완료", msg, parent=self)
        open_btn = box.addButton("폴더 열기", QMessageBox.ActionRole)
        box.addButton("확인", QMessageBox.AcceptRole)
        box.exec()
        if box.clickedButton() is open_btn:
            from . import winutil
            winutil.open_folder(out)
        self.accept()

    def _convert_one(self, e, out, pil_fmt, ext):
        data = self.source.read_bytes(e)
        im = Image.open(io.BytesIO(data))
        exif = im.info.get("exif") if self.keep_meta.isChecked() else None
        icc = im.info.get("icc_profile")
        im = ImageOps.exif_transpose(im)
        if exif:
            try:  # 회전은 이미 적용했으니 방향 정보는 '정방향'으로
                ex = Image.Exif()
                ex.load(exif)
                ex[0x0112] = 1
                exif = ex.tobytes()
            except Exception:
                exif = None
        mode = self.resize_mode.currentIndex()
        v = self.resize_val.value()
        w, h = im.size
        if mode == 1 and max(w, h) > v:
            r = v / max(w, h)
            im = im.resize((max(1, round(w * r)), max(1, round(h * r))), Image.LANCZOS)
        elif mode == 2 and w > v:
            r = v / w
            im = im.resize((v, max(1, round(h * r))), Image.LANCZOS)
        elif mode == 3 and v != 100:
            im = im.resize((max(1, round(w * v / 100)), max(1, round(h * v / 100))), Image.LANCZOS)
        if pil_fmt in ("JPEG", "BMP"):
            if im.mode in ("RGBA", "LA", "P", "PA"):
                im = im.convert("RGBA")
                bg = Image.new("RGB", im.size, (255, 255, 255))
                bg.paste(im, mask=im.split()[-1])
                im = bg
            elif im.mode != "RGB":
                im = im.convert("RGB")
        elif im.mode not in ("RGB", "RGBA", "L", "P"):
            im = im.convert("RGBA")
        stem = os.path.splitext(os.path.basename(e.name))[0]
        target = os.path.join(out, stem + ext)
        k = 2
        while os.path.exists(target):
            target = os.path.join(out, f"{stem} ({k}){ext}")
            k += 1
        kw = {}
        if pil_fmt in ("JPEG", "WEBP", "AVIF"):
            kw["quality"] = self.quality.value()
        if pil_fmt == "JPEG":
            kw["optimize"] = True
        if pil_fmt == "PNG":
            kw["optimize"] = True
        if exif and pil_fmt in ("JPEG", "WEBP", "PNG", "TIFF", "AVIF"):
            kw["exif"] = exif
        if icc and pil_fmt in ("JPEG", "WEBP", "PNG", "TIFF", "AVIF"):
            kw["icc_profile"] = icc
        im.save(target, pil_fmt, **kw)
