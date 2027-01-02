"""流程执行器：跑在独立线程里，可随时中止。"""

from __future__ import annotations

import os
import random
import threading
import time
from typing import Callable

from . import human, vision, winapi
from .steps import Script, Step


class Abort(Exception):
    pass


class Runner(threading.Thread):
    def __init__(self, script: Script, templates_dir: str, *,
                 on_log: Callable[[str], None] | None = None,
                 on_step: Callable[[int], None] | None = None,
                 on_done: Callable[[str], None] | None = None,
                 activate_window: bool = True,
                 guard_user_input: bool = True,
                 monitor=None):
        super().__init__(daemon=True, name="yys-runner")
        self.script = script
        self.templates_dir = templates_dir
        self.on_log = on_log or (lambda m: None)
        self.on_step = on_step or (lambda i: None)
        self.on_done = on_done or (lambda m: None)
        self.activate_window = activate_window
        self.guard_user_input = guard_user_input
        self.monitor = monitor

        self._stop = threading.Event()
        self._t_start = 0.0
        self._warned_focus = False
        self._warned_capture = False
        self._backtracks = 0
        self._win: winapi.WindowInfo | None = None
        self._tpl_cache: dict[str, tuple[float, object]] = {}
        self._origin = (0, 0)
        self._size = (0, 0)
        self.bg = False
        self._cap: winapi.ClientCapture | None = None

    # ------------------------------------------------------------ 控制
    def stop(self) -> None:
        self._stop.set()

    def _sleep(self, seconds: float) -> None:
        if seconds > 0 and self._stop.wait(seconds):
            raise Abort()

    def _check(self) -> None:
        if self._stop.is_set():
            raise Abort()

    # ------------------------------------------------------------ 坐标
    def _refresh_window(self) -> None:
        title = self.script.window_title
        if not title:
            self._win = None
            self._origin = (0, 0)
            self._size = (0, 0)
            return
        win = winapi.find_window(title)
        if win is None:
            raise Abort(f"找不到窗口：{title}，请确认游戏已启动")
        self._win = win
        self._origin = (win.rect[0], win.rect[1])
        self._size = (win.rect[2], win.rect[3])

    def _to_screen(self, x: int, y: int) -> tuple[int, int]:
        if self.bg:                      # 后台模式：全程用窗口客户区坐标
            return (int(x), int(y))
        if self.script.coord_mode == "window" and self._win is not None:
            return (self._origin[0] + int(x), self._origin[1] + int(y))
        return (int(x), int(y))

    def _region_of(self, step: Step) -> tuple[int, int, int, int]:
        """识图区域换算到屏幕绝对坐标；没指定就用窗口客户区，再不行用全屏。"""
        if step.region and len(step.region) == 4:
            return self._rect_abs(step.region)
        if self._win is not None:
            return self._win.rect
        return winapi.virtual_screen()

    def _rect_abs(self, rect: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        rx, ry, rw, rh = (int(v) for v in rect)
        if self.bg:
            return (rx, ry, rw, rh)
        if self.script.coord_mode == "window" and self._win is not None:
            return (self._origin[0] + rx, self._origin[1] + ry, rw, rh)
        return (rx, ry, rw, rh)

    def _region_rect(self, region) -> tuple[int, int, int, int]:
        """落点/搜索区域的矩形（跟随当前模式的坐标系）。"""
        if region and len(region) == 4 and region[2] > 4 and region[3] > 4:
            return self._rect_abs(region)
        if self._win is not None:
            if self.bg:
                return (0, 0, self._win.rect[2], self._win.rect[3])
            return self._win.rect
        return winapi.virtual_screen()

    def _random_point(self, region, margin: int):
        """在区域里随机取一点，同时把区域本身返回，用于把落点夹在框内。"""
        rect = self._region_rect(region)
        x, y, w, h = rect
        mg = max(0, min(int(margin), min(w, h) // 2 - 1))
        return (random.randint(x + mg, x + w - mg), random.randint(y + mg, y + h - mg)), rect

    def _click_target(self, step: Step, m: vision.Match):
        """认到图之后，真正要点的位置；第二个返回值是落点区域（没有则 None）。"""
        if step.target == "point":
            return self._to_screen(step.click_x, step.click_y), None
        if step.target == "random":
            pt, rect = self._random_point(step.target_region, step.margin)
            return pt, rect
        cx, cy = m.center
        return (cx + int(step.offset[0]), cy + int(step.offset[1])), None

    def _load_template_path(self, name: str):
        path = name if os.path.isabs(name) else os.path.join(self.templates_dir, name)
        if not path or not os.path.isfile(path):
            return None
        st = os.path.getmtime(path)
        cached = self._tpl_cache.get(path)
        if cached and cached[0] == st:
            return cached[1]
        img = vision.load_template(path)
        if img is not None:
            self._tpl_cache[path] = (st, img)
        return img

    @staticmethod
    def _scales(text: str) -> tuple[float, ...]:
        out = []
        for part in (text or "").split(","):
            try:
                out.append(float(part.strip()))
            except ValueError:
                continue
        return tuple(out) or (1.0,)

    # ------------------------------------------------------------ 主流程
    def run(self) -> None:
        reason = "完成"
        self._t_start = time.perf_counter()
        try:
            self._refresh_window()
            self.bg = bool(self.script.bg_mode) and self._win is not None
            if self.bg:
                self._cap = winapi.ClientCapture(self._win.hwnd)
                self.on_log("  后台模式：窗口消息输入 + PrintWindow 抓图，不碰真实鼠标")
            if self.activate_window and self._win is not None and not self.bg:
                winapi.bring_to_front(self._win.hwnd)
                self._sleep(human.rand_delay(0.35, 0.7))

            total = max(1, int(self.script.loops))
            n = len(self.script.steps)
            for loop_idx in range(total):
                self._check()
                self.on_log(f"—— 第 {loop_idx + 1}/{total} 轮 ——")
                self._backtracks = 0
                frames: list[dict] = []      # 循环栈：{idx 循环开始下标, iter 第几次, t0 本轮开始时刻}
                i = 0
                while i < n:
                    step = self.script.steps[i]
                    self._check()
                    self.on_step(i)
                    self._refresh_window()
                    self._ensure_front()
                    self._guard()

                    if step.type == "loop_start":
                        frames.append({"idx": i, "iter": 1, "t0": time.perf_counter()})
                        self.on_log(f"  [{i + 1}] 循环开始：{step.summary()}（第 1 次）")
                        i += 1
                        continue

                    if step.type == "loop_end":
                        if not frames or frames[-1]["idx"] >= i:
                            self.on_log(f"  [{i + 1}] 循环结束前面没有对应的「循环开始」，跳过")
                            i += 1
                            continue
                        fr = frames[-1]
                        ls_i = fr["idx"]
                        ls = self.script.steps[ls_i]
                        # 1) 结束标志：每轮结束时查一次，命中就退出循环
                        hit = self._loop_flag_hit(ls)
                        if hit is not None:
                            name, score = hit
                            self.on_log(f"  [{i + 1}] 出现结束标志 {name} {score:.3f}"
                                        f" → 循环结束（共 {fr['iter']} 次）")
                            frames.pop()
                            i += 1
                            continue
                        cnt = max(0, int(ls.loop_count))
                        if cnt <= 0 and not ls.candidate_list():
                            self.on_log("  ⚠ 循环既没有次数上限也没有结束标志，只走一遍")
                            frames.pop()
                            i += 1
                            continue
                        if cnt > 0 and fr["iter"] >= cnt:
                            self.on_log(f"  [{i + 1}] 已完成 {fr['iter']}/{cnt} 次 → 循环结束")
                            frames.pop()
                            i += 1
                            continue
                        # 2) 下一轮：间隔按「本轮开始到下一轮开始」的最短周期算
                        period = human.rand_delay(*ls.loop_interval)
                        elapsed = time.perf_counter() - fr["t0"]
                        wait = period - elapsed
                        if wait > 0:
                            self.on_log(f"  [{i + 1}] 第 {fr['iter'] + 1} 次循环（等 {wait:.2f}s）")
                            mark = time.perf_counter()
                            self._sleep(wait)
                            self._guard_since(mark)
                        else:
                            self.on_log(f"  [{i + 1}] 第 {fr['iter'] + 1} 次循环"
                                        f"（本轮动作已用 {elapsed:.2f}s，不再等）")
                        fr["iter"] += 1
                        fr["t0"] = time.perf_counter()
                        i = ls_i + 1
                        continue

                    ok = self._exec(step, i + 1)
                    resume = None
                    if not ok and step.type == "image":
                        ok, resume = self._on_image_fail(step, i + 1)
                    if resume is not None:
                        i = resume          # 退回重试成功：从那儿接着往下跑
                        continue
                    if not ok:
                        self.on_log(f"  第 {i + 1} 步跳过")

                    if i < n - 1 or loop_idx < total - 1:
                        self._sleep(human.rand_delay(*step.delay))
                    i += 1

                if frames:
                    self.on_log("  ⚠ 「循环开始」没有配对的「循环结束」，循环只走了一遍")

                if loop_idx < total - 1:
                    wait = human.rand_delay(*self.script.loop_delay)
                    self.on_log(f"—— 轮次间隔 {wait:.1f}s ——")
                    self._sleep(wait)
            # 收尾：把鼠标留在原地，避免可疑的归位动作
        except Abort as e:
            reason = f"已停止（{e}）" if str(e) else "已停止"
        except Exception as e:  # noqa: BLE001
            reason = f"出错：{type(e).__name__}: {e}"
            self.on_log(reason)
        finally:
            if self._cap is not None:
                self._cap.close()
                self._cap = None
            self.on_done(reason)

    def _ensure_front(self) -> None:
        """游戏不在前台时，点击会落到别的窗口上，每步前确认一次。后台模式不需要。"""
        if self.bg or not self.activate_window or self._win is None:
            return
        if winapi.foreground_hwnd() == self._win.hwnd:
            return
        winapi.bring_to_front(self._win.hwnd)
        self._sleep(human.rand_delay(0.12, 0.28))
        if winapi.foreground_hwnd() != self._win.hwnd and not self._warned_focus:
            self._warned_focus = True
            self.on_log("  ⚠ 游戏窗口没能切到前台，点击可能落到别的窗口上")

    def _guard(self) -> None:
        """用户自己动了鼠标/键盘就停下来——既防打架，也是最快的紧急停止。"""
        if not self.guard_user_input or self.monitor is None:
            return
        if time.perf_counter() - self._t_start < 1.0:  # 刚点完"运行"按钮的宽限期
            return
        last = getattr(self.monitor, "last_user_input", 0.0)
        if last and time.perf_counter() - last < 0.35:
            raise Abort("检测到手动操作")

    def _guard_since(self, mark: float) -> None:
        """睡完再查一次：睡的过程中用户动过鼠标/键盘，也要停。"""
        if not self.guard_user_input or self.monitor is None:
            return
        last = getattr(self.monitor, "last_user_input", 0.0)
        if last and last >= mark:
            raise Abort("检测到手动操作")

    def _loop_flag_hit(self, loop_step: Step):
        """循环的结束标志：当前画面里命中任一张候选图就返回 (文件名, 分数)。"""
        cands = loop_step.candidate_list()
        if not cands:
            return None
        scales = self._scales(loop_step.scales)
        frame = self._frame() if self.bg else None
        for c in cands:
            tpl = self._load_template_path(c["file"])
            if tpl is None:
                continue
            rect = self._expand_if_tight(self._region_rect(c["region"]), tpl)
            m = self._find(tpl, rect, c["threshold"], scales, frame)
            if m is not None:
                return os.path.basename(c["file"]), m.score
        return None

    # ------------------------------------------------------------ 单步
    def _on_image_fail(self, step: Step, idx: int):
        """识图超时之后怎么办。返回 (是否算过, 从哪一步接着跑)

        - `abort`：直接停下等人
        - `retry`：重试几次 → 还不行就（可选）退回上一个识图步骤重点一次；
          那个步骤一旦命中，就**从它后面那一步接着跑**（中间那些等待/点击/
          识图都会正常再走一遍），而不是直接跳到失败的这一步
        - 仍不行：跳过这一步，流程继续往下走
        """
        if step.on_fail == "abort":
            raise Abort(f"第 {idx} 步识图未命中，已停止")
        if step.on_fail == "skip":
            return False, None

        for k in range(max(0, int(step.retries))):
            self._check()
            self.on_log(f"  第 {idx} 步未命中，重试 {k + 1}/{step.retries}")
            self._sleep(human.rand_delay(0.4, 0.9))
            if self._exec(step, idx):
                return True, None

        if step.retry_prev:
            back = self._retry_previous_image(idx)
            if back is not None:
                return True, back

        self.on_log(f"  第 {idx} 步重试 {step.retries} 次仍未命中，跳过这一步继续")
        return False, None

    def _retry_previous_image(self, idx: int) -> int | None:
        """重跑当前步骤之前最近的识图步骤；命中就返回"它后一步"的下标。"""
        prev_i = -1
        for k in range(idx - 2, -1, -1):
            if self.script.steps[k].type == "image":
                prev_i = k
                break
        if prev_i < 0:
            self.on_log("  （前面没有别的识图步骤，无处可退）")
            return None
        if self._backtracks >= 3:
            self.on_log("  ⚠ 已经退回重试 3 次，不再回退")
            return None

        self._backtracks += 1
        prev = self.script.steps[prev_i]
        self._check()
        self.on_log(f"  退回第 {prev_i + 1} 步识图（{prev.summary()}）")
        try:
            ok = self._exec(prev, prev_i + 1)
        except Abort:
            raise
        except Exception as e:  # noqa: BLE001
            self.on_log(f"  退回重试出错：{type(e).__name__}: {e}")
            return None
        if not ok:
            self.on_log(f"  第 {prev_i + 1} 步也没认到，可能画面已经不在预期位置")
            return None

        self._sleep(human.rand_delay(*prev.delay))
        self.on_log(f"  第 {prev_i + 1} 步已命中 → 从第 {prev_i + 2} 步接着跑")
        return prev_i + 1

    def _click(self, x: int, y: int, button: str, jitter: float, bounds=None):
        """按当前模式点击：后台发窗口消息，前台走 SendInput。"""
        if self.bg and self._win is not None:
            return human.post_click_human(self._win.hwnd, x, y, button=button,
                                          jitter_px=jitter, bounds=bounds)
        return human.click_human(x, y, button=button, jitter_px=jitter, bounds=bounds)

    def _exec(self, step: Step, idx: int) -> bool:
        if step.type == "click":
            tag = "后台" if self.bg else ""
            if step.click_mode == "region":
                (x, y), rect = self._random_point(step.target_region, step.margin)
                px, py = self._click(x, y, step.button, step.jitter, rect)
                self.on_log(f"  [{idx}] {tag}区域随机点 ({px},{py})")
                return True
            x, y = self._to_screen(step.x, step.y)
            px, py = self._click(x, y, step.button, step.jitter)
            self.on_log(f"  [{idx}] {tag}点击 ({step.x},{step.y}) → 实际 ({px},{py})")
            return True

        if step.type == "key":
            if self.bg and self._win is not None:
                vk = winapi.vk_from_name(step.key)
                if vk is None:
                    self.on_log(f"  [{idx}] 后台模式不支持按键 {step.key}，已跳过")
                    return False
                winapi.post_key(self._win.hwnd, vk, step.times)
                self.on_log(f"  [{idx}] 后台按键 {step.key} ×{step.times}（窗口消息）")
                return True
            human.key_tap_human(step.key, step.times)
            self.on_log(f"  [{idx}] 按键 {step.key} ×{step.times}")
            return True

        if step.type == "wait":
            secs = human.rand_delay(*step.duration)
            self.on_log(f"  [{idx}] 等待 {secs:.1f}s")
            self._sleep(secs)
            return True

        if step.type == "drag":
            x1, y1 = self._to_screen(step.x, step.y)
            x2, y2 = self._to_screen(step.x2, step.y2)
            dur = human.rand_delay(*step.duration)
            if self.bg and self._win is not None:
                px, py = human.post_drag_human(self._win.hwnd, x1, y1, x2, y2, duration=dur)
                tag = "后台"
            else:
                px, py = human.drag_human(x1, y1, x2, y2, duration=dur)
                tag = ""
            self.on_log(f"  [{idx}] {tag}拖拽 ({step.x},{step.y}) → ({step.x2},{step.y2}) "
                        f"{dur:.2f}s，松手于 ({px},{py})")
            return True

        if step.type == "image":
            return self._exec_image(step, idx)

        self.on_log(f"  [{idx}] 未知步骤类型 {step.type}")
        return False

    def _expand_if_tight(self, rect: tuple[int, int, int, int], tpl) -> tuple[int, int, int, int]:
        """搜索区如果和模板一样大，说明是旧流程（框多大搜多大），补点余量，
        否则图像只要偏 1px 就匹配不上。"""
        th, tw = tpl.shape[:2]
        if abs(rect[2] - tw) > 3 or abs(rect[3] - th) > 3:
            return rect
        pad = 18
        x, y, w, h = rect[0] - pad, rect[1] - pad, rect[2] + pad * 2, rect[3] + pad * 2
        if self._win is not None:
            if self.bg:
                cx, cy, cw, ch = 0, 0, self._win.rect[2], self._win.rect[3]
            else:
                cx, cy, cw, ch = self._win.rect
            x2, y2 = min(x + w, cx + cw), min(y + h, cy + ch)
            x, y = max(x, cx), max(y, cy)
            w, h = max(8, x2 - x), max(8, y2 - y)
        return (x, y, w, h)

    def _frame(self):
        """后台模式：整幅客户区抓一帧，一轮轮询只抓一次。"""
        if self._cap is None or self._win is None:
            return None
        frame = self._cap.grab(self._win.rect[2], self._win.rect[3])
        if frame is None and not self._warned_capture:
            self._warned_capture = True
            self.on_log("  ⚠ 后台抓图失败（PrintWindow 返回空）。"
                        "窗口被最小化？或这个窗口拒绝 WM_PRINT。"
                        "可点「看后台画面」确认。")
        return frame

    def _find(self, tpl, rect, threshold, scales, frame=None):
        if self.bg:
            if frame is None:
                frame = self._frame()
            if frame is None:
                return None
            return vision.match_in(frame, tpl, rect, threshold, scales)
        return vision.find_on_screen(tpl, rect, threshold, scales)

    def _exec_image(self, step: Step, idx: int) -> bool:
        cands = step.candidate_list()
        if not cands:
            self.on_log(f"  [{idx}] 这一步没有候选标志图")
            return False

        loaded = []
        for c in cands:
            fname = c["file"]        # 前后台共用同一张模板
            tpl = self._load_template_path(fname)
            if tpl is None:
                self.on_log(f"  [{idx}] 候选图缺失：{fname}")
                continue
            rect = self._expand_if_tight(self._region_rect(c["region"]), tpl)
            loaded.append((c, tpl, rect, fname))
        if not loaded:
            return False

        deadline = time.perf_counter() + max(0.5, float(step.timeout))
        scales = self._scales(step.scales)
        attempt = 0
        while time.perf_counter() < deadline:
            self._check()
            attempt += 1
            frame = self._frame() if self.bg else None
            for cand, tpl, rect, fname in loaded:
                m = self._find(tpl, rect, cand["threshold"], scales, frame)
                if m is None:
                    continue
                (cx, cy), bounds = self._click_target(step, m)
                name = os.path.basename(fname)
                if step.action == "check":
                    self.on_log(f"  [{idx}] 命中 {name} {m.score:.3f} 第{attempt}次，不点击")
                    return True
                tag = {"point": "定点", "random": "随机点"}.get(step.target, "点图上")
                px, py = self._click(cx, cy, "left", 2.0, bounds)
                self.on_log(f"  [{idx}] 命中 {name} {m.score:.3f} 第{attempt}次 → {tag} ({px},{py})")
                return True
            # 轮询间隔随机，但比原来密：结算标志可能只停很短一下
            self._sleep(human.rand_delay(0.18, 0.42))

        self.on_log(f"  [{idx}] 识图超时（{step.timeout:.1f}s，{len(loaded)} 个候选，试了 {attempt} 轮）")
        # 超时后再测一次真实分数（阈值给 0），否则永远不知道是"差一点"还是"完全不对"
        if self.bg:
            frame = self._frame()
            if frame is None:
                self.on_log("  后台抓不到画面，先解决抓图（见上面的警告）")
            else:
                results = []
                for cand, tpl, rect, fname in loaded:
                    m = vision.match_in(frame, tpl, rect, 0.0, scales, early_exit=False)
                    results.append((os.path.basename(fname),
                                    m.score if m else 0.0, cand["threshold"]))
                self.on_log("  后台实拍分数：" + "   ".join(
                    f"{n} {s:.3f}/{t:.2f}" for n, s, t in results) + "（分数/阈值）")
                if all(s < t for _, s, t in results):
                    self._save_bg_frame(frame, "bg_fail")
        return False

    def _save_bg_frame(self, frame, tag: str) -> None:
        """失败时把后台刚看到的画面存下来，方便事后对比。"""
        try:
            import cv2
            path = os.path.join(os.path.dirname(self.templates_dir), "docs", f"{tag}.png")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            cv2.imencode(".png", frame)[1].tofile(path)
            self.on_log(f"  已存后台画面：docs\\{tag}.png")
        except Exception:  # noqa: BLE001
            pass
