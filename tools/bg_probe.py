"""后台模式可行性探针（需要管理员权限运行）。

测三件事：
1. 窗口被遮挡时，PrintWindow 能否抓到画面
2. 窗口被遮挡时，能否把鼠标移动消息送进去（用 hover 高亮作为判据，无害可逆）
3. 记录耗时、失败原因

结果写到 tools/bg_probe_result.txt，图片存 tools/probe_*.png
"""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from ctypes import wintypes

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from yys import winapi, vision  # noqa: E402

winapi.enable_dpi_awareness()

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtWidgets import QApplication, QWidget  # noqa: E402

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = (wintypes.HWND,)
user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
user32.PrintWindow.argtypes = (wintypes.HWND, wintypes.HDC, wintypes.UINT)
user32.PrintWindow.restype = wintypes.BOOL
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.ShowWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsIconic.restype = wintypes.BOOL
user32.GetForegroundWindow.restype = wintypes.HWND
user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostMessageW.restype = wintypes.BOOL
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleDC.argtypes = (wintypes.HDC,)
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.CreateCompatibleBitmap.argtypes = (wintypes.HDC, ctypes.c_int, ctypes.c_int)
gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
gdi32.SelectObject.restype = wintypes.HGDIOBJ
gdi32.DeleteObject.argtypes = (wintypes.HGDIOBJ,)
gdi32.DeleteDC.argtypes = (wintypes.HDC,)
gdi32.GetDIBits.argtypes = (wintypes.HDC, wintypes.HBITMAP, wintypes.UINT, wintypes.UINT,
                            ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)

SW_RESTORE, SW_MINIMIZE = 9, 6
WM_MOUSEMOVE = 0x0200
OUT = os.path.join(BASE, "tools", "bg_probe_result.txt")
res: dict = {}


def lparam(x: int, y: int) -> int:
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def print_window(hwnd: int, w: int, h: int):
    """PrintWindow(PW_RENDERFULLCONTENT) 抓客户区，返回 (BGR 图, 成功, 耗时ms)。"""
    hdc = user32.GetDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    t0 = time.perf_counter()
    ok = user32.PrintWindow(hwnd, mem, 2)
    ms = (time.perf_counter() - t0) * 1000

    class BMI(ctypes.Structure):
        _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG), ("biHeight", wintypes.LONG),
                    ("biPlanes", wintypes.WORD), ("biBitCount", wintypes.WORD),
                    ("biCompression", wintypes.DWORD), ("biSizeImage", wintypes.DWORD),
                    ("biXPelsPerMeter", wintypes.LONG), ("biYPelsPerMeter", wintypes.LONG),
                    ("biClrUsed", wintypes.DWORD), ("biClrImportant", wintypes.DWORD)]

    arr = None
    if ok:
        bi = BMI()
        bi.biSize = ctypes.sizeof(BMI)
        bi.biWidth, bi.biHeight = w, -h
        bi.biPlanes, bi.biBitCount = 1, 32
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
        arr = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[:, :, :3].copy()

    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)
    return arr, bool(ok), ms


def diff_score(a, b) -> float:
    if a is None or b is None:
        return -1.0
    h = min(a.shape[0], b.shape[0])
    w = min(a.shape[1], b.shape[1])
    return float(np.abs(a[:h, :w].astype(np.int16) - b[:h, :w].astype(np.int16)).mean())


