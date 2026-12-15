"""环境自检：依赖、DPI、截屏、模板匹配、热键。出问题时先跑这个。"""

from __future__ import annotations

import ctypes
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

OK, BAD = "[ OK ]", "[FAIL]"


def check(label: str, cond: bool, detail: str = "") -> bool:
    print(f"{OK if cond else BAD} {label}{('  ' + detail) if detail else ''}")
    return cond


def main() -> int:
    print("=== 阴阳师点击助手 · 环境自检 ===\n")
    good = True
    good &= check("Python 版本", sys.version_info >= (3, 10), sys.version.split()[0])

    mods = {}
    for name, label in (("PySide6", "界面库 PySide6"), ("cv2", "图像识别 OpenCV"),
                        ("numpy", "数值计算 NumPy"), ("mss", "截屏 mss")):
        try:
            mod = __import__(name)
            mods[name] = mod
            ver = getattr(mod, "__version__", "")
            good &= check(label, True, ver)
        except ImportError:
            good &= check(label, False, "未安装，请运行 启动.bat 或 pip install -r requirements.txt")
    if not good:
        return 1

    from yys import winapi, vision
    winapi.enable_dpi_awareness()
    vx, vy, vw, vh = winapi.virtual_screen()
    check("屏幕", vw > 0 and vh > 0, f"{vw}×{vh} @({vx},{vy})  系统DPI={winapi.user32.GetDpiForSystem()}")
    check("输入结构体尺寸", ctypes.sizeof(winapi.INPUT) == 40, f"{ctypes.sizeof(winapi.INPUT)} bytes")

    try:
        img = vision.grab((0, 0, 120, 80))
        check("屏幕截取", img.shape == (80, 120, 3), str(img.shape))
        vision.save_template(os.path.join(os.path.dirname(__file__), "_sc.png"), img)
        tpl = vision.load_template(os.path.join(os.path.dirname(__file__), "_sc.png"))
        os.remove(os.path.join(os.path.dirname(__file__), "_sc.png"))
        m = vision.match_templates(img, tpl, 0.9, (1.0,))
        check("模板匹配", bool(m and m.score > 0.99), f"score={m.score if m else 0:.3f}")
    except Exception as e:  # noqa: BLE001
        good &= check("截屏/匹配", False, repr(e))

    wins = winapi.list_windows()
    check("窗口枚举", True, f"可见窗口 {len(wins)} 个")
    for w in wins[:8]:
        print(f"        {w.title[:40]:42s} {w.rect[2]}×{w.rect[3]}")

    try:
        p = winapi.get_cursor_pos()
        winapi.move_cursor(p[0] + 30, p[1])
        q = winapi.get_cursor_pos()
        winapi.settle_to(*p)
        check("鼠标定位", abs(q[0] - p[0] - 30) <= 3, f"{p} → {q}")
    except Exception as e:  # noqa: BLE001
        good &= check("鼠标定位", False, repr(e))

    print("\n结论：" + ("一切正常，可以直接开用。" if good else "上面标 FAIL 的项需要处理，详见 README 的「常见问题」。"))
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main())
