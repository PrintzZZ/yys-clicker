"""像人一样操作：曲线轨迹、变速、抖动、按压时长随机、偶尔停顿。

核心思路：真人点击有几个稳定特征——轨迹是带弧度的、速度先快后慢、
落点有 1~4px 偏差、按下到抬起有几十毫秒、两下之间间隔不均匀。
把这些都做成随机量，机器特征就基本消失了。
"""

from __future__ import annotations

import math
import random
import time

from . import winapi


# ---------------------------------------------------------------- 随机工具
def rand_delay(lo: float, hi: float) -> float:
    """区间内随机等待。

    严格落在 [lo, hi] 内——用户填了 11~13 秒，就绝不会冒出 14 秒。
    形状仍然是不均匀的：大多数时候在中间，偶尔贴近下界或上界。
    """
    lo, hi = min(lo, hi), max(lo, hi)
    span = hi - lo
    if span < 1e-9:
        return lo
    r = random.random()
    if r < 0.10:      # 10% 偏上界（"多看了两眼"）
        return random.uniform(lo + span * 0.75, hi)
    if r < 0.20:      # 10% 偏下界（"手快"）
        return random.uniform(lo, lo + span * 0.25)
    return random.triangular(lo, hi, lo + span / 2)


def clamp_into(pt: tuple[float, float], rect: tuple[int, int, int, int],
               inset: int = 1) -> tuple[int, int]:
    """把点夹到矩形内部（默认离边 1px），保证落点不会跑到区域外。"""
    x, y = pt
    bx, by, bw, bh = (int(v) for v in rect)
    if bw <= 2 * inset or bh <= 2 * inset:
        return (bx + bw // 2, by + bh // 2)
    x0, x1 = bx + inset, bx + bw - 1 - inset
    y0, y1 = by + inset, by + bh - 1 - inset
    return (int(max(x0, min(x1, round(x)))), int(max(y0, min(y1, round(y)))))


def rand_gauss_px(max_radius: float) -> float:
    """落点偏移量：高斯分布，绝大多数落在半径内。"""
    if max_radius <= 0:
        return 0.0
    v = abs(random.gauss(0, max_radius / 2.2))
    return min(v, max_radius)


# ---------------------------------------------------------------- 轨迹
def _bezier(p0, p1, p2, p3, t: float):
    u = 1 - t
    a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
    return (
        a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0],
        a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1],
    )


def _ease(t: float, power: float) -> float:
    """0→0、1→1 的单调缓动，power 越大越"起步猛、收尾慢"。"""
    tp = t ** power
    return tp / (tp + (1 - t) ** power)


def _controls(p0, p3):
    dx, dy = p3[0] - p0[0], p3[1] - p0[1]
    dist = math.hypot(dx, dy) or 1.0
    # 垂直方向扰动，让轨迹变成弧线
    nx, ny = -dy / dist, dx / dist
    amp = min(dist * random.uniform(0.10, 0.22), 90.0) * random.choice((-1, 1))
    k1, k2 = random.uniform(0.22, 0.36), random.uniform(0.66, 0.86)
    p1 = (p0[0] + dx * k1 + nx * amp * random.uniform(0.6, 1.0),
          p0[1] + dy * k1 + ny * amp * random.uniform(0.6, 1.0))
    p2 = (p0[0] + dx * k2 + nx * amp * random.uniform(-0.5, 0.4),
          p0[1] + dy * k2 + ny * amp * random.uniform(-0.5, 0.4))
    return p1, p2


def move_human(x: int, y: int, *, duration: float | None = None,
               tremor: float = 0.6, overshoot: bool = True) -> None:
    """带弧线、变速、微抖的鼠标移动。"""
    sx, sy = winapi.get_cursor_pos()
    dist = math.hypot(x - sx, y - sy)
    if dist < 1.5:
        winapi.move_cursor(x, y)
        return

    if duration is None:
        # 距离越远越久，但不是线性：真人约 0.35~0.9s
        base = 0.16 + dist / 2600.0
        duration = min(max(base * random.uniform(0.85, 1.35), 0.20), 0.95)

    # 先冲过头一点再修正（真人常见）
    if overshoot and dist > 130 and random.random() < 0.4:
        ux, uy = (x - sx) / dist, (y - sy) / dist
        over = random.uniform(4.0, 12.0)
        ox, oy = x + ux * over + random.uniform(-2, 2), y + uy * over + random.uniform(-2, 2)
        _walk((sx, sy), (ox, oy), duration * random.uniform(0.72, 0.86), 1.9, tremor)
        sx, sy = winapi.get_cursor_pos()
        _walk((sx, sy), (x, y), random.uniform(0.09, 0.17), 1.4, tremor * 0.5)
        winapi.settle_to(x, y, tries=2)
        return

    _walk((sx, sy), (x, y), duration, random.uniform(1.6, 2.5), tremor)
    winapi.settle_to(x, y, tries=2)