def main() -> int:
    app = QApplication(sys.argv)
    win = winapi.find_window("阴阳师-MuMu模拟器专版")
    if win is None:
        res["error"] = "找不到游戏窗口"
        return 1
    hwnd = win.hwnd
    res["hwnd"] = hwnd
    res["elevated_self"] = winapi.self_elevated()
    res["elevated_game"] = winapi.pid_elevated(win.pid)
    res["was_iconic"] = bool(user32.IsIconic(hwnd))

    cover = QWidget()
    cover.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
    cover.setStyleSheet("background:#101418;")

    try:
        # 1) 还原窗口并提到前面，先拿到"真实画面"作基准
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
        time.sleep(1.6)
        app.processEvents()

        cx, cy, cw, ch = winapi.client_rect(hwnd)
        res["client"] = [cx, cy, cw, ch]
        if cw < 50 or ch < 50:
            res["error"] = f"客户区异常 {cw}x{ch}"
            return 1

        base = vision.grab((cx, cy, cw, ch))
        cv2.imencode(".png", base)[1].tofile(os.path.join(BASE, "tools", "probe_base.png"))

        # 2) 盖一块不透明窗口把它挡住
        dpr = app.primaryScreen().devicePixelRatio() or 1.0
        cover.setGeometry(int(cx / dpr), int(cy / dpr),
                          int(cw / dpr) + 60, int(ch / dpr) + 60)
        cover.show()
        cover.raise_()
        cover.activateWindow()
        time.sleep(0.9)
        app.processEvents()

        covered = vision.grab((cx, cy, cw, ch))
        res["screen_when_covered_mean"] = float(covered.mean())
        cv2.imencode(".png", covered)[1].tofile(os.path.join(BASE, "tools", "probe_covered.png"))

        # 3) 遮挡状态下 PrintWindow
        pw, ok, ms = print_window(hwnd, cw, ch)
        res["printwindow_ok"] = ok
        res["printwindow_ms"] = round(ms, 1)
        if pw is not None:
            res["printwindow_mean"] = float(pw.mean())
            res["printwindow_vs_base_diff"] = round(diff_score(pw, base), 2)
            cv2.imencode(".png", pw)[1].tofile(os.path.join(BASE, "tools", "probe_printwindow.png"))
        res["screen_vs_base_diff_when_covered"] = round(diff_score(covered, base), 2)

        # 3.5) 遮挡状态下连续抓帧：游戏还在实时渲染，还是停帧后返回旧画面？
        frames = []
        for i in range(5):
            if i:
                time.sleep(0.45)
            f, _, _ = print_window(hwnd, cw, ch)
            if f is not None:
                frames.append(f)
        seq = [round(diff_score(frames[i], frames[i + 1]), 2) for i in range(len(frames) - 1)]
        res["covered_frame_diffs"] = seq
        res["covered_frame_count"] = len(frames)
        res["covered_rendering"] = bool(seq and max(seq) > 2.0)
        if len(frames) >= 2:
            cv2.imencode(".png", frames[0])[1].tofile(os.path.join(BASE, "tools", "probe_cov_a.png"))
            cv2.imencode(".png", frames[-1])[1].tofile(os.path.join(BASE, "tools", "probe_cov_b.png"))

        # 4) 撤销遮挡，用"区域亮度"判据测鼠标消息能不能进窗口
        cover.hide()
        app.processEvents()
        time.sleep(0.7)

        def grab():
            return vision.grab((cx, cy, cw, ch))

        def roi_mean(img, box):
            x, y, w, h = box
            x = max(0, min(cw - 1, x)); y = max(0, min(ch - 1, y))
            w = max(2, min(cw - x, w)); h = max(2, min(ch - y, h))
            return float(img[y:y + h, x:x + w].mean())

        def hover(px_, py_):
            return bool(user32.PostMessageW(hwnd, WM_MOUSEMOVE, 0, lparam(px_, py_)))

        away = (int(cw * 0.45), int(ch * 0.50))          # 空中，没有可交互控件
        ctrl_box = (int(cw * 0.28), int(ch * 0.03), 160, 40)   # 固定对照区（公告栏上方）

        spots = [("探索", 0.530, 0.262), ("式神录", 0.932, 0.900),
                 ("花合战", 0.618, 0.900), ("商店", 0.570, 0.900)]
        probe_rows = []
        for name, fx, fy in spots:
            px_, py_ = int(cw * fx), int(ch * fy)
            box = (px_ - 40, py_ - 30, 80, 60)
            far, near, ctrl_far, ctrl_near = [], [], [], []
            hover(*away)
            for _ in range(5):
                time.sleep(0.12)
                app.processEvents()
                im = grab()
                far.append(roi_mean(im, box))
                ctrl_far.append(roi_mean(im, ctrl_box))
            hover(px_, py_)
            for _ in range(5):
                time.sleep(0.12)
                app.processEvents()
                im = grab()
                near.append(roi_mean(im, box))
                ctrl_near.append(roi_mean(im, ctrl_box))
            sig = abs(sum(near) / len(near) - sum(far) / len(far))
            ctl = abs(sum(ctrl_near) / len(ctrl_near) - sum(ctrl_far) / len(ctrl_far))
            probe_rows.append({"name": name, "pos": [px_, py_],
                               "signal": round(sig, 2), "control": round(ctl, 2),
                               "ratio": round(sig / max(ctl, 0.05), 2)})
        hover(*away)
        res["hover_roi"] = probe_rows
        best = max(probe_rows, key=lambda r: r["ratio"])
        res["hover_best"] = best
        res["hover_work"] = bool(best["ratio"] >= 2.5 and best["signal"] >= 0.8)
        res["fg_after"] = user32.GetForegroundWindow() == hwnd

    except Exception as e:  # noqa: BLE001
        res["error"] = f"{type(e).__name__}: {e}"
    finally:
        try:
            cover.hide()
            cover.deleteLater()
            app.processEvents()
        except Exception:  # noqa: BLE001
            pass
        if res.get("was_iconic"):
            time.sleep(0.2)
            user32.ShowWindow(hwnd, SW_MINIMIZE)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
