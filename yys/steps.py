"""脚本数据模型与持久化。"""

from __future__ import annotations

import json
import os
import time
import uuid
from dataclasses import dataclass, field, asdict

TYPE_LABEL = {
    "click": "点击",
    "image": "识图",
    "wait": "等待",
    "key": "按键",
    "drag": "拖拽",
    "loop_start": "循环开始",
    "loop_end": "循环结束",
}


def new_id() -> str:
    return uuid.uuid4().hex[:8]


@dataclass
class Step:
    type: str = "click"
    id: str = field(default_factory=new_id)
    desc: str = ""
    # 公共：执行完这一步后等待多久（区间随机）
    delay: tuple[float, float] = (0.25, 0.65)

    # --- click ---
    x: int = 0
    y: int = 0
    jitter: float = 2.0
    button: str = "left"
    click_mode: str = "point"              # point=单点 / region=区域内随机

    # --- image ---
    template: str = ""                     # 相对 templates/ 的文件名（= 第一个候选，兼容旧文件）
    region: tuple[int, int, int, int] | None = None
    threshold: float = 0.86
    timeout: float = 30.0
    offset: tuple[int, int] = (0, 0)
    action: str = "click"                  # click / check
    on_fail: str = "retry"                 # retry / skip / abort
    retries: int = 2
    retry_prev: bool = False               # 重试还不行：退回上一个识图步骤重试一次
    scales: str = "0.9,0.95,1.0,1.05,1.1"
    # 多候选：任一命中即算。每项 {file, region, threshold}
    candidates: list[dict] = field(default_factory=list)
    # 认到之后点哪里：match=点图上 / point=点固定坐标 / random=区域内随机
    target: str = "match"
    click_x: int = 0
    click_y: int = 0
    target_region: tuple[int, int, int, int] | None = None   # 落点区域（点击/识图随机 通用）
    margin: int = 24

    # --- drag ---
    x2: int = 0                            # 拖拽终点（起点复用 x/y）
    y2: int = 0
    duration: tuple[float, float] = (1.0, 2.0)   # drag 时表示拖动耗时；wait 时表示等待时长

    # --- key ---
    key: str = "space"
    times: int = 1

    # --- loop_start ---
    loop_count: int = 10                 # 最多循环几次；0 = 不限（靠结束标志或手动停）
    loop_interval: tuple[float, float] = (0.9, 1.1)   # 每轮最短周期（从上轮开始计时）
    # 结束标志复用 candidates / threshold / scales：每轮结束时检查一次，命中就退出循环

    # 内部：录制时记录的时间戳，用于回填 delay
    _stamp: float = field(default=0.0, repr=False, compare=False)

    def to_dict(self) -> dict:
        d = {k: v for k, v in asdict(self).items() if not k.startswith("_")}
        d["delay"] = list(self.delay)
        if self.region:
            d["region"] = list(self.region)
        if self.target_region:
            d["target_region"] = list(self.target_region)
        d["offset"] = list(self.offset)
        d["duration"] = list(self.duration)
        d["loop_interval"] = list(self.loop_interval)
        d["candidates"] = [
            {"file": c["file"],
             "region": list(c["region"]) if c.get("region") else None,
             "threshold": float(c.get("threshold", self.threshold))}
            for c in self.candidate_list()
        ]
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Step":
        s = cls(type=d.get("type", "click"))
        for k, v in d.items():
            if k in ("delay", "duration", "loop_interval") and isinstance(v, (list, tuple)):
                setattr(s, k, (float(v[0]), float(v[1])))
            elif k in ("region", "target_region") and v:
                setattr(s, k, tuple(int(i) for i in v))
            elif k == "offset" and isinstance(v, (list, tuple)):
                s.offset = (int(v[0]), int(v[1]))
            elif k == "candidates" and isinstance(v, list):
                s.candidates = [
                    {  # 旧字段 file_bg 已废弃，读到也忽略
                        "file": c.get("file", ""),
                        "region": tuple(int(i) for i in c["region"]) if c.get("region") else None,
                        "threshold": float(c.get("threshold", s.threshold))}
                    for c in v if isinstance(c, dict) and c.get("file")
                ]
            elif hasattr(s, k):
                setattr(s, k, v)
        return s

    # ---------------- 多候选标志
    def candidate_list(self) -> list[dict]:
        """规范化后的候选列表；旧文件（只有 template）自动包成一条。

        每项：{file 模板图, region, threshold}。前后台共用同一张图。
        """
        out: list[dict] = []
        for c in self.candidates:
            f = (c.get("file") or "").strip()
            if not f:
                continue
            reg = c.get("region")
            out.append({
                "file": f,
                "region": tuple(int(v) for v in reg) if reg and len(reg) == 4 else None,
                "threshold": float(c.get("threshold", self.threshold)),
            })
        if not out and self.template:
            out.append({"file": self.template,
                        "region": tuple(self.region) if self.region else None,
                        "threshold": self.threshold})
        return out

    def set_candidates(self, cands: list[dict]) -> None:
        self.candidates = [{"file": c["file"],
                            "region": tuple(c["region"]) if c.get("region") else None,
                            "threshold": float(c.get("threshold", self.threshold))}
                           for c in cands if c.get("file")]
        norm = self.candidate_list()
        if norm:
            self.template = norm[0]["file"]
            self.region = norm[0]["region"]
            self.threshold = norm[0]["threshold"]
        else:
            # 清空候选时连旧字段一起清掉，否则 template 会把旧图「复活」出来
            self.template = ""
            self.region = None

    def summary(self) -> str:
        if self.type == "click":
            if self.click_mode == "region":
                r = self.target_region
                return f"区域 {r[2]}×{r[3]} 随机点" if r and r[2] > 0 else "整窗随机点"
            return f"({self.x}, {self.y})"
        if self.type == "image":
            cands = self.candidate_list()
            name = os.path.basename(cands[0]["file"]) if cands else "未选择模板"
            if len(cands) > 1:
                name = f"{name} 等 {len(cands)} 个"
            if self.action == "check":
                return f"{name} · 仅检测"
            if self.target == "point":
                return f"{name} → 点({self.click_x},{self.click_y})"
            if self.target == "random":
                if self.target_region and self.target_region[2] > 0:
                    return f"{name} → 随机点 {self.target_region[2]}×{self.target_region[3]}"
                return f"{name} → 窗口内随机点"
            return f"{name} → 点图上"
        if self.type == "drag":
            return f"({self.x},{self.y}) → ({self.x2},{self.y2})"
        if self.type == "wait":
            return f"{self.duration[0]:.1f}~{self.duration[1]:.1f}s"
        if self.type == "key":
            return f"{self.key} ×{self.times}"
        if self.type == "loop_start":
            parts = []
            cands = self.candidate_list()
            if cands:
                nm = os.path.basename(cands[0]["file"])
                if len(cands) > 1:
                    nm += f"等{len(cands)}张"
                parts.append(f"直到 {nm}")
                if self.loop_count > 0:
                    parts.append(f"最多{self.loop_count}次")
            else:
                parts.append(f"最多{self.loop_count}次" if self.loop_count > 0 else "次数未设")
            a, b = self.loop_interval
            parts.append(f"每{a:.1f}s" if abs(a - b) < 1e-6 else f"每{a:.1f}~{b:.1f}s")
            return " · ".join(parts)
        if self.type == "loop_end":
            return "回到循环开头"
        return ""

    def delay_text(self) -> str:
        return f"{self.delay[0]:.2f}~{self.delay[1]:.2f}s"


