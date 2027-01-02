"""主界面。"""

from __future__ import annotations

import os
import time
import uuid

import cv2
import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QDoubleSpinBox, QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView,
    QInputDialog, QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QSpinBox, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from . import picker, vision, winapi
from .hook import GlobalMonitor
from .runner import Runner
from .steps import TYPE_LABEL, Script, Step

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATE_DIR = os.path.join(BASE_DIR, "templates")
SCRIPT_DIR = os.path.join(BASE_DIR, "scripts")
for _d in (TEMPLATE_DIR, SCRIPT_DIR):
    os.makedirs(_d, exist_ok=True)

VK_TO_NAME = {
    0x08: "backspace", 0x09: "tab", 0x0D: "enter", 0x1B: "esc", 0x20: "space",
    0x21: "pageup", 0x22: "pagedown", 0x23: "end", 0x24: "home",
    0x25: "left", 0x26: "up", 0x27: "right", 0x28: "down",
    0x2D: "insert", 0x2E: "delete",
}
_IGNORE_VK = set(range(0x10, 0x13)) | {0x14, 0x2C, 0x5B, 0x5C, 0x5D, 0x90, 0x91, 0x0A} \
    | set(range(0xA0, 0xA6)) | {0x77, 0x78, 0x79, 0x7B}

QSS = """
* { font-family: "Microsoft YaHei UI", "Segoe UI"; font-size: 13px; }
QMainWindow, QWidget#root, QDialog { background: #f4f5f8; }
QGroupBox {
    background: #ffffff; border: 1px solid #e4e7ee; border-radius: 10px;
    margin-top: 14px; padding: 10px 12px 12px 12px;
}
QGroupBox::title {
    subcontrol-origin: margin; left: 12px; padding: 0 4px;
    color: #5b6270; font-weight: 600;
}
QPushButton {
    background: #ffffff; border: 1px solid #d8dce6; border-radius: 7px;
    padding: 6px 14px; color: #2c313c;
}
QPushButton:hover { border-color: #3b6ef0; color: #3b6ef0; }
QPushButton:pressed { background: #eef2fe; }
QPushButton:disabled { color: #b3b8c4; border-color: #e6e9f0; background: #f7f8fa; }
QPushButton#primary {
    background: #3b6ef0; border: 1px solid #3b6ef0; color: #ffffff; font-weight: 600;
}
QPushButton#primary:hover { background: #4b7bf5; }
QPushButton#danger { color: #d8433a; border-color: #f0c9c5; }
QPushButton#danger:hover { background: #fdf1f0; border-color: #d8433a; }
QTableWidget {
    background: #ffffff; border: 1px solid #e4e7ee; border-radius: 8px;
    gridline-color: #eef0f5; selection-background-color: #e8f0ff;
    selection-color: #1b1f27;
}
QTableWidget::item { padding: 4px 6px; }
QHeaderView::section {
    background: #fafbfd; border: none; border-bottom: 1px solid #e4e7ee;
    padding: 7px 6px; color: #5b6270; font-weight: 600;
}
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {
    background: #ffffff; border: 1px solid #d8dce6; border-radius: 6px;
    padding: 4px 8px; min-height: 22px;
}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus { border-color: #3b6ef0; }
QComboBox::drop-down { border: none; width: 18px; }
QPlainTextEdit {
    background: #1e2229; color: #d6dbe5; border: 1px solid #2b3038;
    border-radius: 8px; font-family: "Cascadia Mono", "Consolas", monospace; font-size: 12px;
    padding: 6px;
}
QLabel#status { color: #7a8190; }
QLabel#title { font-size: 16px; font-weight: 700; color: #1b1f27; }
QLabel#sub { color: #7a8190; font-size: 12px; }
QCheckBox { color: #2c313c; spacing: 6px; }
"""


# ---------------------------------------------------------------- 小组件
class RangeEdit(QWidget):
    """两个数字框 + 波浪号，表示一个随机区间。"""

    def __init__(self, lo: float, hi: float, *, step_: float = 0.05,
                 maximum: float = 999.0, suffix: str = " s"):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.a = QDoubleSpinBox()
        self.b = QDoubleSpinBox()
        for w in (self.a, self.b):
            w.setRange(0, maximum)
            w.setDecimals(2)
            w.setSingleStep(step_)
            w.setSuffix(suffix)
            w.setMinimumWidth(88)
        self.a.setValue(lo)
        self.b.setValue(hi)
        lay.addWidget(self.a)
        lay.addWidget(QLabel("~"))
        lay.addWidget(self.b)
        lay.addStretch(1)

    def values(self) -> tuple[float, float]:
        a, b = self.a.value(), self.b.value()
        return (min(a, b), max(a, b))

    def set_values(self, lo: float, hi: float) -> None:
        self.a.setValue(lo)
        self.b.setValue(hi)


class RegionEdit(QWidget):
    """一块可框选的落点区域 + 离边缘距离（识图随机点、区域点击共用）。"""

    def __init__(self, region, margin: int, to_rel=None, *, hint: str = "框选可以随便点的区域"):
        super().__init__()
        self._to_rel = to_rel or (lambda pt: pt)
        self._hint = hint

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        r1 = QWidget()
        h1 = QHBoxLayout(r1); h1.setContentsMargins(0, 0, 0, 0); h1.setSpacing(4)
        self._spins: list[QSpinBox] = []
        for label, v in zip(("X", "Y", "宽", "高"), region or (0, 0, 0, 0)):
            sp = QSpinBox()
            sp.setRange(-20000, 40000)
            sp.setMinimumWidth(62)
            sp.setValue(int(v))
            h1.addWidget(QLabel(label))
            h1.addWidget(sp)
            self._spins.append(sp)
        b_pick = QPushButton("框选")
        b_pick.clicked.connect(self._pick)
        h1.addWidget(b_pick)
        lay.addWidget(r1)

        r2 = QWidget()
        h2 = QHBoxLayout(r2); h2.setContentsMargins(0, 0, 0, 0); h2.setSpacing(6)
        self._sp_mg = QSpinBox()
        self._sp_mg.setRange(0, 600)
        self._sp_mg.setValue(int(margin))
        self._sp_mg.setSuffix(" px")
        self._sp_mg.setMinimumWidth(80)
        b_all = QPushButton("整个窗口")
        b_all.clicked.connect(lambda: self.set_region((0, 0, 0, 0)))
        h2.addWidget(QLabel("离边缘"))
        h2.addWidget(self._sp_mg)
        h2.addWidget(b_all)
        tip = QLabel("宽高填 0 = 整个游戏窗口")
        tip.setObjectName("sub")
        h2.addWidget(tip)
        h2.addStretch(1)
        lay.addWidget(r2)

    def _pick(self):
        win = self.window()
        was_visible = win.isVisible()
        win.setVisible(False)
        QApplication.processEvents()
        time.sleep(0.12)
        try:
            region = picker.pick_region(self._hint)
        finally:
            win.setVisible(was_visible)
            win.raise_()
            win.activateWindow()
        if region:
            rel = self._to_rel((region[0], region[1]))
            self.set_region((rel[0], rel[1], region[2], region[3]))

    def set_region(self, r) -> None:
        for sp, v in zip(self._spins, r):
            sp.setValue(int(v))

    def value(self) -> tuple[tuple[int, int, int, int] | None, int]:
        rx, ry, rw, rh = (sp.value() for sp in self._spins)
        region = (rx, ry, rw, rh) if rw > 4 and rh > 4 else None
        return region, self._sp_mg.value()