def _walk(p0, p3, duration: float, power: float, tremor: float) -> None:
    steps = max(8, int(duration / 0.009))
    dt = duration / steps
    p1, p2 = _controls(p0, p3)
    # 每个点之间略微不匀速，模拟手部微颤
    for i in range(1, steps + 1):
        t = _ease(i / steps, power)
        px, py = _bezier(p0, p1, p2, p3, t)
        jx = random.gauss(0, tremor) if i < steps else 0.0
        jy = random.gauss(0, tremor) if i < steps else 0.0
        winapi.move_cursor(int(round(px + jx)), int(round(py + jy)))
        time.sleep(dt * random.uniform(0.75, 1.3))


def click_human(x: int, y: int, *, button: str = "left",
                jitter_px: float = 2.0, hold: tuple[float, float] = (0.045, 0.13),
                pre_delay: tuple[float, float] = (0.06, 0.22),
                bounds: tuple[int, int, int, int] | None = None) -> tuple[int, int]:
    """人味点击，返回实际落点。

    bounds 给定时，抖动和定位残差都会被夹回这个矩形里（区域点击必须保证落在框内）。
    """
    tx = x + random.gauss(0, jitter_px / 2.2) if jitter_px > 0 else x
    ty = y + random.gauss(0, jitter_px / 2.2) if jitter_px > 0 else y
    if jitter_px > 0:
        tx = max(x - jitter_px, min(x + jitter_px, tx))
        ty = max(y - jitter_px, min(y + jitter_px, ty))
    tx, ty = int(round(tx)), int(round(ty))
    if bounds:
        tx, ty = clamp_into((tx, ty), bounds)

    move_human(tx, ty)

    # 绝对定位会有几像素残差，飘出区域就再拉回来
    if bounds:
        cx, cy = winapi.get_cursor_pos()
        cx2, cy2 = clamp_into((cx, cy), bounds)
        if (cx2, cy2) != (cx, cy):
            winapi.settle_to(cx2, cy2, tries=2)

    time.sleep(rand_delay(*pre_delay))
    winapi.mouse_down(button)
    time.sleep(rand_delay(*hold))
    winapi.mouse_up(button)
    return winapi.get_cursor_pos()


def drag_human(x1: int, y1: int, x2: int, y2: int, *, duration: float | None = None,
               jitter: float = 1.2, hold: tuple[float, float] = (0.05, 0.11)) -> tuple[int, int]:
    """按住拖拽（横向滑页那种）：先落位、按住、带弧度匀速滑过去、再松手。"""
    sx = int(round(x1 + (random.gauss(0, jitter / 2.2) if jitter else 0)))
    sy = int(round(y1 + (random.gauss(0, jitter / 2.2) if jitter else 0)))
    move_human(sx, sy)
    time.sleep(rand_delay(0.08, 0.20))
    sx, sy = winapi.get_cursor_pos()

    tx = int(round(x2 + (random.gauss(0, jitter) if jitter else 0)))
    ty = int(round(y2 + (random.gauss(0, jitter) if jitter else 0)))
    dist = math.hypot(tx - sx, ty - sy) or 1.0
    if duration is None:
        duration = min(max(0.18 + dist / 3200.0, 0.22), 0.7)

    winapi.mouse_down()
    time.sleep(rand_delay(0.04, 0.09))

    steps = max(12, int(duration / 0.010))
    dt = duration / steps
    dx, dy = tx - sx, ty - sy
    nx, ny = -dy / dist, dx / dist
    amp = min(dist * random.uniform(0.02, 0.06), 26.0) * random.choice((-1, 1))
    p1 = (sx + dx * 0.33 + nx * amp, sy + dy * 0.33 + ny * amp)
    p2 = (sx + dx * 0.67 + nx * amp * 0.4, sy + dy * 0.67 + ny * amp * 0.4)
    power = random.uniform(1.5, 2.2)
    for i in range(1, steps + 1):
        t = _ease(i / steps, power)
        px, py = _bezier((sx, sy), p1, p2, (tx, ty), t)
        winapi.move_cursor(int(round(px + random.gauss(0, 0.4))),
                           int(round(py + random.gauss(0, 0.4))))
        time.sleep(dt * random.uniform(0.8, 1.15))

    time.sleep(rand_delay(*hold))
    winapi.mouse_up()
    return winapi.get_cursor_pos()