@dataclass
class Script:
    name: str = "未命名流程"
    window_title: str = ""
    coord_mode: str = "window"       # window=窗口客户区相对坐标 / screen=屏幕绝对坐标
    bg_mode: bool = False            # True=后台模式（窗口消息输入 + PrintWindow 抓图，不动真实鼠标）
    loops: int = 1
    loop_delay: tuple[float, float] = (5.0, 15.0)
    steps: list[Step] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "version": 1,
            "name": self.name,
            "window_title": self.window_title,
            "coord_mode": self.coord_mode,
            "bg_mode": bool(self.bg_mode),
            "loops": self.loops,
            "loop_delay": list(self.loop_delay),
            "steps": [s.to_dict() for s in self.steps],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Script":
        s = cls(
            name=d.get("name", "未命名流程"),
            window_title=d.get("window_title", ""),
            coord_mode=d.get("coord_mode", "window"),
            bg_mode=bool(d.get("bg_mode", False)),
            loops=int(d.get("loops", 1)),
        )
        ld = d.get("loop_delay", [5, 15])
        s.loop_delay = (float(ld[0]), float(ld[1]))
        s.steps = [Step.from_dict(x) for x in d.get("steps", [])]
        return s

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    @classmethod
    def load(cls, path: str) -> "Script":
        with open(path, "r", encoding="utf-8") as f:
            return cls.from_dict(json.load(f))
