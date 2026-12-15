"""全局输入监视：录制鼠标/键盘 + 全局热键 + 用户手动的"紧急刹车"。

用 SetWindowsHookEx(WH_MOUSE_LL / WH_KEYBOARD_LL) 实现，比第三方库更可控：
可以读取 dwExtraInfo / LLMHF_INJECTED，从而把自己注入的事件过滤掉。
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from typing import Callable

from . import winapi

user32 = winapi.user32
kernel32 = winapi.kernel32

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

WH_MOUSE_LL = 14
WH_KEYBOARD_LL = 13
WM_QUIT = 0x0012
WM_HOTKEY = 0x0312
WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN = 0x0201, 0x0204, 0x0207
WM_KEYDOWN, WM_SYSKEYDOWN = 0x0100, 0x0104
LLMHF_INJECTED = 0x00000001
LLKHF_INJECTED = 0x00000010
MOD_NOREPEAT = 0x4000

user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.SetWindowsHookExW.argtypes = (ctypes.c_int, HOOKPROC, ctypes.c_void_p, wintypes.DWORD)
user32.CallNextHookEx.restype = LRESULT
user32.CallNextHookEx.argtypes = (ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
user32.UnhookWindowsHookEx.argtypes = (ctypes.c_void_p,)
user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), ctypes.c_void_p, wintypes.UINT, wintypes.UINT)
user32.GetMessageW.restype = ctypes.c_int
user32.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.RegisterHotKey.argtypes = (ctypes.c_void_p, ctypes.c_int, wintypes.UINT, wintypes.UINT)
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = (ctypes.c_void_p, ctypes.c_int)
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

# 热键表：F8 录制、F9 运行、F10 停止、F12 紧急停
HOTKEYS = [
    (0x77, "record_toggle", "F8"),
    (0x78, "run", "F9"),
    (0x79, "stop", "F10"),
    (0x7B, "panic", "F12"),
]


class GlobalMonitor:
    """一个后台线程里装钩子 + 注册热键，通过回调把事件抛给 UI。"""

    def __init__(self,
                 on_hotkey: Callable[[str, str], None] | None = None,
                 on_mouse_down: Callable[[int, int, str], None] | None = None,
                 on_key_down: Callable[[int], None] | None = None):
        self.on_hotkey = on_hotkey
        self.on_mouse_down = on_mouse_down
        self.on_key_down = on_key_down

        self.recording = False
        # 用户(真人)最后一次按鼠标/按键的时间，用于播放时自动刹车
        self.last_user_input = 0.0
        self.hotkey_ok: dict[str, bool] = {}
        self.hook_ok = False
        self.hook_error = 0

        self._thread: threading.Thread | None = None
        self._tid = 0
        self._mouse_hook = None
        self._kbd_hook = None
        self._mouse_proc = HOOKPROC(self._on_mouse)
        self._kbd_proc = HOOKPROC(self._on_key)
        self._running = False
        self._self_pid = kernel32.GetCurrentProcessId()

    # ------------------------------------------------------------ 生命周期
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="input-monitor", daemon=True)
        self._thread.start()
        # 等钩子装好
        for _ in range(50):
            if self._mouse_hook:
                break
            time.sleep(0.02)

    def stop(self) -> None:
        self._running = False
        if self._tid:
            user32.PostThreadMessageW(self._tid, WM_QUIT, 0, 0)
        if self._thread:
            self._thread.join(timeout=1.0)
        self._thread = None

    # ------------------------------------------------------------ 线程主体
    def _loop(self) -> None:
        self._tid = kernel32.GetCurrentThreadId()
        hmod = kernel32.GetModuleHandleW(None)
        self._mouse_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._mouse_proc, hmod, 0)
        if not self._mouse_hook:
            self.hook_error = ctypes.get_last_error()
        self._kbd_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kbd_proc, hmod, 0)
        if not self._kbd_hook and not self.hook_error:
            self.hook_error = ctypes.get_last_error()
        self.hook_ok = bool(self._mouse_hook)

        for vk, name, label in HOTKEYS:
            ok = bool(user32.RegisterHotKey(None, vk, MOD_NOREPEAT, vk))
            self.hotkey_ok[label] = ok

        msg = wintypes.MSG()
        try:
            while self._running:
                r = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if r == 0 or r == -1:
                    break
                if msg.message == WM_HOTKEY:
                    name = next((n for vk, n, _ in HOTKEYS if vk == int(msg.wParam)), None)
                    label = next((l for vk, _, l in HOTKEYS if vk == int(msg.wParam)), "")
                    if name and self.on_hotkey:
                        try:
                            self.on_hotkey(name, label)
                        except Exception:
                            pass
                    continue
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            for vk, _, _ in HOTKEYS:
                try:
                    user32.UnregisterHotKey(None, vk)
                except Exception:
                    pass
            for h in (self._mouse_hook, self._kbd_hook):
                if h:
                    try:
                        user32.UnhookWindowsHookEx(h)
                    except Exception:
                        pass
            self._mouse_hook = self._kbd_hook = None

    # ------------------------------------------------------------ 钩子
    def _on_mouse(self, n_code, w_param, l_param):
        if n_code >= 0:
            try:
                info = ctypes.cast(l_param, ctypes.POINTER(winapi.MSLLHOOKSTRUCT)).contents
                if not (info.flags & LLMHF_INJECTED):
                    if w_param in (WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN):
                        self.last_user_input = time.perf_counter()
                        if self.recording and self.on_mouse_down:
                            btn = {WM_LBUTTONDOWN: "left",
                                   WM_RBUTTONDOWN: "right",
                                   WM_MBUTTONDOWN: "middle"}[w_param]
                            # 点在自己 UI 上不记录
                            if winapi.pid_at_point(info.pt.x, info.pt.y) != self._self_pid:
                                self.on_mouse_down(int(info.pt.x), int(info.pt.y), btn)
            except Exception:
                pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)

    def _on_key(self, n_code, w_param, l_param):
        if n_code >= 0:
            try:
                info = ctypes.cast(l_param, ctypes.POINTER(winapi.KBDLLHOOKSTRUCT)).contents
                if not (info.flags & LLKHF_INJECTED) and w_param in (WM_KEYDOWN, WM_SYSKEYDOWN):
                    self.last_user_input = time.perf_counter()
                    if self.recording and self.on_key_down:
                        self.on_key_down(int(info.vkCode))
            except Exception:
                pass
        return user32.CallNextHookEx(None, n_code, w_param, l_param)