class CandidateList(QWidget):
    """一个识图步骤可以挂多张候选标志，任一命中即算（跨玩法/胜利失败的变体）。"""

    def __init__(self, cands: list[dict], capture, default_thr: float = 0.86):
        super().__init__()
        self._cands = [dict(c) for c in cands]
        self._capture = capture
        self._thr = float(default_thr)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        self._rows = QWidget()
        self._rl = QVBoxLayout(self._rows)
        self._rl.setContentsMargins(0, 0, 0, 0)
        self._rl.setSpacing(4)
        lay.addWidget(self._rows)

        b_add = QPushButton("＋ 添加候选标志（框选）")
        b_add.clicked.connect(self._add)
        lay.addWidget(b_add, 0, Qt.AlignmentFlag.AlignLeft)

        self._rebuild()

    def _rebuild(self):
        while self._rl.count():
            it = self._rl.takeAt(0)
            w = it.widget()
            if w:
                w.deleteLater()
        for i, c in enumerate(self._cands):
            self._rl.addWidget(self._row(i, c))
        if not self._cands:
            lb = QLabel("还没有候选标志，至少加一张")
            lb.setObjectName("sub")
            self._rl.addWidget(lb)

    def _row(self, i: int, c: dict) -> QWidget:
        row = QWidget()
        h = QHBoxLayout(row)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(6)

        thumb = QLabel()
        thumb.setFixedSize(66, 42)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setStyleSheet("border:1px solid #d8dce6;border-radius:4px;")
        img = vision.load_template(os.path.join(TEMPLATE_DIR, c["file"]))
        if img is not None:
            thumb.setPixmap(picker.bgr_to_qpixmap(img).scaled(
                64, 40, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
        h.addWidget(thumb)

        reg = c.get("region")
        exists = os.path.isfile(os.path.join(TEMPLATE_DIR, c["file"]))
        lines = [os.path.basename(c["file"])]
        if reg:
            lines.append(f"{reg[2]}×{reg[3]} @({reg[0]},{reg[1]})")
        if not exists:
            lines.append("<span style='color:#c0392b'>图片文件缺失</span>")
        tag = QLabel("<br>".join(lines))
        tag.setTextFormat(Qt.TextFormat.RichText)
        tag.setToolTip("左边缩略图就是识别用的模板（前后台共用这一张）\n"
                       "点「改名」可以换成好认的名字，「重截」保持原名")
        tag.setMinimumWidth(150)
        h.addWidget(tag, 1)

        sp = QDoubleSpinBox()
        sp.setRange(0.50, 0.999)
        sp.setDecimals(3)
        sp.setSingleStep(0.01)
        sp.setMinimumWidth(80)
        sp.setValue(float(c.get("threshold", self._thr)))
        sp.valueChanged.connect(lambda v, i=i: self._set_thr(i, v))
        h.addWidget(sp)

        b_re = QPushButton("重截")
        b_re.setToolTip("保持这个名字，重新框一次")
        b_re.clicked.connect(lambda _=False, i=i: self._recapture(i))
        b_rn = QPushButton("改名")
        b_rn.setToolTip("给这张图标个好认的名字（比如 战斗结束-魂）")
        b_rn.clicked.connect(lambda _=False, i=i: self._rename(i))
        b_del = QPushButton("删")
        b_del.clicked.connect(lambda _=False, i=i: self._remove(i))
        h.addWidget(b_re)
        h.addWidget(b_rn)
        h.addWidget(b_del)
        return row

    def _add(self):
        got = self._capture(None)
        if not got:
            return
        self._cands.append({"file": got["file"],
                            "region": got["region"], "threshold": self._thr})
        self._rebuild()

    def _recapture(self, i: int):
        got = self._capture(self._cands[i]["file"])
        if not got:
            return
        self._cands[i].update({"file": got["file"], "region": got["region"]})
        self._rebuild()

    def _remove(self, i: int):
        self._cands.pop(i)
        self._rebuild()

    @staticmethod
    def _clean_name(name: str) -> str:
        bad = '<>:"/\\|?*'
        name = "".join(ch for ch in name if ch not in bad and ord(ch) >= 32).strip()
        if name.lower().endswith(".png"):
            name = name[:-4]
        return name.strip(" .")[:40]

    def _rename(self, i: int):
        cur = os.path.splitext(os.path.basename(self._cands[i]["file"]))[0]
        new, ok = QInputDialog.getText(self, "重命名标志图",
                                       "新名字（不用写 .png）：", text=cur)
        if not ok:
            return
        name = self._clean_name(new)
        if not name or name == cur:
            return
        fname = name + ".png"
        src = os.path.join(TEMPLATE_DIR, self._cands[i]["file"])
        dst = os.path.join(TEMPLATE_DIR, fname)
        others = {c.get("file") for j, c in enumerate(self._cands) if j != i}
        if fname in others or (os.path.exists(dst) and os.path.abspath(dst) != os.path.abspath(src)):
            QMessageBox.warning(self, "名字重复", f"已经有同名图片了：{fname}\n换个名字吧。")
            return
        try:
            if os.path.isfile(src):
                os.replace(src, dst)
        except OSError as e:
            QMessageBox.warning(self, "重命名失败", str(e))
            return
        self._cands[i]["file"] = fname
        self._rebuild()

    def _set_thr(self, i: int, v: float):
        self._cands[i]["threshold"] = float(v)

    def candidates(self) -> list[dict]:
        return [dict(c) for c in self._cands]


class StepDialog(QDialog):
    def __init__(self, step: Step, *, capture=None, to_rel=None,
                 on_test=None, on_peek=None, parent=None):
        super().__init__(parent)
        self.step = Step.from_dict(step.to_dict())
        self._capture = capture
        self._on_test = on_test
        self._on_peek = on_peek
        self._to_rel = to_rel or (lambda pt: pt)
        self.setWindowTitle(f"编辑步骤 · {TYPE_LABEL.get(self.step.type, self.step.type)}")
        self.setMinimumWidth(600 if self.step.type in ("image", "loop_start") else 480)

        root = QVBoxLayout(self)
        root.setSpacing(12)
        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(9)

        self._ed_desc = QLineEdit(self.step.desc)
        self._ed_desc.setPlaceholderText("备注，比如「主界面-战斗按钮」")

        if self.step.type == "click":
            self._form = form
            self._cb_cmode = QComboBox()
            self._cb_cmode.addItem("点一个坐标", "point")
            self._cb_cmode.addItem("在区域里随机点", "region")
            self._cb_cmode.setCurrentIndex(1 if self.step.click_mode == "region" else 0)
            self._cb_cmode.currentIndexChanged.connect(self._sync_click_ui)
            form.addRow("点击方式", self._cb_cmode)

            self._p_click_pt = QWidget()
            rl = QHBoxLayout(self._p_click_pt); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(6)
            self._sp_x = QSpinBox(); self._sp_x.setRange(-20000, 40000)
            self._sp_y = QSpinBox(); self._sp_y.setRange(-20000, 40000)
            self._sp_x.setMinimumWidth(74); self._sp_y.setMinimumWidth(74)
            self._sp_x.setValue(self.step.x); self._sp_y.setValue(self.step.y)
            rl.addWidget(QLabel("X")); rl.addWidget(self._sp_x)
            rl.addWidget(QLabel("Y")); rl.addWidget(self._sp_y)
            btn = QPushButton("重新取点")
            btn.clicked.connect(self._repick)
            rl.addWidget(btn); rl.addStretch(1)
            form.addRow("坐标", self._p_click_pt)

            self._p_click_rg = RegionEdit(self.step.target_region, self.step.margin,
                                          self._to_rel, hint="框选可以随便点的区域")
            form.addRow("区域", self._p_click_rg)

            self._sp_jit = QDoubleSpinBox()
            self._sp_jit.setRange(0, 30); self._sp_jit.setDecimals(1)
            self._sp_jit.setSuffix(" px"); self._sp_jit.setValue(self.step.jitter)
            form.addRow("落点抖动", self._sp_jit)

            self._cb_btn = QComboBox()
            for k, v in (("left", "左键"), ("right", "右键"), ("middle", "中键")):
                self._cb_btn.addItem(v, k)
            idx = self._cb_btn.findData(self.step.button)
            self._cb_btn.setCurrentIndex(max(0, idx))
            form.addRow("按键", self._cb_btn)
            self._sync_click_ui()

        elif self.step.type == "image":
            self._form = form
            self._cand_list = CandidateList(self.step.candidate_list(), self._capture or (lambda k: None),
                                            default_thr=self.step.threshold)
            form.addRow("标志图", self._cand_list)

            test_row = QWidget()
            tl = QHBoxLayout(test_row)
            tl.setContentsMargins(0, 0, 0, 0)
            tl.setSpacing(6)
            b_test = QPushButton("测试识别")
            b_test.setToolTip("按当前前后台设置，测一遍这张图现在能不能认到（只在这里测，主界面不再放按钮）")
            b_test.clicked.connect(self._do_test)
            b_peek = QPushButton("看后台画面")
            b_peek.setToolTip("看一眼后台模式抓到的窗口渲染内容，确认遮挡时是不是游戏画面")
            b_peek.clicked.connect(lambda: self._on_peek and self._on_peek(self))
            tl.addWidget(b_test)
            tl.addWidget(b_peek)
            tl.addStretch(1)
            form.addRow("", test_row)

            self._sp_to = QDoubleSpinBox()
            self._sp_to.setRange(0.3, 600.0); self._sp_to.setDecimals(1)
            self._sp_to.setSuffix(" s"); self._sp_to.setValue(self.step.timeout)
            self._sp_to.setToolTip("一直等到这个时间还没认到才算失败。战斗长度不固定时给足，比如 60 秒")
            form.addRow("最长等待", self._sp_to)

            # ---- 识别到之后：点不点、点哪儿 ----
            self._cb_act = QComboBox()
            self._cb_act.addItem("点击", "click")
            self._cb_act.addItem("只检测，不点击", "check")
            self._cb_act.setCurrentIndex(0 if self.step.action == "click" else 1)
            self._cb_act.currentIndexChanged.connect(self._sync_target_ui)
            form.addRow("识别到之后", self._cb_act)

            self._cb_target = QComboBox()
            self._cb_target.addItem("点图片所在位置", "match")
            self._cb_target.addItem("点固定坐标", "point")
            self._cb_target.addItem("在区域里随机点", "random")
            idx = self._cb_target.findData(self.step.target)
            self._cb_target.setCurrentIndex(max(0, idx))
            self._cb_target.currentIndexChanged.connect(self._sync_target_ui)
            form.addRow("点击位置", self._cb_target)

            box = QWidget()
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(6)

            # (a) 点图上：相对图片中心的偏移
            self._p_match = QWidget()
            ml = QHBoxLayout(self._p_match); ml.setContentsMargins(0, 0, 0, 0); ml.setSpacing(6)
            self._sp_ox, self._sp_oy = QSpinBox(), QSpinBox()
            for w_ in (self._sp_ox, self._sp_oy):
                w_.setRange(-2000, 2000); w_.setMinimumWidth(74)
            self._sp_ox.setValue(self.step.offset[0]); self._sp_oy.setValue(self.step.offset[1])
            ml.addWidget(QLabel("X")); ml.addWidget(self._sp_ox)
            ml.addWidget(QLabel("Y")); ml.addWidget(self._sp_oy)
            tip1 = QLabel("相对图片中心")
            tip1.setObjectName("sub")
            ml.addWidget(tip1); ml.addStretch(1)
            bl.addWidget(self._p_match)

            # (b) 点固定坐标
            self._p_point = QWidget()
            pl = QHBoxLayout(self._p_point); pl.setContentsMargins(0, 0, 0, 0); pl.setSpacing(6)
            self._sp_px, self._sp_py = QSpinBox(), QSpinBox()
            for w_ in (self._sp_px, self._sp_py):
                w_.setRange(-20000, 40000); w_.setMinimumWidth(74)
            self._sp_px.setValue(self.step.click_x); self._sp_py.setValue(self.step.click_y)
            b_pt = QPushButton("取点")
            b_pt.clicked.connect(self._pick_click_point)
            pl.addWidget(QLabel("X")); pl.addWidget(self._sp_px)
            pl.addWidget(QLabel("Y")); pl.addWidget(self._sp_py)
            pl.addWidget(b_pt); pl.addStretch(1)
            bl.addWidget(self._p_point)

            # (c) 区域内随机点
            self._p_rand = RegionEdit(self.step.target_region, self.step.margin,
                                      self._to_rel, hint="框选可以随便点的区域")
            bl.addWidget(self._p_rand)

            form.addRow("", box)
            self._target_box = box
            self._sync_target_ui()

            self._cb_fail = QComboBox()
            self._cb_fail.addItem("重试几次再跳过（推荐）", "retry")
            self._cb_fail.addItem("直接停下，等我处理", "abort")
            self._cb_fail.addItem("跳过，不重试", "skip")
            act = {"retry": 0, "abort": 1, "skip": 2}.get(self.step.on_fail, 0)
            self._cb_fail.setCurrentIndex(act)
            self._cb_fail.currentIndexChanged.connect(self._sync_fail_ui)
            form.addRow("超时后", self._cb_fail)

            self._sp_retries = QSpinBox()
            self._sp_retries.setRange(0, 10)
            self._sp_retries.setSuffix(" 次")
            self._sp_retries.setValue(max(0, int(self.step.retries)))
            form.addRow("重试次数", self._sp_retries)

            self._cb_prev = QCheckBox("还不行就退回上一个识图，命中后从那儿接着跑")
            self._cb_prev.setToolTip("重试都失败时，回去重跑前面最近的识图步骤（通常是\"点进某个界面\"那步）；\n"
                                     "它一命中，就从它后面那一步接着往下跑（中间的等待/点击/识图都会再走一遍），\n"
                                     "而不是直接跳到失败的那步。最多退回 3 次，还不行就跳过这一步")
            self._cb_prev.setChecked(bool(self.step.retry_prev))
            form.addRow("", self._cb_prev)
            self._sync_fail_ui()

            self._ed_scales = QLineEdit(self.step.scales)
            self._ed_scales.setToolTip("多尺度匹配的缩放比例，逗号分隔。窗口被拉伸过时很有用。")
            form.addRow("缩放比例", self._ed_scales)

        elif self.step.type == "drag":
            self._form = form
            row1 = QWidget(); h1 = QHBoxLayout(row1); h1.setContentsMargins(0, 0, 0, 0); h1.setSpacing(6)
            self._sp_dx1, self._sp_dy1 = QSpinBox(), QSpinBox()
            for w_ in (self._sp_dx1, self._sp_dy1):
                w_.setRange(-20000, 40000); w_.setMinimumWidth(74)
            self._sp_dx1.setValue(self.step.x); self._sp_dy1.setValue(self.step.y)
            b1 = QPushButton("取起点")
            b1.clicked.connect(lambda: self._repick_drag(True))
            h1.addWidget(QLabel("X")); h1.addWidget(self._sp_dx1)
            h1.addWidget(QLabel("Y")); h1.addWidget(self._sp_dy1)
            h1.addWidget(b1); h1.addStretch(1)
            form.addRow("起点", row1)

            row2 = QWidget(); h2 = QHBoxLayout(row2); h2.setContentsMargins(0, 0, 0, 0); h2.setSpacing(6)
            self._sp_dx2, self._sp_dy2 = QSpinBox(), QSpinBox()
            for w_ in (self._sp_dx2, self._sp_dy2):
                w_.setRange(-20000, 40000); w_.setMinimumWidth(74)
            self._sp_dx2.setValue(self.step.x2); self._sp_dy2.setValue(self.step.y2)
            b2 = QPushButton("取终点")
            b2.clicked.connect(lambda: self._repick_drag(False))
            h2.addWidget(QLabel("X")); h2.addWidget(self._sp_dx2)
            h2.addWidget(QLabel("Y")); h2.addWidget(self._sp_dy2)
            h2.addWidget(b2); h2.addStretch(1)
            form.addRow("终点", row2)

            self._rg_drag = RangeEdit(*self.step.duration, step_=0.05, maximum=10)
            form.addRow("拖动耗时", self._rg_drag)
            tip = QLabel("按住 → 沿弧线滑过去 → 松手；用于探索副本横向翻页")
            tip.setObjectName("sub")
            form.addRow("", tip)

        elif self.step.type == "wait":
            self._rg_wait = RangeEdit(*self.step.duration, step_=0.1, maximum=3600)
            form.addRow("等待时长", self._rg_wait)

        elif self.step.type == "key":
            self._ed_key = QLineEdit(self.step.key)
            self._ed_key.setPlaceholderText("如 space / enter / esc / a")
            self._sp_times = QSpinBox()
            self._sp_times.setRange(1, 99); self._sp_times.setValue(self.step.times)
            row = QWidget(); rl = QHBoxLayout(row); rl.setContentsMargins(0, 0, 0, 0); rl.setSpacing(6)
            rl.addWidget(self._ed_key, 1); rl.addWidget(QLabel("×")); rl.addWidget(self._sp_times)
            form.addRow("按键", row)

        elif self.step.type == "loop_start":
            self._form = form
            self._sp_loop_count = QSpinBox()
            self._sp_loop_count.setRange(0, 99999)
            self._sp_loop_count.setSuffix(" 次")
            self._sp_loop_count.setSpecialValueText("不限（等结束标志出现）")
            self._sp_loop_count.setValue(max(0, int(self.step.loop_count)))
            form.addRow("最多循环", self._sp_loop_count)

            self._rg_loop = RangeEdit(*self.step.loop_interval, step_=0.1, maximum=3600)
            self._rg_loop.setToolTip("从上一轮开始计时的最短周期；一轮动作本身更久时就不再额外等。\n"
                                     "想让节奏更稳，可以把循环体内步骤的「之后等待」调小一点。")
            form.addRow("每轮间隔", self._rg_loop)

            self._cand_list = CandidateList(self.step.candidate_list(),
                                            self._capture or (lambda k: None),
                                            default_thr=self.step.threshold)
            form.addRow("结束标志", self._cand_list)

            frow = QWidget()
            fl = QHBoxLayout(frow); fl.setContentsMargins(0, 0, 0, 0); fl.setSpacing(6)
            b_ft = QPushButton("测试识别")
            b_ft.setToolTip("测一下这张结束标志图现在能不能认到")
            b_ft.clicked.connect(self._do_test_flag)
            fl.addWidget(b_ft)
            tipf = QLabel("每轮结束时检查一次，认到就退出循环；可以留空（只按次数）")
            tipf.setObjectName("sub")
            fl.addWidget(tipf); fl.addStretch(1)
            form.addRow("", frow)

        elif self.step.type == "loop_end":
            self._form = form
            tip = QLabel("这是循环的结束标记，没有可调参数。\n"
                         "循环次数、每轮间隔、结束标志，请编辑它上面配对的「循环开始」。")
            tip.setObjectName("sub")
            form.addRow("说明", tip)

        self._rg_delay = RangeEdit(*self.step.delay, step_=0.05, maximum=120)
        form.addRow("之后等待", self._rg_delay)
        form.addRow("备注", self._ed_desc)
        if self.step.type in ("loop_start", "loop_end"):
            self._set_row_visible(self._rg_delay, False)   # 循环的节奏由「每轮间隔」管

        root.addLayout(form)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("确定")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        root.addWidget(bb)

    # ---------------- 内部
    def _do_test(self):
        if not self._on_test:
            return
        tmp = Step.from_dict(self.step.to_dict())
        tmp.set_candidates(self._cand_list.candidates())
        tmp.timeout = self._sp_to.value()
        tmp.scales = self._ed_scales.text().strip() or "1.0"
        tmp.action = self._cb_act.currentData() or "click"
        tmp.target = self._cb_target.currentData() or "match"
        tmp.click_x, tmp.click_y = self._sp_px.value(), self._sp_py.value()
        tmp.target_region, tmp.margin = self._p_rand.value()
        self._on_test(tmp, self)

    def _do_test_flag(self):
        """测「结束标志」能不能认到：当成一个只检测不点击的识图步骤交给主窗口。"""
        if not self._on_test:
            return
        tmp = Step(type="image", action="check", target="match",
                   threshold=self.step.threshold, timeout=1.0, scales=self.step.scales)
        tmp.set_candidates(self._cand_list.candidates())
        if not tmp.candidate_list():
            QMessageBox.information(self, "没有结束标志", "先点「＋ 添加候选标志」框一张，再测试。")
            return
        self._on_test(tmp, self)

    def _sync_fail_ui(self, *_):
        retry = self._cb_fail.currentData() == "retry"
        if hasattr(self, "_sp_retries"):
            self._set_row_visible(self._sp_retries, retry)
        if hasattr(self, "_cb_prev"):
            self._set_row_visible(self._cb_prev, retry)

    def _hide_while(self, fn):
        self.setVisible(False)
        QApplication.processEvents()
        time.sleep(0.1)
        try:
            return fn()
        finally:
            self.setVisible(True)
            self.raise_()
            self.activateWindow()

    def _repick_drag(self, is_start: bool):
        who = "起点" if is_start else "终点"
        pt = self._hide_while(lambda: picker.pick_point(f"点一下拖拽的【{who}】（Esc 取消）"))
        if not pt:
            return
        rel = self._to_rel(pt)
        if is_start:
            self._sp_dx1.setValue(rel[0]); self._sp_dy1.setValue(rel[1])
        else:
            self._sp_dx2.setValue(rel[0]); self._sp_dy2.setValue(rel[1])

    def _repick(self):
        self.setVisible(False)
        QApplication.processEvents()
        time.sleep(0.1)
        try:
            pt = picker.pick_point("点击目标位置（Esc 取消）")
        finally:
            self.setVisible(True)
            self.raise_()
            self.activateWindow()
        if pt:
            rel = self._to_rel(pt)
            self._sp_x.setValue(rel[0])
            self._sp_y.setValue(rel[1])

    def _pick_click_point(self):
        self.setVisible(False)
        QApplication.processEvents()
        time.sleep(0.1)
        try:
            pt = picker.pick_point("点击要落到的位置（Esc 取消）")
        finally:
            self.setVisible(True)
            self.raise_()
            self.activateWindow()
        if pt:
            rel = self._to_rel(pt)
            self._sp_px.setValue(rel[0])
            self._sp_py.setValue(rel[1])

    # ---------------- 识别后点哪里：界面联动
    def _set_row_visible(self, widget, visible: bool):
        try:
            self._form.setRowVisible(widget, visible)
        except Exception:  # noqa: BLE001
            widget.setVisible(visible)

    def _sync_click_ui(self, *_):
        if not hasattr(self, "_p_click_pt"):
            return
        is_region = self._cb_cmode.currentData() == "region"
        self._set_row_visible(self._p_click_pt, not is_region)
        self._set_row_visible(self._p_click_rg, is_region)
        self._p_click_pt.setVisible(not is_region)
        self._p_click_rg.setVisible(is_region)

    def _sync_target_ui(self, *_):
        if not hasattr(self, "_target_box"):
            return
        is_click = self._cb_act.currentData() == "click"
        self._set_row_visible(self._cb_target, is_click)
        self._set_row_visible(self._target_box, is_click)
        tgt = self._cb_target.currentData()
        self._p_match.setVisible(is_click and tgt == "match")
        self._p_point.setVisible(is_click and tgt == "point")
        self._p_rand.setVisible(is_click and tgt == "random")

    def _accept(self):
        s = self.step
        s.desc = self._ed_desc.text().strip()
        s.delay = self._rg_delay.values()
        if s.type == "click":
            s.click_mode = self._cb_cmode.currentData() or "point"
            s.x, s.y = self._sp_x.value(), self._sp_y.value()
            s.jitter = self._sp_jit.value()
            s.button = self._cb_btn.currentData()
            s.target_region, s.margin = self._p_click_rg.value()
        elif s.type == "image":
            s.set_candidates(self._cand_list.candidates())
            if not s.candidate_list():
                QMessageBox.warning(self, "缺标志图",
                                    "识图步骤至少要有 1 张标志图。\n点「＋ 添加候选标志」框一张再确定。")
                return
            s.timeout = self._sp_to.value()
            s.offset = (self._sp_ox.value(), self._sp_oy.value())
            s.action = self._cb_act.currentData() or "click"
            s.target = self._cb_target.currentData() or "match"
            s.click_x, s.click_y = self._sp_px.value(), self._sp_py.value()
            s.target_region, s.margin = self._p_rand.value()
            s.on_fail = self._cb_fail.currentData() or "retry"
            s.retries = self._sp_retries.value()
            s.retry_prev = self._cb_prev.isChecked()
            s.scales = self._ed_scales.text().strip() or "1.0"
        elif s.type == "drag":
            s.x, s.y = self._sp_dx1.value(), self._sp_dy1.value()
            s.x2, s.y2 = self._sp_dx2.value(), self._sp_dy2.value()
            s.duration = self._rg_drag.values()
        elif s.type == "wait":
            s.duration = self._rg_wait.values()
        elif s.type == "key":
            s.key = self._ed_key.text().strip() or "space"
            s.times = self._sp_times.value()
        elif s.type == "loop_start":
            s.loop_count = self._sp_loop_count.value()
            s.loop_interval = self._rg_loop.values()
            s.set_candidates(self._cand_list.candidates())
            if s.loop_count == 0 and not s.candidate_list():
                QMessageBox.warning(self, "循环没有结束条件",
                                    "把「最多循环」设成大于 0，或者给「结束标志」加一张图。\n"
                                    "不然这个循环不会停。")
                return
        self.accept()


# ---------------------------------------------------------------- 主窗口
class MainWindow(QMainWindow):
    sig_hotkey = Signal(str, str)
    sig_mouse = Signal(int, int, str)
    sig_key = Signal(int)
    sig_log = Signal(str)
    sig_step = Signal(int)
    sig_done = Signal(str)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("阴阳师点击助手")
        self.resize(1120, 740)

        self.script = Script()
        self.script_path: str | None = None
        self._runner: Runner | None = None
        self._recording = False
        self._last_stamp = 0.0
        self._last_key = (0, 0.0)
        self._current_row = -1
        self._win: winapi.WindowInfo | None = None
        self._step_dialogs: list[StepDialog] = []

        self._build_ui()
        self._apply_qss()

        self.monitor = GlobalMonitor(
            on_hotkey=lambda n, l: self.sig_hotkey.emit(n, l),
            on_mouse_down=lambda x, y, b: self.sig_mouse.emit(x, y, b),
            on_key_down=lambda vk: self.sig_key.emit(vk),
        )
        self.sig_hotkey.connect(self._on_hotkey)
        self.sig_mouse.connect(self._on_rec_mouse)
        self.sig_key.connect(self._on_rec_key)
        self.sig_log.connect(self._log)
        self.sig_step.connect(self._mark_running)
        self.sig_done.connect(self._on_done)
        self.monitor.start()

        self.refresh_windows()
        self._log("就绪。F8 录制 / F9 运行 / F10 停止 / F12 紧急停止")
        if not self.monitor.hook_ok:
            self._log(f"警告：键鼠监听安装失败（错误码 {self.monitor.hook_error}），录制功能不可用，"
                      f"识图/回放仍可正常使用。")
        if not all(self.monitor.hotkey_ok.values()):
            missing = [k for k, v in self.monitor.hotkey_ok.items() if not v]
            self._log(f"提示：热键 {', '.join(missing)} 被其他程序占用，请用界面按钮操作。")

    # ------------------------------------------------------------ 界面
    def _build_ui(self):
        root = QWidget(); root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(14, 12, 14, 12)
        outer.setSpacing(10)

        # 顶部
        head = QHBoxLayout()
        head.setSpacing(8)
        title_box = QVBoxLayout(); title_box.setSpacing(0)
        t = QLabel("阴阳师点击助手"); t.setObjectName("title")
        s = QLabel("录制点击 · 识图点击 · 拟人操作"); s.setObjectName("sub")
        title_box.addWidget(t); title_box.addWidget(s)
        head.addLayout(title_box)
        head.addStretch(1)

        head.addWidget(QLabel("游戏窗口"))
        self.win_combo = QComboBox()
        self.win_combo.setMinimumWidth(280)
        self.win_combo.currentIndexChanged.connect(self._on_window_changed)
        head.addWidget(self.win_combo)
        self.btn_refresh_win = QPushButton("刷新")
        self.btn_refresh_win.clicked.connect(self.refresh_windows)
        head.addWidget(self.btn_refresh_win)
        self.btn_elevate = QPushButton("以管理员身份重启")
        self.btn_elevate.setObjectName("danger")
        self.btn_elevate.setVisible(False)
        self.btn_elevate.setToolTip("游戏是管理员权限运行时，本程序也必须提权，否则点击会被系统丢弃")
        self.btn_elevate.clicked.connect(self.relaunch_as_admin)
        head.addWidget(self.btn_elevate)
        outer.addLayout(head)

        # 操作条
        bar = QHBoxLayout(); bar.setSpacing(8)
        self.btn_record = QPushButton("● 开始录制  F8")
        self.btn_record.setObjectName("primary")
        self.btn_record.clicked.connect(self.toggle_record)
        self.btn_run = QPushButton("▶ 运行  F9")
        self.btn_run.setObjectName("primary")
        self.btn_run.clicked.connect(self.run_script)
        self.btn_stop = QPushButton("■ 停止  F10")
        self.btn_stop.setObjectName("danger")
        self.btn_stop.setEnabled(False)
        self.btn_stop.clicked.connect(self.stop_all)
        bar.addWidget(self.btn_record)
        bar.addWidget(self.btn_run)
        bar.addWidget(self.btn_stop)
        bar.addSpacing(18)
        self.btn_add_click = QPushButton("＋ 点击")
        self.btn_add_click.setToolTip("单点、区域内随机点都在编辑框里选")
        self.btn_add_click.clicked.connect(self.add_click_step)
        self.btn_add_image = QPushButton("＋ 识图")
        self.btn_add_image.setToolTip("认图之后点图上、点固定坐标、还是区域内随机，都在编辑框里选")
        self.btn_add_image.clicked.connect(self.add_image_step)
        self.btn_add_drag = QPushButton("＋ 拖拽")
        self.btn_add_drag.setToolTip("依次点起点和终点，按住拖动（探索副本横向翻页）")
        self.btn_add_drag.clicked.connect(self.add_drag_step)
        self.btn_add_wait = QPushButton("＋ 等待")
        self.btn_add_wait.clicked.connect(lambda: self._add_simple("wait"))
        self.btn_add_key = QPushButton("＋ 按键")
        self.btn_add_key.clicked.connect(lambda: self._add_simple("key"))
        self.btn_add_loop = QPushButton("＋ 循环")
        self.btn_add_loop.setToolTip("把选中的步骤包进循环里；没选中就插一个空循环。\n"
                                     "可设「最多几次 + 每轮间隔」，或加一张结束标志图：出现就退出循环")
        self.btn_add_loop.clicked.connect(self.add_loop_step)
        for b in (self.btn_add_click, self.btn_add_image, self.btn_add_drag,
                  self.btn_add_wait, self.btn_add_key, self.btn_add_loop):
            bar.addWidget(b)
        bar.addStretch(1)
        outer.addLayout(bar)

        # 主体
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        outer.addWidget(split, 1)

        # 左：步骤表
        left = QWidget(); lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0); lv.setSpacing(8)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["#", "类型", "内容", "之后等待", "备注"])
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        hh = self.table.horizontalHeader()
        hh.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 44)
        hh.setSectionResizeMode(1, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(1, 86)
        hh.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hh.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(3, 108)
        hh.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        self.table.doubleClicked.connect(lambda *_: self.edit_selected())
        lv.addWidget(self.table, 1)

        tools = QHBoxLayout(); tools.setSpacing(6)
        for text, fn in (("编辑", self.edit_selected), ("删除", self.delete_selected),
                         ("上移", lambda: self.move_selected(-1)), ("下移", lambda: self.move_selected(1)),
                         ("清空", self.clear_steps)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            tools.addWidget(b)
        tools.addStretch(1)
        self.lb_count = QLabel("0 步")
        self.lb_count.setObjectName("status")
        tools.addWidget(self.lb_count)
        lv.addLayout(tools)
        split.addWidget(left)

        # 右：设置 + 日志
        right = QWidget(); rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0); rv.setSpacing(10)
        right.setMinimumWidth(340); right.setMaximumWidth(420)

        gb = QGroupBox("运行设置")
        g = QFormLayout(gb)
        g.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        g.setVerticalSpacing(8)
        self.sp_loops = QSpinBox(); self.sp_loops.setRange(1, 9999); self.sp_loops.setValue(1)
        self.sp_loops.setSuffix(" 轮")
        g.addRow("循环", self.sp_loops)
        self.rg_loop = RangeEdit(5, 15, step_=0.5, maximum=3600)
        g.addRow("轮次间隔", self.rg_loop)
        self.sp_thr = QDoubleSpinBox()
        self.sp_thr.setRange(0.5, 0.999); self.sp_thr.setDecimals(3)
        self.sp_thr.setSingleStep(0.01); self.sp_thr.setValue(0.86)
        g.addRow("默认阈值", self.sp_thr)
        self.cb_activate = QCheckBox("运行时自动切到游戏窗口")
        self.cb_activate.setChecked(True)
        g.addRow("", self.cb_activate)
        self.cb_bg = QCheckBox("后台模式（不抢鼠标）")
        self.cb_bg.setToolTip("用窗口消息点击、用窗口渲染截图：真实鼠标不动、窗口被挡住也能跑。\n"
                              "要求：必须绑定窗口，且本程序权限不低于游戏（一般都要管理员）。\n"
                              "最小化不行，只能被别的窗口挡住。")
        g.addRow("", self.cb_bg)
        self.cb_guard = QCheckBox("我自己动鼠标就立刻停")
        self.cb_guard.setChecked(True)
        g.addRow("", self.cb_guard)
        self.cb_bg.toggled.connect(self._on_bg_toggled)
        rv.addWidget(gb)

        gb2 = QGroupBox("文件")
        v2 = QVBoxLayout(gb2); v2.setSpacing(6)
        rowf = QHBoxLayout(); rowf.setSpacing(6)
        for text, fn in (("打开", self.open_script), ("保存", self.save_script), ("另存为", self.save_script_as)):
            b = QPushButton(text); b.clicked.connect(fn); rowf.addWidget(b)
        v2.addLayout(rowf)
        self.cb_coord = QLabel("坐标：窗口相对")
        self.cb_coord.setObjectName("status")
        v2.addWidget(self.cb_coord)
        rv.addWidget(gb2)

        rv.addWidget(QLabel("运行日志"))
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(3000)
        rv.addWidget(self.log, 1)
        split.addWidget(right)
        split.setStretchFactor(0, 1)
        split.setSizes([700, 380])

        self.statusBar().showMessage("未绑定窗口")
        self.statusBar().setStyleSheet("color:#7a8190;")

    def _apply_qss(self):
        self.setStyleSheet(QSS)

    # ------------------------------------------------------------ 窗口
    def refresh_windows(self):
        cur = self.win_combo.currentData() or self.script.window_title
        self.win_combo.blockSignals(True)
        self.win_combo.clear()
        self.win_combo.addItem("（不绑定窗口，用屏幕坐标）", "")
        for w in winapi.list_windows():
            self.win_combo.addItem(str(w), w.title)
        idx = self.win_combo.findData(cur) if cur else 0
        self.win_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.win_combo.blockSignals(False)
        self._on_window_changed()

    def _on_window_changed(self, *_):
        title = self.win_combo.currentData() or ""
        self.script.window_title = title
        self.script.coord_mode = "window" if title else "screen"
        self._win = winapi.find_window(title) if title else None
        if self._win:
            self.statusBar().showMessage(f"已绑定：{self._win.title}  客户区 {self._win.rect[2]}×{self._win.rect[3]}")
            self.cb_coord.setText("坐标：相对窗口客户区")
        else:
            self.statusBar().showMessage("未绑定窗口（使用屏幕绝对坐标）")
            self.cb_coord.setText("坐标：屏幕绝对")
            if self.cb_bg.isChecked():
                self.cb_bg.setChecked(False)
                self._log("取消绑定窗口 → 后台模式已自动关闭（它必须先绑定窗口）")
        self._check_elevation()

    # ------------------------------------------------------------ 权限
    def _on_bg_toggled(self, on: bool):
        if on and not self.script.window_title:
            QMessageBox.information(
                self, "后台模式需要绑定窗口",
                "后台模式用「窗口消息」点击、「窗口渲染」识别，两者都要有窗口句柄。\n"
                "请先在右上角选好游戏窗口。")
            self.cb_bg.setChecked(False)
            return
        self.script.bg_mode = bool(on)
        self.cb_activate.setEnabled(not on)
        if on:
            self.cb_activate.setChecked(False)
            self._log("已开启后台模式：不移动真实鼠标、不抢焦点，窗口被挡住也能跑（最小化不行）")
            if not winapi.self_elevated():
                self._log("  提示：本程序未提权，若游戏是管理员运行，消息会被系统丢掉。")
        else:
            self._log("已切回前台模式：会用真实鼠标在游戏窗口内点击")

    def _check_elevation(self, notify: bool = True) -> bool:
        """游戏提权而本程序没提权时，SendInput 会被 UIPI 静默丢弃——这是"点不动"最常见的原因。"""
        bad = False
        if self._win is not None:
            target = winapi.pid_elevated(self._win.pid)
            if target and not winapi.self_elevated():
                bad = True
        self.btn_elevate.setVisible(bad)
        if bad:
            self.statusBar().showMessage("⚠ 游戏以管理员身份运行，本助手没有：模拟点击会被系统丢弃")
            if notify:
                self._log("⚠ 检测到游戏是管理员权限，本助手是普通权限 → 点击会被 Windows 直接丢弃（光标会动、游戏没反应）。")
                self._log("   点右上角「以管理员身份重启」，或在下一步运行时会提示。")
        return not bad

    def relaunch_as_admin(self):
        if QMessageBox.question(
                self, "以管理员身份重启",
                "将关闭当前窗口并以管理员权限重新启动（会弹 UAC 确认）。\n未保存的步骤会丢失，建议先保存。要继续吗？"
        ) != QMessageBox.StandardButton.Yes:
            return
        self._elevate_and_quit()

    def _elevate_and_quit(self) -> bool:
        self.stop_all()
        if winapi.relaunch_elevated():
            try:
                self.monitor.stop()
            except Exception:  # noqa: BLE001
                pass
            QApplication.quit()
            return True
        QMessageBox.warning(self, "启动失败", "提权被取消或失败。请手动右键 启动.bat → 以管理员身份运行。")
        return False

    def _origin(self) -> tuple[int, int]:
        if self.script.coord_mode == "window":
            if self._win is None:
                self._win = winapi.find_window(self.script.window_title)
            if self._win:
                self._win = winapi.WindowInfo(self._win.hwnd, self._win.title, self._win.class_name,
                                              self._win.pid, winapi.client_rect(self._win.hwnd))
                return (self._win.rect[0], self._win.rect[1])
        return (0, 0)

    def _to_rel(self, pt: tuple[int, int]) -> tuple[int, int]:
        ox, oy = self._origin()
        return (pt[0] - ox, pt[1] - oy)

    def _to_abs(self, x: int, y: int) -> tuple[int, int]:
        ox, oy = self._origin()
        return (x + ox, y + oy)

    def _abs_region(self, region: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        ox, oy = self._origin()
        return (region[0] + ox, region[1] + oy, region[2], region[3])

    # ------------------------------------------------------------ 步骤表
    def _refresh_table(self, keep_row: int | None = None):
        row = self.table.currentRow() if keep_row is None else keep_row
        self.table.setRowCount(len(self.script.steps))
        depth = 0
        for i, st in enumerate(self.script.steps):
            if st.type == "loop_end":
                depth = max(0, depth - 1)
            cur_depth = depth
            if st.type == "loop_start":
                depth += 1
            # 循环体内的步骤缩进显示，一眼能看出在循环里
            content = ("　" * cur_depth) + st.summary()
            is_loop = st.type in ("loop_start", "loop_end")
            vals = [str(i + 1), TYPE_LABEL.get(st.type, st.type), content,
                    "—" if is_loop else st.delay_text(), st.desc]
            tint = QColor("#fdf3e0") if is_loop else None
            for c, v in enumerate(vals):
                item = QTableWidgetItem(v)
                if c == 2:
                    item.setToolTip(content.strip())
                if c == 0:
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    item.setForeground(QColor("#9aa1ad"))
                if c == 1:
                    item.setForeground(QColor({"click": "#3b6ef0", "image": "#0f9d76",
                                               "wait": "#8a8f9a", "key": "#a35bd0",
                                               "drag": "#2c8a8a", "loop_start": "#c26a00",
                                               "loop_end": "#c26a00"}.get(st.type, "#333")))
                if tint is not None:
                    item.setBackground(QBrush(tint))
                self.table.setItem(i, c, item)
        self.lb_count.setText(f"{len(self.script.steps)} 步")
        if 0 <= row < self.table.rowCount():
            self.table.selectRow(row)

    def _sel(self) -> Step | None:
        r = self.table.currentRow()
        if 0 <= r < len(self.script.steps):
            return self.script.steps[r]
        return None

    def add_click_step(self):
        st = Step(type="click", click_mode="point", delay=(0.3, 0.8))

        def _apply(new: Step):
            self.script.steps.append(new)
            self._refresh_table(len(self.script.steps) - 1)
            self._log(f"已添加点击：{new.summary()}")

        self._open_step_dialog(st, _apply)

    def add_image_step(self):
        st = Step(type="image", timeout=30.0, target="match", action="click",
                  threshold=self.sp_thr.value())

        def _apply(new: Step):
            self.script.steps.append(new)
            self._refresh_table(len(self.script.steps) - 1)
            names = [os.path.basename(c["file"]) for c in new.candidate_list()]
            self._log(f"已添加识图步骤：{' / '.join(names)}")

        self._open_step_dialog(st, _apply)

    def add_drag_step(self):
        p1 = self._hidden_call(lambda: picker.pick_point("点一下拖拽的【起点】（Esc 取消）"))
        if not p1:
            return
        p2 = self._hidden_call(lambda: picker.pick_point("点一下拖拽的【终点】（Esc 取消）"))
        if not p2:
            return
        r1, r2 = self._to_rel(p1), self._to_rel(p2)
        st = Step(type="drag", x=r1[0], y=r1[1], x2=r2[0], y2=r2[1],
                  duration=(0.30, 0.50), delay=(0.6, 1.2))
        self.script.steps.append(st)
        self._refresh_table(len(self.script.steps) - 1)
        self._log(f"已添加拖拽 ({r1[0]},{r1[1]}) → ({r2[0]},{r2[1]})")

    # ------------------------------------------------------------ 循环
    @staticmethod
    def _matching_end(steps: list[Step], start: int) -> int | None:
        """与 start 处「循环开始」配对的「循环结束」下标。"""
        depth = 0
        for k in range(start, len(steps)):
            if steps[k].type == "loop_start":
                depth += 1
            elif steps[k].type == "loop_end":
                depth -= 1
                if depth == 0:
                    return k
        return None

    @staticmethod
    def _matching_start(steps: list[Step], end: int) -> int | None:
        depth = 0
        for k in range(end, -1, -1):
            if steps[k].type == "loop_end":
                depth += 1
            elif steps[k].type == "loop_start":
                depth -= 1
                if depth == 0:
                    return k
        return None

    @staticmethod
    def _loops_balanced(steps: list[Step]) -> bool:
        depth = 0
        for s in steps:
            if s.type == "loop_start":
                depth += 1
            elif s.type == "loop_end":
                depth -= 1
                if depth < 0:
                    return False
        return depth == 0

    def add_loop_step(self):
        """＋ 循环：把选中的步骤包进循环；没选中就插一个空循环。"""
        r = self.table.currentRow()
        steps = self.script.steps
        start = Step(type="loop_start", loop_count=10, loop_interval=(0.9, 1.1),
                     threshold=self.sp_thr.value(), delay=(0.0, 0.0))
        end = Step(type="loop_end", delay=(0.0, 0.0))
        if 0 <= r < len(steps):
            first = last = r
            if steps[r].type == "loop_start":
                last = self._matching_end(steps, r) or r
            elif steps[r].type == "loop_end":
                first = self._matching_start(steps, r)
                if first is None:
                    first = r
            # 包住 [first, last] 这一整段（单个步骤，或一整块循环）
            steps.insert(first, start)
            steps.insert(last + 2, end)
            focus = first
        else:
            steps.extend([start, end])
            focus = len(steps) - 2
        self._refresh_table(focus)

        def _apply(new: Step):
            i = next((k for k, s in enumerate(self.script.steps) if s is start), -1)
            if i >= 0:
                self.script.steps[i] = new
            self._refresh_table(i if i >= 0 else focus)
            self._log(f"已添加循环：{new.summary()}")

        def _cancel():
            # 取消就把这对标记撤掉，不留空循环
            self.script.steps = [s for s in self.script.steps if s is not start and s is not end]
            self._refresh_table(focus)

        self._open_step_dialog(start, _apply, on_cancel=_cancel)

    def _add_simple(self, kind: str):
        if kind == "wait":
            st = Step(type="wait", duration=(1.0, 2.0), delay=(0.1, 0.3))
        else:
            st = Step(type="key", key="space", times=1, delay=(0.3, 0.8))

        def _apply(new: Step):
            self.script.steps.append(new)
            self._refresh_table(len(self.script.steps) - 1)

        self._open_step_dialog(st, _apply)

    def edit_selected(self):
        st = self._sel()
        if st is None:
            return

        def _apply(new: Step):
            i = next((k for k, s in enumerate(self.script.steps) if s is st), -1)
            if i < 0:
                return
            self.script.steps[i] = new
            self._refresh_table(i)

        self._open_step_dialog(st, _apply)

    # ------------------------------------------------------------ 步骤对话框（非模态）
    def _open_step_dialog(self, step: Step, on_accept, on_cancel=None):
        """不用 exec()：模态阻塞会让"框选/取点"这类再开窗的操作卡死。"""
        dlg = StepDialog(step, capture=self._capture_candidate, to_rel=self._to_rel,
                         on_test=self.test_step, on_peek=self.peek_bg, parent=self)
        dlg.setWindowModality(Qt.WindowModality.NonModal)
        self._step_dialogs.append(dlg)

        def _finished(code):
            try:
                if code == QDialog.DialogCode.Accepted:
                    on_accept(dlg.step)
                elif on_cancel is not None:
                    on_cancel()
            finally:
                if dlg in self._step_dialogs:
                    self._step_dialogs.remove(dlg)
                dlg.deleteLater()

        dlg.finished.connect(_finished)
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()
        return dlg

    def delete_selected(self):
        r = self.table.currentRow()
        if not (0 <= r < len(self.script.steps)):
            return
        st = self.script.steps[r]
        if st.type in ("loop_start", "loop_end"):
            a, b = r, r
            if st.type == "loop_start":
                b = self._matching_end(self.script.steps, r) or r
            else:
                a = self._matching_start(self.script.steps, r)
                if a is None:
                    a = r
            msg = ("删除循环会把配对的「循环结束」一起删掉——循环体保留，只执行一遍。\n继续吗？"
                   if b != a else "删除这个落单的循环标记？")
            if QMessageBox.question(self, "删除循环", msg) != QMessageBox.StandardButton.Yes:
                return
            for k in sorted({a, b}, reverse=True):
                self.script.steps.pop(k)
            self._refresh_table(max(0, a - 1))
            return
        self.script.steps.pop(r)
        self._refresh_table(max(0, r - 1))

    def move_selected(self, delta: int):
        r = self.table.currentRow()
        j = r + delta
        if 0 <= r < len(self.script.steps) and 0 <= j < len(self.script.steps):
            steps = self.script.steps
            steps[r], steps[j] = steps[j], steps[r]
            if not self._loops_balanced(steps):
                steps[r], steps[j] = steps[j], steps[r]   # 还原
                QMessageBox.information(self, "不能这样移", "这样移动会让「循环开始 / 循环结束」配不上对，"
                                                          "先把循环体里的步骤移进/移出循环吧。")
                return
            self._refresh_table(j)

    def clear_steps(self):
        if self.script.steps and QMessageBox.question(
                self, "清空", "确定清空全部步骤？") == QMessageBox.StandardButton.Yes:
            self.script.steps.clear()
            self._refresh_table(-1)

    # ------------------------------------------------------------ 截图/模板
    def _hidden_call(self, fn):
        """取点/框选前把主窗口变透明，别把界面自己截进去。"""
        self.setWindowOpacity(0.0)
        QApplication.processEvents()
        time.sleep(0.12)
        try:
            return fn()
        finally:
            self.setWindowOpacity(1.0)

    @staticmethod
    def _img_diff(a, b) -> float:
        if a is None or b is None or a.shape != b.shape:
            return 999.0
        return float(np.abs(a.astype(np.int16) - b.astype(np.int16)).mean())

    @staticmethod
    def _pick_stable(frames, tol: float = 1.2):
        """从采到的帧里挑一帧：稳定的优先，否则帧间差最小的那一帧。"""
        for i in range(2, len(frames)):
            d = MainWindow._img_diff(frames[i - 1], frames[i])
            if d <= tol:
                return frames[i], f"画面停住了（帧差 {d:.1f}）"
        if not frames:
            return None, "一帧都没采到"
        if len(frames) == 1:
            return frames[0], "只采到一帧"
        diffs = [MainWindow._img_diff(frames[i - 1], frames[i]) for i in range(1, len(frames))]
        k = min(range(len(diffs)), key=lambda i: diffs[i]) + 1
        return frames[k], f"画面一直在动，挑最稳的一帧（{len(frames)} 帧里最小帧差 {diffs[k - 1]:.1f}）"

    def _wait_stable(self, region, max_wait: float = 0.9, gap: float = 0.06,
                     max_frames: int = 24):
        """截标志图之前先等画面稳下来。返回 (图, 说明)。

        连着采几帧：够稳就立刻用；背景本身就在动时，挑"帧间差最小"的那一帧——
        标志闪一下、渐隐渐显时能截到它停住的样子，而不是半透明的中间态。
        """
        frames: list = []
        t0 = time.perf_counter()
        while len(frames) < max_frames and (
                time.perf_counter() - t0 < max_wait or len(frames) < 3):
            try:
                img = vision.grab(region)
            except Exception:  # noqa: BLE001
                break
            if img is None or img.size == 0:
                break
            frames.append(img)
            if len(frames) >= 3:
                d = self._img_diff(frames[-2], frames[-1])
                if d <= 1.2:
                    break
            time.sleep(gap)

        img, why = self._pick_stable(frames)
        if img is None:
            return None, why
        self._log(f"  {why}（采了 {len(frames)} 帧）→ 截图")
        return img, why

    def _capture_candidate(self, keep: str | None = None, pad: int = 18):
        """框一块 → 等画面静止 → 存成一张模板。前后台共用这一张。

        返回 {file, region}。
        """
        region = self._hidden_call(lambda: picker.pick_region(
            "框选标志图（只框标志本身，别带会动的东西）\n松开后会自动等画面静止再截"))
        if not region:
            return None

        if self._win is not None and winapi.foreground_hwnd() != self._win.hwnd:
            self._log("  ⚠ 框选时游戏不在前台，截到的可能是盖在上面的窗口。"
                      "请让游戏显示出来再截。")

        # 先等画面静止，短命的标志也抓得住
        stable, _why = self._wait_stable(region)
        img = stable
        if img is None:
            try:
                img = vision.grab(region)
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(self, "截图失败", str(e))
                return None
        if img is None or img.size == 0:
            QMessageBox.warning(self, "截图失败", "屏幕这一块没截到，换个位置再试。")
            return None

        name = keep or f"tpl_{uuid.uuid4().hex[:8]}.png"
        try:
            vision.save_template(os.path.join(TEMPLATE_DIR, name), img)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "保存模板失败", str(e))
            return None

        rel = self._to_rel((region[0], region[1]))
        h, w = img.shape[:2]
        x, y = rel[0] - pad, rel[1] - pad
        w, h = w + pad * 2, h + pad * 2
        if self._win is not None and (self.script.coord_mode == "window" or self.script.bg_mode):
            cw, ch = self._win.rect[2], self._win.rect[3]
            x2, y2 = min(x + w, cw), min(y + h, ch)
            x, y = max(x, 0), max(y, 0)
            w, h = max(8, x2 - x), max(8, y2 - y)
        return {"file": name, "region": (x, y, w, h)}

    # ------------------------------------------------------------ 录制
    def toggle_record(self):
        if self._recording:
            self.stop_record()
        else:
            self.start_record()

    def start_record(self):
        if self._runner and self._runner.is_alive():
            return
        if not self.script.window_title:
            QMessageBox.information(
                self, "先绑定窗口",
                "建议先在右上角选择阴阳师窗口，这样录制的是「窗口内相对坐标」，"
                "以后窗口移动也不会点偏。\n\n也可以直接用屏幕绝对坐标继续。")
        self._recording = True
        self.monitor.recording = True
        self._last_stamp = 0.0
        self._last_key = (0, 0.0)
        self.btn_record.setText("■ 停止录制  F8")
        self.btn_record.setObjectName("danger")
        self.btn_record.setStyleSheet("")
        self._apply_qss()
        self._log("● 开始录制：去游戏里正常点，录完按 F8 回来")
        if self.script.window_title:
            self._win = winapi.find_window(self.script.window_title)
            if self._win:
                winapi.bring_to_front(self._win.hwnd)

    def stop_record(self):
        self._recording = False
        self.monitor.recording = False
        self.btn_record.setText("● 开始录制  F8")
        self.btn_record.setObjectName("primary")
        self.btn_record.setStyleSheet("")
        self._apply_qss()
        self._log(f"■ 录制结束，共 {len(self.script.steps)} 步")

    def _on_rec_mouse(self, x: int, y: int, button: str):
        if not self._recording:
            return
        if self.script.coord_mode == "window":
            self._win = winapi.find_window(self.script.window_title)
            if self._win is None:
                return
            cx, cy = self._origin()
            w, h = self._win.rect[2], self._win.rect[3]
            if not (cx <= x <= cx + w and cy <= y <= cy + h):
                return
        rel = self._to_rel((x, y))
        st = Step(type="click", x=rel[0], y=rel[1], button=button)
        now = time.perf_counter()
        if self._last_stamp:
            gap = max(0.10, min(now - self._last_stamp, 8.0))
            st.delay = (round(gap * 0.85, 2), round(gap * 1.25, 2))
        else:
            st.delay = (0.3, 0.8)
        self._last_stamp = now
        self.script.steps.append(st)
        self._refresh_table(len(self.script.steps) - 1)
        self._log(f"  + 点击 ({rel[0]},{rel[1]})")

    def _on_rec_key(self, vk: int):
        if not self._recording or vk in _IGNORE_VK:
            return
        if self.script.coord_mode == "window" and self._win is not None:
            if winapi.foreground_hwnd() != self._win.hwnd:
                return
        now = time.perf_counter()
        last_vk, last_t = self._last_key
        if vk == last_vk and now - last_t < 0.35:
            return
        self._last_key = (vk, now)
        name = VK_TO_NAME.get(vk) or (chr(vk).lower() if 0x30 <= vk <= 0x5A else f"vk{vk}")
        st = Step(type="key", key=name)
        st.delay = (0.3, 0.8) if not self._last_stamp else (0.4, 1.0)
        self._last_stamp = now
        self.script.steps.append(st)
        self._refresh_table(len(self.script.steps) - 1)
        self._log(f"  + 按键 {name}")

    def _on_hotkey(self, name: str, label: str):
        if name == "record_toggle":
            self.toggle_record()
        elif name == "run":
            self.run_script()
        elif name in ("stop", "panic"):
            self.stop_all()
            self._log(f"{label} 紧急停止")

    # ------------------------------------------------------------ 运行
    def run_script(self):
        if self._runner and self._runner.is_alive():
            return
        if not self.script.steps:
            QMessageBox.information(self, "没有步骤", "先录制几下，或者手动加点步骤吧。")
            return
        if self._recording:
            self.stop_record()
        if self.script.coord_mode == "window":
            if winapi.find_window(self.script.window_title) is None:
                QMessageBox.warning(self, "窗口不在了", "找不到之前绑定的游戏窗口，先刷新并重新选择。")
                return

        bg = bool(self.cb_bg.isChecked())
        if bg and not self.script.window_title:
            QMessageBox.warning(self, "后台模式需要绑定窗口",
                                "后台模式用的是窗口消息和窗口渲染，必须先在右上角选好游戏窗口。")
            return
        if bg:
            self.script.coord_mode = "window"
            self.script.bg_mode = True

        # 权限不对 -> 点击一定会被系统丢弃，先拦住
        if not self._check_elevation(notify=False):
            box = QMessageBox(self)
            box.setWindowTitle("权限不足，点了也不会生效")
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText("游戏是以「管理员身份」运行的，本助手不是。\n\n"
                        "Windows 会直接丢弃普通权限进程发出的模拟点击——光标会动，游戏毫无反应。")
            box.setInformativeText("以管理员权限重启助手？（会弹 UAC；未保存的步骤会丢失）")
            b_restart = box.addButton("以管理员重启", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("仍然试一下", QMessageBox.ButtonRole.DestructiveRole)
            box.addButton("取消", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is b_restart:
                self._elevate_and_quit()
                return
            if box.clickedButton() is not None and box.buttonRole(box.clickedButton()) \
                    == QMessageBox.ButtonRole.DestructiveRole:
                self._log("⚠ 仍以普通权限运行，点击很可能全部无效。")
        self.script.loops = self.sp_loops.value()
        self.script.loop_delay = self.rg_loop.values()
        self._runner = Runner(
            self.script, TEMPLATE_DIR,
            on_log=lambda m: self.sig_log.emit(m),
            on_step=lambda i: self.sig_step.emit(i),
            on_done=lambda r: self.sig_done.emit(r),
            activate_window=(self.cb_activate.isChecked() and not bg),
            guard_user_input=self.cb_guard.isChecked(),
            monitor=self.monitor,
        )
        self.btn_run.setEnabled(False)
        self.btn_record.setEnabled(False)
        self.btn_stop.setEnabled(True)
        self.log.clear()
        self.monitor.last_user_input = 0.0
        self._log("========== 开始运行 ==========")
        self._runner.start()

    def stop_all(self):
        if self._recording:
            self.stop_record()
        if self._runner and self._runner.is_alive():
            self._runner.stop()

    def _on_done(self, reason: str):
        self._log(f"========== {reason} ==========")
        self.btn_run.setEnabled(True)
        self.btn_record.setEnabled(True)
        self.btn_stop.setEnabled(False)
        self._mark_running(-1)

    def _mark_running(self, idx: int):
        for r in range(self.table.rowCount()):
            loop_row = (r < len(self.script.steps)
                        and self.script.steps[r].type in ("loop_start", "loop_end"))
            for c in range(self.table.columnCount()):
                it = self.table.item(r, c)
                if it:
                    if r == idx:
                        it.setBackground(QBrush(QColor("#e8f0ff")))
                    else:
                        it.setBackground(QBrush(QColor("#fdf3e0")) if loop_row else QBrush())
        if 0 <= idx < self.table.rowCount():
            self.table.scrollToItem(self.table.item(idx, 0))

    # ------------------------------------------------------------ 看后台画面
    def peek_bg(self, parent=None):
        """把「后台模式会看到的画面」直接显示出来。遮挡状态下也应显示游戏本体。"""
        parent = parent or self
        if self._win is None:
            QMessageBox.information(parent, "先绑定窗口", "这个按钮抓的是绑定窗口的渲染内容，先选好游戏窗口。")
            return
        cw, ch = self._win.rect[2], self._win.rect[3]
        cap = winapi.ClientCapture(self._win.hwnd)
        t0 = time.perf_counter()
        try:
            frame = cap.grab(cw, ch)
        finally:
            cap.close()
        dt = (time.perf_counter() - t0) * 1000
        if frame is None:
            QMessageBox.warning(parent, "抓图失败",
                                "PrintWindow 返回空。可能原因：\n"
                                "· 窗口被最小化了（后台模式不支持最小化）\n"
                                "· 本程序权限低于游戏（需要同样以管理员运行）\n"
                                "· 这个窗口拒绝 WM_PRINT")
            return
        try:
            os.makedirs(os.path.join(BASE_DIR, "docs"), exist_ok=True)
            cv2.imencode(".png", frame)[1].tofile(os.path.join(BASE_DIR, "docs", "bg_now.png"))
        except Exception:  # noqa: BLE001
            pass
        same = ""
        try:
            scr = winapi.client_rect(self._win.hwnd)
            shot = vision.grab(scr)
            if shot is not None and shot.shape == frame.shape:
                same = f"\n与屏幕截图平均差 {float(np.abs(frame.astype(np.int16) - shot.astype(np.int16)).mean()):.1f}"
        except Exception:  # noqa: BLE001
            pass
        self._log(f"后台画面：{frame.shape[1]}×{frame.shape[0]}，{dt:.0f}ms，均值 {frame.mean():.1f}{same.replace(chr(10), '，')}")
        PreviewDialog(frame, f"后台模式看到的画面（PrintWindow，{dt:.0f}ms）{same}\n\n"
                             f"如果这里不是游戏画面，说明窗口拒绝渲染或已最小化。", parent).exec()

    # ------------------------------------------------------------ 测试识别
    def test_step(self, st: Step, parent=None):
        """测这一步能不能认到（按当前前后台模式）。由识图编辑框调用。"""
        parent = parent or self
        if st is None or st.type != "image":
            return
        cands = st.candidate_list()
        if not cands:
            QMessageBox.warning(parent, "没有候选图", "先点「添加候选标志」框一张，再测。")
            return

        scales = Runner._scales(st.scales)
        bg = bool(self.script.bg_mode) and self._win is not None
        cw, ch = (self._win.rect[2], self._win.rect[3]) if bg else (0, 0)

        # ---- 1) 先按当前模式抓一张底图，再在图上做匹配 ----
        frame = None
        origin = (0, 0)
        if bg:
            cap = winapi.ClientCapture(self._win.hwnd)
            try:
                frame = cap.grab(cw, ch)
            finally:
                cap.close()
            if frame is None:
                QMessageBox.warning(parent, "抓图失败", "后台模式下没从窗口渲染里取到画面。")
                return
        else:
            rects = [self._abs_region(c["region"]) if c["region"] else (
                self._win.rect if self._win else winapi.virtual_screen()) for c in cands]
            ux = min(r[0] for r in rects)
            uy = min(r[1] for r in rects)
            uw = max(r[0] + r[2] for r in rects) - ux
            uh = max(r[1] + r[3] for r in rects) - uy
            frame = vision.grab((ux, uy, uw, uh))
            origin = (ux, uy)

        def in_space(rect):
            return (rect[0] - origin[0], rect[1] - origin[1], rect[2], rect[3])

        lines, hits, rects = [], [], []
        t_all = time.perf_counter()
        for i, c in enumerate(cands):
            use, mark = c["file"], ""      # 前后台同一张模板
            name = os.path.basename(use)
            tpl = vision.load_template(os.path.join(TEMPLATE_DIR, use))
            if tpl is None:
                lines.append(f"{i + 1}. {name}  缺图")
                continue
            rect = c["region"] if bg else (self._abs_region(c["region"]) if c["region"] else (
                self._win.rect if self._win else winapi.virtual_screen()))
            rects.append(rect)
            t0 = time.perf_counter()
            # 阈值给 0：先把真实相似度打出来，方便判断该调阈值还是重截
            m = vision.match_in(frame, tpl, in_space(rect), 0.0, scales, early_exit=False)
            dt = (time.perf_counter() - t0) * 1000
            score = m.score if m else 0.0
            if m and score >= c["threshold"]:
                hits.append((rect, m, name))
                lines.append(f"{i + 1}. {name}{mark}  命中 {score:.3f} ≥ {c['threshold']:.3f}   ({dt:.0f}ms)")
            else:
                lines.append(f"{i + 1}. {name}{mark}  未命中 {score:.3f} < {c['threshold']:.3f}   ({dt:.0f}ms)")
        total_ms = (time.perf_counter() - t_all) * 1000

        boxes = [((r[0] - origin[0], r[1] - origin[1], r[2], r[3]), "", (59, 110, 240)) for r in rects]
        for rect, m, name in hits:
            boxes.append(((m.x, m.y, m.w, m.h), f"{name[:10]} {m.score:.2f}", (46, 204, 113)))

        click_desc = ""
        if st.action == "click":
            if st.target == "point":
                ax, ay = ((st.click_x, st.click_y) if bg
                          else self._to_abs(st.click_x, st.click_y))
                boxes.append(((ax - origin[0] - 6, ay - origin[1] - 6, 12, 12), "点击点", (235, 80, 60)))
            elif st.target == "random":
                if st.target_region and st.target_region[2] > 4:
                    ax, ay = ((st.target_region[0], st.target_region[1]) if bg
                              else self._to_abs(st.target_region[0], st.target_region[1]))
                    boxes.append(((ax - origin[0], ay - origin[1],
                                   st.target_region[2], st.target_region[3]), "随机范围", (240, 170, 40)))
                    click_desc = f"；点落在 {st.target_region[2]}×{st.target_region[3]} 区域内随机"

        mode = "后台（窗口渲染）" if bg else "前台（屏幕）"
        text = f"模式：{mode}\n" + "\n".join(lines) + \
               f"\n\n本轮全部检测耗时 {total_ms:.0f} ms{click_desc}"
        if not hits:
            text += "\n\n全部未命中：试着缩小截图、只框标志本身，或把阈值降到 0.75 左右。"
        PreviewDialog(vision.annotate(frame, boxes), text, parent).exec()

    # ------------------------------------------------------------ 文件
    def open_script(self):
        path, _ = QFileDialog.getOpenFileName(self, "打开流程", SCRIPT_DIR, "流程文件 (*.json)")
        if not path:
            return
        try:
            self.script = Script.load(path)
        except Exception as e:  # noqa: BLE001
            QMessageBox.warning(self, "读取失败", str(e))
            return
        self.script_path = path
        self.sp_loops.setValue(max(1, self.script.loops))
        self.rg_loop.set_values(*self.script.loop_delay)
        self.cb_bg.setChecked(bool(self.script.bg_mode))
        self.refresh_windows()
        self._refresh_table(-1)
        self._log(f"已载入 {os.path.basename(path)}")

    def save_script(self):
        if not self.script_path:
            return self.save_script_as()
        self.script.name = os.path.splitext(os.path.basename(self.script_path))[0]
        self.script.save(self.script_path)
        self._log(f"已保存 {os.path.basename(self.script_path)}")

    def save_script_as(self):
        path, _ = QFileDialog.getSaveFileName(self, "保存流程", os.path.join(SCRIPT_DIR, "未命名流程.json"),
                                              "流程文件 (*.json)")
        if not path:
            return
        self.script_path = path
        self.save_script()

    # ------------------------------------------------------------ 日志
    def _log(self, text: str):
        self.log.appendPlainText(f"{time.strftime('%H:%M:%S')}  {text}")

    def closeEvent(self, e):
        self.stop_all()
        try:
            self.monitor.stop()
        except Exception:  # noqa: BLE001
            pass
        super().closeEvent(e)


class PreviewDialog(QDialog):
    def __init__(self, img, text: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("识别预览")
        lay = QVBoxLayout(self)
        pix = picker.bgr_to_qpixmap(img)
        screen = QGuiApplication.primaryScreen().availableGeometry()
        maxw, maxh = int(screen.width() * 0.7), int(screen.height() * 0.7)
        if pix.width() > maxw or pix.height() > maxh:
            pix = pix.scaled(maxw, maxh, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        lab = QLabel()
        lab.setPixmap(pix)
        lay.addWidget(lab)
        tip = QLabel(text)
        tip.setWordWrap(True)
        lay.addWidget(tip)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.button(QDialogButtonBox.StandardButton.Close).setText("关闭")
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