def post_click_human(hwnd: int, x: int, y: int, *, button: str = "left",
                     jitter_px: float = 2.0,
                     hold: tuple[float, float] = (0.045, 0.13),
                     pre_delay: tuple[float, float] = (0.06, 0.22),
                     bounds: tuple[int, int, int, int] | None = None) -> tuple[int, int]:
    """后台点击：只发窗口消息，不动真实鼠标。

    拟人化只剩时间维度（没人能看见轨迹），所以抖动、按住时长、反应时间照旧随机。
    """
    tx = x + random.gauss(0, jitter_px / 2.2) if jitter_px > 0 else x
    ty = y + random.gauss(0, jitter_px / 2.2) if jitter_px > 0 else y
    if jitter_px > 0:
        tx = max(x - jitter_px, min(x + jitter_px, tx))
        ty = max(y - jitter_px, min(y + jitter_px, ty))
    tx, ty = int(round(tx)), int(round(ty))
    if bounds:
        tx, ty = clamp_into((tx, ty), bounds)

    down, up = winapi.BUTTON_MSGS.get(button, winapi.BUTTON_MSGS["left"])
    winapi.post_mouse(hwnd, winapi.WM_MOUSEMOVE, tx, ty)
    time.sleep(rand_delay(*pre_delay))
    winapi.post_mouse(hwnd, down, tx, ty, winapi.MK_BUTTONS.get(button, 0x0001))
    time.sleep(rand_delay(*hold))
    winapi.post_mouse(hwnd, up, tx, ty)
    return (tx, ty)


def post_drag_human(hwnd: int, x1: int, y1: int, x2: int, y2: int, *,
                    duration: float | None = None, jitter: float = 1.2) -> tuple[int, int]:
    """后台拖拽：按下 → 一串带弧线的移动消息 → 抬起。"""
    sx = int(round(x1 + (random.gauss(0, jitter / 2.2) if jitter else 0)))
    sy = int(round(y1 + (random.gauss(0, jitter / 2.2) if jitter else 0)))
    tx = int(round(x2 + (random.gauss(0, jitter) if jitter else 0)))
    ty = int(round(y2 + (random.gauss(0, jitter) if jitter else 0)))
    dist = math.hypot(tx - sx, ty - sy) or 1.0
    if duration is None:
        duration = min(max(0.18 + dist / 3200.0, 0.22), 0.7)

    winapi.post_mouse(hwnd, winapi.WM_MOUSEMOVE, sx, sy)
    time.sleep(rand_delay(0.06, 0.16))
    winapi.post_mouse(hwnd, winapi.WM_LBUTTONDOWN, sx, sy, 0x0001)
    time.sleep(rand_delay(0.04, 0.09))

    steps = max(12, int(duration / 0.016))
    dt = duration / steps
    dx, dy = tx - sx, ty - sy
    nx, ny = -dy / dist, dx / dist
    amp = min(dist * random.uniform(0.02, 0.06), 26.0) * random.choice((-1, 1))
    p1 = (sx + dx * 0.33 + nx * amp, sy + dy * 0.33 + ny * amp)
    p2 = (sx + dx * 0.67 + nx * amp * 0.4, sy + dy * 0.67 + ny * amp * 0.4)
    power = random.uniform(1.5, 2.2)
    for i in range(1, steps + 1):
        t = _ease(i / steps, power)
        px, py = _bezier((sx, sy), p1, p2, (tx, ty), t)
        winapi.post_mouse(hwnd, winapi.WM_MOUSEMOVE,
                          int(round(px + random.gauss(0, 0.4))),
                          int(round(py + random.gauss(0, 0.4))), 0x0001)
        time.sleep(dt * random.uniform(0.8, 1.15))

    time.sleep(rand_delay(0.05, 0.11))
    winapi.post_mouse(hwnd, winapi.WM_LBUTTONUP, tx, ty)
    return (tx, ty)


def key_tap_human(key: str, times: int = 1) -> None:
    vk = winapi.vk_from_name(key)
    if vk is None:
        raise ValueError(f"不认识的按键：{key}")
    for _ in range(max(1, times)):
        time.sleep(rand_delay(0.05, 0.16))
        winapi.key_down(vk)
        time.sleep(rand_delay(0.05, 0.11))
        winapi.key_up(vk)
        time.sleep(rand_delay(0.06, 0.18))


def idle_stretch() -> None:
    """偶尔的"换手/发呆"：长时间无人值守时很有用。"""
    time.sleep(random.uniform(1.2, 3.6))
