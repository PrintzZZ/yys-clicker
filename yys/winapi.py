"""底层 Windows 能力封装：DPI 感知、窗口枚举/定位、鼠标键盘注入。

所有对外坐标一律使用「物理像素」，避免 125%/150% 缩放导致的偏移问题。
"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Iterable

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ---------------------------------------------------------------- 常量
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000

KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_SCANCODE = 0x0008

SW_RESTORE = 9
HWND_TOP = 0

#: 打在自己注入事件上的标记，便于回环过滤（避免把脚本自己的点击录进去）
INJECT_TAG = 0x59415331  # 'YAS1'

BTN_FLAG = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
}

# ---------------------------------------------------------------- 结构体
ULONG_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


user32.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
user32.SendInput.restype = wintypes.UINT

# ---------------------------------------------------------------- 函数原型
# 注意：不声明 restype 时 ctypes 默认按 32 位 int 返回，64 位句柄会被截断，
# SetWindowsHookEx / WindowFromPoint 这类会直接失效。
WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetDesktopWindow.restype = wintypes.HWND
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetWindow.restype = wintypes.HWND
user32.WindowFromPoint.argtypes = (wintypes.POINT,)
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.IsWindowVisible.argtypes = (wintypes.HWND,)
user32.IsWindowVisible.restype = wintypes.BOOL
user32.IsIconic.argtypes = (wintypes.HWND,)
user32.IsIconic.restype = wintypes.BOOL
user32.EnumWindows.argtypes = (WNDENUMPROC, wintypes.LPARAM)
user32.EnumWindows.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = (wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int)
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetClassNameW.argtypes = (wintypes.HWND, ctypes.c_wchar_p, ctypes.c_int)
user32.GetClassNameW.restype = ctypes.c_int
user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
user32.GetClientRect.restype = wintypes.BOOL
user32.ClientToScreen.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.POINT))
user32.ClientToScreen.restype = wintypes.BOOL
user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
user32.ShowWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
user32.GetCursorPos.restype = wintypes.BOOL
user32.MapVirtualKeyW.argtypes = (wintypes.UINT, wintypes.UINT)
user32.MapVirtualKeyW.restype = wintypes.UINT
user32.VkKeyScanW.argtypes = (wintypes.WORD,)
user32.VkKeyScanW.restype = ctypes.c_short
kernel32.GetModuleHandleW.argtypes = (ctypes.c_wchar_p,)
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
kernel32.GetCurrentProcessId.restype = wintypes.DWORD


# ---------------------------------------------------------------- DPI
def enable_dpi_awareness() -> None:
    """在创建任何窗口之前调用，保证坐标就是屏幕物理像素。"""
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == -4
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(0xFFFFFFFFFFFFFFFC)):
            return
    except Exception:
        pass
    try:
        ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


def virtual_screen() -> tuple[int, int, int, int]:
    """整个虚拟桌面 (x, y, w, h)，物理像素。"""
    return (
        user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
    )


# ---------------------------------------------------------------- 窗口
@dataclass
class WindowInfo:
    hwnd: int
    title: str
    class_name: str
    pid: int
    rect: tuple[int, int, int, int]  # 客户区 (x, y, w, h) 物理像素

    def __str__(self) -> str:
        w, h = self.rect[2], self.rect[3]
        return f"{self.title} [{w}x{h}]"


def _enum_top_windows() -> Iterable[int]:
    hwnds: list[int] = []

    def _cb(hwnd, _lparam):
        hwnds.append(int(hwnd))
        return True

    cb = WNDENUMPROC(_cb)
    user32.EnumWindows(cb, 0)
    return hwnds


def _window_text(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    if n <= 0:
        return ""
    buf = ctypes.create_unicode_buffer(n + 2)
    user32.GetWindowTextW(hwnd, buf, n + 2)
    return buf.value


def _class_name(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def client_rect(hwnd: int) -> tuple[int, int, int, int]:
    """窗口客户区在屏幕上的 (x, y, w, h)，物理像素。"""
    r = wintypes.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(r)):
        return (0, 0, 0, 0)
    pt = wintypes.POINT(0, 0)
    user32.ClientToScreen(hwnd, ctypes.byref(pt))
    return (pt.x, pt.y, r.right - r.left, r.bottom - r.top)


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    """整个窗口（含标题栏和边框）在屏幕上的 (x, y, w, h)。"""
    r = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return (0, 0, 0, 0)
    return (r.left, r.top, r.right - r.left, r.bottom - r.top)


def frame_offset(hwnd: int) -> tuple[int, int, int, int]:
    """客户区相对整个窗口的偏移 + 整窗尺寸：(ox, oy, win_w, win_h)。"""
    cx, cy, cw, ch = client_rect(hwnd)
    wx, wy, ww, wh = window_rect(hwnd)
    return (cx - wx, cy - wy, ww, wh)


def list_windows(include_own_pid: bool = False) -> list[WindowInfo]:
    me = kernel32.GetCurrentProcessId()
    out: list[WindowInfo] = []
    for hwnd in _enum_top_windows():
        if not user32.IsWindowVisible(hwnd):
            continue
        if user32.GetWindow(hwnd, 4):  # GW_OWNER：跳过工具窗
            continue
        title = _window_text(hwnd).strip()
        if not title:
            continue
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not include_own_pid and pid.value == me:
            continue
        x, y, w, h = client_rect(hwnd)
        if w <= 0 or h <= 0:
            continue
        out.append(WindowInfo(int(hwnd), title, _class_name(hwnd), int(pid.value), (x, y, w, h)))
    return out


def find_window(title: str = "", class_name: str = "", exclude_pid: int | None = None) -> WindowInfo | None:
    """按标题精确匹配优先、包含匹配次之；找不到就是找不到（绝不返回无关窗口）。"""
    if not title and not class_name:
        return None
    cands = list_windows()
    pool = [w for w in cands if not class_name or w.class_name == class_name]
    if exclude_pid:
        pool = [w for w in pool if w.pid != exclude_pid]
    if title:
        for w in pool:
            if w.title == title:
                return w
        for w in pool:
            if title in w.title:
                return w
        return None
    return pool[0] if pool else None


def foreground_hwnd() -> int:
    return int(user32.GetForegroundWindow() or 0)


def bring_to_front(hwnd: int) -> None:
    """尽量把游戏窗口切到前台（不做过度激进的 hack）。"""
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
            time.sleep(0.15)
        if foreground_hwnd() != hwnd:
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.12)
    except Exception:
        pass


def pid_at_point(x: int, y: int) -> int:
    """屏幕坐标下顶层窗口所属进程 ID。"""
    try:
        hwnd = user32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        # 取顶层祖先
        root = user32.GetAncestor(hwnd, 2)  # GA_ROOT
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(root or hwnd, ctypes.byref(pid))
        return int(pid.value)
    except Exception:
        return 0


# ---------------------------------------------------------------- 权限
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
advapi32.OpenProcessToken.argtypes = (wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE))
advapi32.GetTokenInformation.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                         wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))
kernel32.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)

TOKEN_QUERY = 0x0008
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TokenElevation = 20


class _TOKEN_ELEVATION(ctypes.Structure):
    _fields_ = [("TokenIsElevated", wintypes.DWORD)]


def pid_elevated(pid: int) -> bool | None:
    """目标进程是否以管理员（提升权限）运行；查不到返回 None。"""
    if not pid:
        return None
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
    if not h:
        return None
    try:
        tok = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(h, TOKEN_QUERY, ctypes.byref(tok)):
            return None
        try:
            te = _TOKEN_ELEVATION()
            size = wintypes.DWORD()
            ok = advapi32.GetTokenInformation(tok, TokenElevation, ctypes.byref(te),
                                              ctypes.sizeof(te), ctypes.byref(size))
            return bool(te.TokenIsElevated) if ok else None
        finally:
            kernel32.CloseHandle(tok)
    finally:
        kernel32.CloseHandle(h)


def self_elevated() -> bool:
    return bool(pid_elevated(kernel32.GetCurrentProcessId()))


def relaunch_elevated() -> bool:
    """以管理员身份重启自己（会弹 UAC）。成功返回 True。"""
    import sys
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.ShellExecuteW.argtypes = (wintypes.HWND, ctypes.c_wchar_p, ctypes.c_wchar_p,
                                      ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_int)
    shell32.ShellExecuteW.restype = ctypes.c_void_p
    exe = sys.executable
    args = " ".join(f'"{a}"' for a in sys.argv)
    r = shell32.ShellExecuteW(None, "runas", exe, args, None, 1)
    return int(r or 0) > 32


# ---------------------------------------------------------------- 后台模式
# 窗口消息 + PrintWindow：不移动真实鼠标、不抢焦点，窗口被挡住也能跑。
# 前提：本进程权限 ≥ 目标窗口（UIPI），否则消息会被丢弃、PrintWindow 返回失败。

gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0201, 0x0202
WM_RBUTTONDOWN, WM_RBUTTONUP = 0x0204, 0x0205
WM_MBUTTONDOWN, WM_MBUTTONUP = 0x0207, 0x0208
WM_KEYDOWN, WM_KEYUP = 0x0100, 0x0101
MK_BUTTONS = {"left": 0x0001, "right": 0x0002, "middle": 0x0010}
BUTTON_MSGS = {
    "left": (WM_LBUTTONDOWN, WM_LBUTTONUP),
    "right": (WM_RBUTTONDOWN, WM_RBUTTONUP),
    "middle": (WM_MBUTTONDOWN, WM_MBUTTONUP),
}

user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.PostMessageW.restype = wintypes.BOOL
user32.GetDC.restype = wintypes.HDC
user32.GetDC.argtypes = (wintypes.HWND,)
user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
user32.PrintWindow.argtypes = (wintypes.HWND, wintypes.HDC, wintypes.UINT)
user32.PrintWindow.restype = wintypes.BOOL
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


def _lp(x: int, y: int) -> int:
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def post_mouse(hwnd: int, msg: int, x: int, y: int, wparam: int = 0) -> bool:
    return bool(user32.PostMessageW(hwnd, msg, wparam, _lp(x, y)))


def post_key(hwnd: int, vk: int, times: int = 1) -> None:
    import time as _t
    for _ in range(max(1, int(times))):
        user32.PostMessageW(hwnd, WM_KEYDOWN, vk, 1)
        _t.sleep(0.02)
        user32.PostMessageW(hwnd, WM_KEYUP, vk, 0xC0000001)
        _t.sleep(0.03)


class ClientCapture:
    """用 PrintWindow 抓窗口客户区（遮挡也行）。DC 复用，单帧约 5~10ms。"""

    def __init__(self, hwnd: int):
        self.hwnd = int(hwnd)
        self._hdc = None
        self._mem = None
        self._bmp = None
        self.size = (0, 0)

    def _print(self, w: int, h: int):
        """PrintWindow 抓一张 w×h（含边框，坐标原点在整个窗口左上角）。"""
        import numpy as np
        w, h = int(w), int(h)
        if w < 2 or h < 2:
            return None
        if self._mem is None or self.size != (w, h):
            self.close()
            self._hdc = user32.GetDC(self.hwnd)
            self._mem = gdi32.CreateCompatibleDC(self._hdc)
            self._bmp = gdi32.CreateCompatibleBitmap(self._hdc, w, h)
            gdi32.SelectObject(self._mem, self._bmp)
            self.size = (w, h)
        if not user32.PrintWindow(self.hwnd, self._mem, 2):
            # 失败就丢掉 DC，下次重建；顺便让调用方知道这一帧没抓到
            self.close()
            return None

        class _BMI(ctypes.Structure):
            _fields_ = [("biSize", wintypes.DWORD), ("biWidth", wintypes.LONG),
                        ("biHeight", wintypes.LONG), ("biPlanes", wintypes.WORD),
                        ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
                        ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", wintypes.LONG),
                        ("biYPelsPerMeter", wintypes.LONG), ("biClrUsed", wintypes.DWORD),
                        ("biClrImportant", wintypes.DWORD)]

        bi = _BMI()
        bi.biSize = ctypes.sizeof(_BMI)
        bi.biWidth, bi.biHeight = w, -h
        bi.biPlanes, bi.biBitCount = 1, 32
        buf = ctypes.create_string_buffer(w * h * 4)
        gdi32.GetDIBits(self._mem, self._bmp, 0, h, buf, ctypes.byref(bi), 0)
        return np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)[:, :, :3].copy()

    def grab(self, w: int, h: int):
        """抓客户区，返回 w×h。

        坑：PrintWindow 连标题栏和边框一起画，原点在整个窗口左上角，
        所以必须按整窗尺寸抓、再按客户区偏移裁掉边框——否则整张图会往下偏
        一个标题栏的高度，底边还会被切掉。
        """
        import numpy as np
        w, h = int(w), int(h)
        if w < 2 or h < 2:
            return None
        ox, oy, ww, wh = frame_offset(self.hwnd)
        if ww < w or wh < h:
            ox = oy = 0
            ww, wh = w, h
        img = self._print(ww, wh)
        if img is None:
            return None
        if ox == 0 and oy == 0 and (ww, wh) == (w, h):
            return img
        sub = img[oy:oy + h, ox:ox + w]
        if sub.shape[0] != h or sub.shape[1] != w:
            return self._print(w, h)     # 尺寸异常，退回直读
        return np.ascontiguousarray(sub)

    def close(self) -> None:
        try:
            if self._bmp:
                gdi32.DeleteObject(self._bmp)
            if self._mem:
                gdi32.DeleteDC(self._mem)
            if self._hdc:
                user32.ReleaseDC(self.hwnd, self._hdc)
        finally:
            self._hdc = self._mem = self._bmp = None
            self.size = (0, 0)


# ---------------------------------------------------------------- 鼠标键盘
def get_cursor_pos() -> tuple[int, int]:
    pt = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return (pt.x, pt.y)


def _send(*inputs: INPUT) -> None:
    n = len(inputs)
    arr = (INPUT * n)(*inputs)
    sent = user32.SendInput(n, arr, ctypes.sizeof(INPUT))
    if sent != n:
        err = ctypes.get_last_error()
        raise RuntimeError(
            f"输入注入失败(GetLastError={err})，可能是游戏以管理员身份运行，"
            f"请右键以管理员身份运行本助手。"
        )


def _mouse_input(flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.mi = MOUSEINPUT(dx, dy, data, flags, 0, INJECT_TAG)
    return inp


def move_cursor(x: int, y: int) -> None:
    """直接落到绝对坐标（无动画，供内部小步长使用）。"""
    vx, vy, vw, vh = virtual_screen()
    nx = int(round((x - vx) * 65535 / max(vw - 1, 1)))
    ny = int(round((y - vy) * 65535 / max(vh - 1, 1)))
    _send(_mouse_input(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny))


def settle_to(x: int, y: int, tries: int = 3, tolerance: int = 1) -> tuple[int, int]:
    """绝对定位会有 1~6px 的取整/系统误差，这里用相对微调补齐。"""
    for _ in range(tries):
        move_cursor(x, y)
        cx, cy = get_cursor_pos()
        dx, dy = x - cx, y - cy
        if abs(dx) <= tolerance and abs(dy) <= tolerance:
            return (cx, cy)
        _send(_mouse_input(MOUSEEVENTF_MOVE, dx, dy))
    return get_cursor_pos()


def mouse_down(button: str = "left") -> None:
    down, _ = BTN_FLAG[button]
    _send(_mouse_input(down))


def mouse_up(button: str = "left") -> None:
    _, up = BTN_FLAG[button]
    _send(_mouse_input(up))


def wheel(delta: int = -120) -> None:
    _send(_mouse_input(MOUSEEVENTF_WHEEL, 0, 0, delta))


_VK_NAMES = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "return": 0x0D, "shift": 0x10,
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "esc": 0x1B, "escape": 0x1B,
    "space": 0x20, "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "insert": 0x2D, "delete": 0x2E,
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73, "f5": 0x74, "f6": 0x75,
    "f7": 0x76, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
}


def vk_from_name(name: str) -> int | None:
    n = name.strip().lower()
    if not n:
        return None
    if n in _VK_NAMES:
        return _VK_NAMES[n]
    if len(n) == 1:
        if n.isalnum():
            return ord(n.upper())
        v = user32.VkKeyScanW(ord(n))
        if v != -1:
            return v & 0xFF
    return None


def key_down(vk: int) -> None:
    scan = user32.MapVirtualKeyW(vk, 0)
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(0, scan, KEYEVENTF_SCANCODE, 0, INJECT_TAG)
    _send(inp)


def key_up(vk: int) -> None:
    scan = user32.MapVirtualKeyW(vk, 0)
    inp = INPUT()
    inp.type = INPUT_KEYBOARD
    inp.ki = KEYBDINPUT(0, scan, KEYEVENTF_SCANCODE | KEYEVENTF_KEYUP, 0, INJECT_TAG)
    _send(inp)
