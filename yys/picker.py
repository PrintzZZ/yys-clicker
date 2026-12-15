"""全屏取景框：拖拽选区域 / 单击取点，坐标一律按物理像素返回。"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QPoint, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QWidget

from . import vision


def bgr_to_qimage(img: np.ndarray) -> QImage:
    rgb = img[:, :, ::-1].copy()  # BGR → RGB
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, rgb.strides[0], QImage.Format.Format_RGB888).copy()


def bgr_to_qpixmap(img: np.ndarray) -> QPixmap:
    return QPixmap.fromImage(bgr_to_qimage(img))


class RegionPicker(QWidget):
    """mode='region' 拖拽选区；mode='point' 单击取点。"""

    finished_rect = Signal(object)   # (x, y, w, h) 物理像素
    finished_point = Signal(object)  # (x, y) 物理像素
    cancelled = Signal()

    def __init__(self, mode: str = "region", hint: str = ""):
        super().__init__(None)
        self.mode = mode
        self._hint = hint or ("拖动框选要识别的区域" if mode == "region" else "点击要记录的位置")
        # 不用 Qt.Tool：工具窗在“模态对话框里再开窗”的场景下拿不到键盘焦点
        self.setWindowFlags(Qt.WindowType.Window
                            | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        self._screen = screen
        self._dpr = float(screen.devicePixelRatio()) or 1.0
        self._geo = screen.geometry()          # 逻辑像素
        self.setScreen(screen)
        self.setGeometry(self._geo)

        # 先冻结画面，避免选框时游戏画面还在动导致选偏
        self._shot = vision.grab((round(self._geo.x() * self._dpr), round(self._geo.y() * self._dpr),
                                  round(self._geo.width() * self._dpr), round(self._geo.height() * self._dpr)))
        self._pix = bgr_to_qpixmap(self._shot)

        self._start: QPoint | None = None
        self._cur: QPoint | None = None
        self._rect: QRect | None = None

    # ------------------------------------------------------------ 坐标换算
    def _to_physical(self, pt: QPoint) -> tuple[int, int]:
        return (round(self._geo.x() * self._dpr + pt.x() * self._dpr),
                round(self._geo.y() * self._dpr + pt.y() * self._dpr))

    # ------------------------------------------------------------ 事件
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self._cancel()
            return
        self._start = e.position().toPoint()
        self._cur = self._start
        self._rect = None
        self.update()

    def mouseMoveEvent(self, e):
        self._cur = e.position().toPoint()
        if self._start is not None:
            d = self._cur - self._start
            self._rect = QRect(self._start, QSize(d.x(), d.y())).normalized()
        self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        pt = e.position().toPoint()
        if self.mode == "point":
            self.finished_point.emit(self._to_physical(pt))
            self.close()
            return
        if self._start is None:
            return
        d = pt - self._start
        r = QRect(self._start, QSize(d.x(), d.y())).normalized()
        if r.width() < 4 or r.height() < 4:
            self._rect = None
            self._start = None
            self.update()
            return
        # 松手即确认：不依赖 Enter（键盘焦点在某些场景下不可靠）
        self._rect = r
        self._confirm()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self._cancel()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._confirm()
        else:
            super().keyPressEvent(e)

    def _confirm(self):
        if self.mode != "region" or not self._rect or self._rect.width() < 4:
            return
        x, y = self._to_physical(self._rect.topLeft())
        w = round(self._rect.width() * self._dpr)
        h = round(self._rect.height() * self._dpr)
        self.finished_rect.emit((x, y, w, h))
        self.close()

    def _cancel(self):
        self.cancelled.emit()
        self.close()

    # ------------------------------------------------------------ 绘制
    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        p.drawPixmap(self.rect(), self._pix)
        # 压暗
        p.fillRect(self.rect(), QColor(8, 10, 14, 150))

        sel = self._rect
        if sel and sel.width() > 0:
            src = QRect(round(sel.x() * self._dpr), round(sel.y() * self._dpr),
                        round(sel.width() * self._dpr), round(sel.height() * self._dpr))
            p.drawPixmap(sel, self._pix, src)
            pen = QPen(QColor(46, 204, 113), 2)
            p.setPen(pen)
            p.drawRect(sel.adjusted(0, 0, -1, -1))

            pw = round(sel.width() * self._dpr)
            ph = round(sel.height() * self._dpr)
            label = f"{pw} × {ph}"
            p.setFont(QFont("Microsoft YaHei UI", 9))
            fm = p.fontMetrics()
            tw = fm.horizontalAdvance(label) + 12
            box = QRect(sel.x(), max(sel.y() - 24, 4), tw, 20)
            p.fillRect(box, QColor(46, 204, 113, 235))
            p.setPen(QColor(255, 255, 255))
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, label)

        # 顶部提示
        p.setFont(QFont("Microsoft YaHei UI", 10))
        fm = p.fontMetrics()
        tip = self._hint + ("　拖拽框选，松手即确认 · Esc 取消"
                            if self.mode == "region" else "　Esc 取消")
        tw = fm.horizontalAdvance(tip) + 28
        bar = QRect((self.width() - tw) // 2, 18, tw, 34)
        p.fillRect(bar, QColor(20, 22, 28, 220))
        p.setPen(QColor(235, 238, 245))
        p.drawText(bar, Qt.AlignmentFlag.AlignCenter, tip)
        p.end()


def _run_picker(picker: "RegionPicker", signal_name: str, timeout_ms: int = 120000):
    """起嵌套事件循环等结果；万一没人回应，超时强行返回，绝不把程序挂死。"""
    from PySide6.QtCore import QEventLoop, QTimer

    loop = QEventLoop()
    box: dict = {"v": None}

    def _ok(value):
        box["v"] = value
        loop.quit()

    def _no():
        box["v"] = None
        loop.quit()

    getattr(picker, signal_name).connect(_ok)
    picker.cancelled.connect(_no)

    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(loop.quit)
    guard.start(timeout_ms)

    picker.showFullScreen()
    picker.raise_()
    picker.activateWindow()
    picker.setFocus()
    try:
        loop.exec()
    finally:
        guard.stop()
    try:
        if picker.isVisible():
            picker.close()
    except RuntimeError:
        pass
    return box["v"]


def pick_region(parent_hint: str = "") -> tuple[int, int, int, int] | None:
    """同步式调用：返回物理像素区域。"""
    p = RegionPicker("region", parent_hint)
    return _run_picker(p, "finished_rect")


def pick_point(parent_hint: str = "") -> tuple[int, int] | None:
    p = RegionPicker("point", parent_hint)
    return _run_picker(p, "finished_point")
