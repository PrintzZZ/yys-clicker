"""屏幕截取 + 模板匹配识别。

- 截屏用 mss（每线程单例，比 PIL 快一个量级）
- 匹配用 OpenCV 归一化相关，支持多尺度（窗口被拉伸时也能认）
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass

import cv2
import numpy as np

try:
    import mss
except ImportError:  # pragma: no cover
    mss = None

_local = threading.local()


@dataclass
class Match:
    score: float
    x: int          # 匹配区域左上角（屏幕物理像素）
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        return (self.x + self.w // 2, self.y + self.h // 2)

    @property
    def rect(self) -> tuple[int, int, int, int]:
        return (self.x, self.y, self.w, self.h)


def _sct():
    s = getattr(_local, "sct", None)
    if s is None:
        s = mss.mss()
        _local.sct = s
    return s


def grab(region: tuple[int, int, int, int] | None = None) -> np.ndarray:
    """截取屏幕区域，返回 BGR ndarray。region=(x, y, w, h) 物理像素。"""
    if mss is None:
        raise RuntimeError("缺少 mss 依赖，请先 pip install -r requirements.txt")
    if region is None:
        region = (0, 0, 0, 0)
        mon = _sct().monitors[0]
        box = {"left": mon["left"], "top": mon["top"], "width": mon["width"], "height": mon["height"]}
    else:
        x, y, w, h = region
        if w <= 0 or h <= 0:
            raise ValueError("截图区域为空")
        box = {"left": int(x), "top": int(y), "width": int(w), "height": int(h)}
    shot = _sct().grab(box)
    arr = np.frombuffer(shot.rgb, dtype=np.uint8).reshape(shot.height, shot.width, 3)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def load_template(path: str) -> np.ndarray | None:
    if not path or not os.path.isfile(path):
        return None
    data = np.fromfile(path, dtype=np.uint8)  # 兼容中文路径
    img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    return img


def save_template(path: str, img: np.ndarray) -> None:
    ext = os.path.splitext(path)[1].lower() or ".png"
    ok, buf = cv2.imencode(ext, img)
    if not ok:
        raise RuntimeError("模板图保存失败")
    buf.tofile(path)  # 兼容中文路径


def _scale_list(scales: float | tuple[float, ...] | None) -> tuple[float, ...]:
    if scales is None:
        return (1.0,)
    if isinstance(scales, (int, float)):
        return (float(scales),)
    return tuple(scales)


def match_templates(haystack: np.ndarray, template: np.ndarray,
                    threshold: float = 0.85,
                    scales: float | tuple[float, ...] | None = (1.0,),
                    ref_gray: bool = True,
                    early_exit: bool = True) -> Match | None:
    """在 haystack 里找 template 的最佳位置（多尺度），低于阈值返回 None。

    early_exit=True 时，一旦某个尺度已经过阈值就立刻返回——轮询场景下能省掉
    后面几个尺度的开销（通常 1.0 尺度就命中，省 4 次 matchTemplate）。
    """
    if haystack is None or template is None or haystack.size == 0 or template.size == 0:
        return None
    if ref_gray:
        hay = cv2.cvtColor(haystack, cv2.COLOR_BGR2GRAY)
        tpl0 = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)
    else:
        hay, tpl0 = haystack, template

    hh, hw = hay.shape[:2]
    best: Match | None = None
    for s in _scale_list(scales):
        if abs(s - 1.0) < 1e-3:
            tpl = tpl0
        else:
            nw, nh = int(round(tpl0.shape[1] * s)), int(round(tpl0.shape[0] * s))
            if nw < 6 or nh < 6:
                continue
            tpl = cv2.resize(tpl0, (nw, nh), interpolation=cv2.INTER_AREA)
        th, tw = tpl.shape[:2]
        if tw > hw or th > hh:
            continue
        res = cv2.matchTemplate(hay, tpl, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if best is None or max_val > best.score:
            best = Match(float(max_val), int(max_loc[0]), int(max_loc[1]), int(tw), int(th))
        if early_exit and best.score >= threshold:
            return best
    if best is None or best.score < threshold:
        return None
    return best


def match_in(hay: np.ndarray, template: np.ndarray, region: tuple[int, int, int, int],
             threshold: float = 0.85,
             scales: float | tuple[float, ...] | None = (1.0,),
             early_exit: bool = True) -> Match | None:
    """在一整幅图里按 region（该图坐标）找模板。后台模式用它，省得反复抓图。"""
    x, y, w, h = (int(v) for v in region)
    ih, iw = hay.shape[:2]
    x0, y0 = max(0, min(iw - 1, x)), max(0, min(ih - 1, y))
    x1, y1 = max(x0 + 2, min(iw, x + w)), max(y0 + 2, min(ih, y + h))
    sub = hay[y0:y1, x0:x1]
    if sub.size == 0:
        return None
    m = match_templates(sub, template, threshold, scales, True, early_exit)
    if m is None:
        return None
    m.x += x0
    m.y += y0
    return m


def find_on_screen(template: np.ndarray, region: tuple[int, int, int, int],
                   threshold: float = 0.85,
                   scales: float | tuple[float, ...] | None = (1.0,),
                   ref_gray: bool = True,
                   early_exit: bool = True) -> Match | None:
    """截取 region 识别，返回结果坐标已换算回屏幕绝对坐标。"""
    x, y, w, h = region
    shot = grab((x, y, w, h))
    m = match_templates(shot, template, threshold, scales, ref_gray, early_exit)
    if m is None:
        return None
    m.x += x
    m.y += y
    return m


def annotate(shot: np.ndarray, boxes: list[tuple[tuple[int, int, int, int], str, tuple[int, int, int]]]) -> np.ndarray:
    """在截图上画框，用于预览调试。"""
    img = shot.copy()
    for (bx, by, bw, bh), label, color in boxes:
        cv2.rectangle(img, (bx, by), (bx + bw, by + bh), color, 2)
        if label:
            cv2.putText(img, label, (bx, max(by - 6, 12)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1, cv2.LINE_AA)
    return img
