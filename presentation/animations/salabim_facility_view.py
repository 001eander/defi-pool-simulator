# /// script
# requires-python = ">=3.12"
# dependencies = [
#   "defi-pool-simulator",
#   "salabim>=26.0.8",
#   "pandas>=3.1.0",
#   "numpy>=2.5.4",
# ]
#
# [tool.uv.sources]
# defi-pool-simulator = { path = "../../" }
# ///
"""salabim 设施视图：复刻 Simio Facility 布局与实时指标看板。

画面包含 Simio 模型里的四类事件源、流动性池、四个出口与 8 项同名指标：

- 左侧：市场时钟、普通交易、LP 添加、LP 移除；
- 中央：流动性池（A/B 储备条、池内价 / 外部价、份额、价格轨迹）；
- 右侧：成交、拒绝、LP 操作、套利；
- 底部：``LIVE MODEL METRICS`` 8 项指标（与 Simio 看板同名）。

动画只读取 ``LiquidityPool``、``MetricsRecorder`` 的实时状态，不改变事件
顺序、随机流或任何数值结果。默认把逐帧 PNG 写到临时目录，再用 ffmpeg
编码为 MP4；也可直接导出 GIF，或用 ``--interactive`` 打开实时窗口。

用法::

    uv run --script presentation/animations/salabim_facility_view.py
    uv run --script presentation/animations/salabim_facility_view.py \
        --scenario S3 --seed 20261026 --seconds 30 --gif
    uv run --script presentation/animations/salabim_facility_view.py --interactive
"""

from __future__ import annotations

import argparse
import math
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path

from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
SRC = REPO_ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import salabim as sim  # noqa: E402

from defi_pool_simulator.calendar import build_calendar  # noqa: E402
from defi_pool_simulator.model import build_simulation  # noqa: E402
from defi_pool_simulator.parameters import (  # noqa: E402
    DEFAULT_PARAMETERS,
    SCENARIOS_BY_NAME,
    CalendarSet,
    Scenario,
)

ANIMATIONS_DIR = REPO_ROOT / "presentation" / "animations"

# ---------- 调色板与字体 ----------

BG = "#e9eef5"
PANEL = "#ffffff"
PANEL_BORDER = "#d6deea"
INK = "#20304a"
MUTED = "#6b7a90"
BLUE = "#2f6fed"
GREEN = "#1f9d55"
RED = "#e05252"
ORANGE = "#e08a2c"
PURPLE = "#7c5cd6"
GOLD = "#c99a1f"
TRACK = "#e3e9f2"

_FONT_CANDIDATES = {
    False: (r"C:\Windows\Fonts\msyh.ttc", r"C:\Windows\Fonts\simhei.ttf"),
    True: (r"C:\Windows\Fonts\msyhbd.ttc", r"C:\Windows\Fonts\simhei.ttf"),
}


def _font(bold: bool = False) -> str:
    """返回可显示简体中文的字体名；找不到时回退到 salabim 自带字体。"""
    for candidate in _FONT_CANDIDATES[bold]:
        path = Path(candidate)
        if path.exists():
            return str(path)
    return "calibri"


FONT = _font(False)
FONT_BOLD = _font(True)


# ---------- 绘制辅助 ----------


def _rect(
    x: float,
    y: float,
    width: float | Callable[[float], float],
    height: float,
    fill: str,
    *,
    line: str = "",
    linewidth: float = 1,
    radius: float = 8,
    layer: int = 50,
) -> sim.AnimateRectangle:
    spec: object
    if callable(width):
        # 宽度为 0 时 salabim 的圆角半径会被压成 0，触发除零；保留 2 像素。
        spec = lambda t: (0, 0, max(width(t), 2.0), height, radius)  # noqa: E731
    else:
        spec = (0, 0, width, height, radius)
    return sim.AnimateRectangle(
        spec=spec,  # type: ignore[arg-type]
        x=x,
        y=y,
        screen_coordinates=True,
        fillcolor=fill,
        linecolor=line,
        linewidth=linewidth,
        layer=layer,
    )


def _text(
    x: float,
    y: float,
    text: str | Callable[[float], str],
    *,
    size: float = 13,
    color: str = INK,
    anchor: str = "w",
    bold: bool = False,
    layer: int = 10,
) -> sim.AnimateText:
    return sim.AnimateText(
        text=text,
        x=x,
        y=y,
        screen_coordinates=True,
        font=FONT_BOLD if bold else FONT,
        fontsize=size,
        textcolor=color,
        text_anchor=anchor,
        layer=layer,
    )


def _line(
    points: Sequence[float] | Callable[[float], Sequence[float]],
    *,
    color: str = PANEL_BORDER,
    width: float = 2,
    layer: int = 70,
) -> sim.AnimateLine:
    return sim.AnimateLine(
        spec=points,
        x=0,
        y=0,
        screen_coordinates=True,
        linecolor=color,
        linewidth=width,
        layer=layer,
    )


_COMET_CACHE: dict[str, Image.Image] = {}


def _comet_image(color: str) -> Image.Image:
    """生成一枚朝右的彗星贴图：右端是球头，左端是渐隐拖尾。"""
    if color in _COMET_CACHE:
        return _COMET_CACHE[color]
    red, green, blue = (int(color[index : index + 2], 16) for index in (1, 3, 5))
    width, height = 56, 16
    image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    head_x, centre_y = width - 1, height // 2
    tail_x = 8
    # 按列画一个从球头到尾部逐渐变细、变淡的锥形，避免出现一串圆点。
    for x in range(tail_x, head_x + 1):
        fraction = (x - tail_x) / (head_x - tail_x)
        half_height = 0.8 + 4.2 * fraction
        alpha = int(200 * fraction**1.8)
        for y in range(height):
            distance = abs(y - centre_y)
            edge = max(0.0, min(1.0, half_height - distance + 0.5))
            if edge <= 0.0:
                continue
            image.putpixel((x, y), (red, green, blue, int(alpha * edge)))
    _COMET_CACHE[color] = image
    return image


class _Token(sim.Component):
    """沿折线路径移动的小圆点，用于表示实体流；身后带渐隐拖尾。"""

    def setup(self, path: Sequence[tuple[float, float]], color: str) -> None:
        self.path = tuple(path)
        self.t0 = self.env.now()
        # 约 4 个仿真小时；在 30 秒视频里约 0.7 秒，肉眼可见但又不会堆积。
        self.duration = 4.0
        self.dot = sim.AnimateCircle(
            radius=5,
            x=lambda t: self._position(t)[0],
            y=lambda t: self._position(t)[1],
            screen_coordinates=True,
            fillcolor=color,
            linecolor="white",
            linewidth=1.5,
            layer=0,
        )
        # 拖尾是一张随运动方向旋转的彗星贴图，锚点在球头右侧。
        self.trail = sim.AnimateImage(
            image=_comet_image(color),
            width=56,
            height=16,
            x=lambda t: self._position(t)[0],
            y=lambda t: self._position(t)[1],
            angle=lambda t: self._angle(t),
            anchor="e",
            screen_coordinates=True,
            layer=1,
        )

    def _fraction(self, t: float) -> float:
        return (t - self.t0) / self.duration

    def _position(self, t: float) -> tuple[float, float]:
        return self._position_at(self._fraction(t))

    def _position_at(self, fraction: float) -> tuple[float, float]:
        if fraction <= 0.0:
            return self.path[0]
        if fraction >= 1.0:
            return self.path[-1]
        segments = len(self.path) - 1
        index = min(int(fraction * segments), segments - 1)
        local = fraction * segments - index
        (x0, y0), (x1, y1) = self.path[index], self.path[index + 1]
        return x0 + (x1 - x0) * local, y0 + (y1 - y0) * local

    def _angle(self, t: float) -> float:
        """当前路径段的运动方向（度），用于旋转拖尾贴图。"""
        fraction = min(max(self._fraction(t), 0.0), 1.0)
        x0, y0 = self._position_at(max(0.0, fraction - 0.002))
        x1, y1 = self._position_at(fraction)
        if x1 == x0 and y1 == y0:
            return 0.0
        return math.degrees(math.atan2(y1 - y0, x1 - x0))

    def process(self) -> None:
        self.hold(self.duration)
        self.dot.remove()
        self.trail.remove()


class _FacilityView(sim.Component):
    """按小时读取累计指标，把增量转换为动画事件。"""

    def setup(self, recorder: object, duration: float) -> None:
        self.recorder = recorder
        self.duration = duration
        self.last = {
            key: recorder.metrics[key]  # type: ignore[attr-defined]
            for key in ("Success", "SlipReject", "StockReject", "LPAdds", "LPRemoves", "ArbTrades")
        }
        self.last_hour = -1
        self.serial = 0

    def _spawn(self, path: Sequence[tuple[float, float]], color: str) -> None:
        self.serial += 1
        offset = (self.serial % 9) - 4
        shifted = tuple(
            (x + offset * 5.0, y + offset * 1.0) if 0 < index < len(path) - 1 else (x, y)
            for index, (x, y) in enumerate(path)
        )
        _Token(path=shifted, color=color)

    def process(self) -> None:
        metrics = self.recorder.metrics  # type: ignore[attr-defined]
        while self.env.now() < self.duration:
            self.hold(0.5)
            hour = int(self.env.now())
            if hour != self.last_hour:
                self.last_hour = hour
                self._spawn(MARKET_PATH, PURPLE)

            delta = {key: metrics[key] - value for key, value in self.last.items()}
            self.last = {key: metrics[key] for key in self.last}
            rejects = int(delta["SlipReject"] + delta["StockReject"])
            for _ in range(min(int(delta["Success"]), 4)):
                self._spawn(TRADE_FILLED_PATH, GREEN)
            for _ in range(min(rejects, 2)):
                self._spawn(TRADE_REJECTED_PATH, RED)
            for _ in range(min(int(delta["LPAdds"]), 1)):
                self._spawn(ADD_PATH, BLUE)
            for _ in range(min(int(delta["LPRemoves"]), 1)):
                self._spawn(REMOVE_PATH, ORANGE)
            for _ in range(min(int(delta["ArbTrades"]), 2)):
                self._spawn(ARB_PATH, GOLD)


# ---------- 布局坐标 ----------#

CANVAS_W, CANVAS_H = 1280.0, 720.0
SOURCE_X, SOURCE_W, SOURCE_H = 40.0, 240.0, 72.0
SOURCE_Y = {"market": 530.0, "trade": 440.0, "add": 350.0, "remove": 260.0}
POOL_X, POOL_Y, POOL_W, POOL_H = 320.0, 230.0, 480.0, 390.0
SINK_X, SINK_W, SINK_H = 880.0, 360.0, 72.0
SINK_Y = {"filled": 530.0, "rejected": 440.0, "lp": 350.0, "arb": 260.0}

MARKET_PATH = ((280.0, 566.0), (320.0, 566.0), (600.0, 547.0))
TRADE_FILLED_PATH = ((280.0, 476.0), (320.0, 476.0), (600.0, 547.0), (800.0, 547.0), (880.0, 566.0))
TRADE_REJECTED_PATH = (
    (280.0, 476.0),
    (320.0, 476.0),
    (600.0, 547.0),
    (800.0, 547.0),
    (880.0, 476.0),
)
ADD_PATH = ((280.0, 386.0), (320.0, 386.0), (600.0, 547.0), (800.0, 547.0), (880.0, 386.0))
REMOVE_PATH = ((280.0, 296.0), (320.0, 296.0), (600.0, 547.0), (800.0, 547.0), (880.0, 386.0))
ARB_PATH = ((280.0, 566.0), (320.0, 566.0), (600.0, 547.0), (800.0, 547.0), (880.0, 296.0))


def _build_static_layout(scenario: Scenario) -> None:
    """绘制背景、面板、标题与连线（不随时间变化）。"""
    _rect(0, 0, CANVAS_W, CANVAS_H, BG, radius=1, layer=100)

    # 标题区
    _text(40, 682, "DeFi 流动性池 · salabim 过程动画", size=25, bold=True)
    _text(
        40,
        658,
        f"{scenario.name} · 费率 {scenario.fee:.3%} · 波动 {scenario.sigma:.1%} · "
        f"套利 {'开启' if scenario.arbitrage_enabled else '关闭'}",
        size=13,
        color=MUTED,
    )

    # 事件源
    sources = (
        ("market", "市场时钟 MarketTicker", "每小时更新外部价 + 套利", PURPLE),
        ("trade", "普通交易 TradeArrivals", "三档订单，从预生成日历读取", BLUE),
        ("add", "LP 添加 LpAddArrivals", "按份额比例注入 A / B", GREEN),
        ("remove", "LP 移除 LpRemoveArrivals", "赎回份额，池内至少保留 1 份", ORANGE),
    )
    for key, title, subtitle, accent in sources:
        y = SOURCE_Y[key]
        _rect(SOURCE_X, y, SOURCE_W, SOURCE_H, PANEL, line=PANEL_BORDER)
        _rect(SOURCE_X, y, 6, SOURCE_H, accent, radius=3)
        _text(SOURCE_X + 18, y + 44, title, size=14, bold=True)
        _text(SOURCE_X + 18, y + 16, subtitle, size=11, color=MUTED)

    # 出口
    sinks = (
        ("filled", "成交 Filled", GREEN),
        ("rejected", "拒绝 Rejected", RED),
        ("lp", "LP 操作", BLUE),
        ("arb", "套利 Arb", GOLD),
    )
    for key, title, accent in sinks:
        y = SINK_Y[key]
        _rect(SINK_X, y, SINK_W, SINK_H, PANEL, line=PANEL_BORDER)
        _rect(SINK_X, y, 6, SINK_H, accent, radius=3)
        _text(SINK_X + 18, y + 44, title, size=14, bold=True)

    # 连线（位于面板下层，只在间隙中可见）
    for key in SOURCE_Y:
        y = SOURCE_Y[key] + SOURCE_H / 2
        _line((SOURCE_X + SOURCE_W, y, POOL_X, y))
    for key in SINK_Y:
        y = SINK_Y[key] + SINK_H / 2
        _line((POOL_X + POOL_W, y, SINK_X, y))

    # 流动性池面板
    _rect(POOL_X, POOL_Y, POOL_W, POOL_H, PANEL, line=PANEL_BORDER)
    _text(POOL_X + 20, POOL_Y + POOL_H - 30, "流动性池 LiquidityPool", size=15, bold=True)
    _text(
        POOL_X + 20,
        POOL_Y + POOL_H - 52,
        "恒定乘积 · 处理时长 0 · 无等待队列",
        size=11,
        color=MUTED,
    )


def _build_live_layout(
    state: object,
    recorder: object,
    scenario: Scenario,
    calendar_prices: Sequence[float],
    duration: float,
    env: sim.Environment,
) -> None:
    """绘制随时间变化的储备、价格、轨迹与 8 项指标。"""
    pool = state.pool  # type: ignore[attr-defined]
    metrics = recorder.metrics  # type: ignore[attr-defined]
    snapshots = recorder.snapshots  # type: ignore[attr-defined]

    # 顶部时钟与进度条
    _text(
        1240,
        682,
        lambda t: f"t = {min(env.now(), duration):.0f} h / {duration:.0f} h",
        size=16,
        anchor="e",
    )
    _text(1240, 658, "salabim 26.0.8 · 与 Simio 同名指标", size=11, color=MUTED, anchor="e")
    _rect(40, 638, 1200, 5, TRACK, radius=2.5)
    _rect(40, 638, lambda t: 1200 * min(env.now() / duration, 1.0), 5, BLUE, radius=2.5)

    # 储备与价格
    bar_x, bar_w = POOL_X + 20, POOL_W - 40
    _text(bar_x, POOL_Y + 300, "A 储备 / Token A", size=12, color=MUTED)
    _text(
        bar_x + bar_w,
        POOL_Y + 300,
        lambda t: f"{pool.reserve_a:,.0f}",
        size=13,
        anchor="e",
        bold=True,
    )
    _rect(bar_x, POOL_Y + 282, bar_w, 10, TRACK, radius=4)
    _rect(
        bar_x,
        POOL_Y + 282,
        lambda t: bar_w * min(pool.reserve_a / (DEFAULT_PARAMETERS.initial_reserve_a * 1.6), 1.0),
        10,
        BLUE,
        radius=4,
    )

    _text(bar_x, POOL_Y + 252, "B 储备 / Token B", size=12, color=MUTED)
    _text(
        bar_x + bar_w,
        POOL_Y + 252,
        lambda t: f"{pool.reserve_b:,.0f}",
        size=13,
        anchor="e",
        bold=True,
    )
    _rect(bar_x, POOL_Y + 234, bar_w, 10, TRACK, radius=4)
    _rect(
        bar_x,
        POOL_Y + 234,
        lambda t: bar_w * min(pool.reserve_b / (DEFAULT_PARAMETERS.initial_reserve_b * 1.6), 1.0),
        10,
        GREEN,
        radius=4,
    )

    _line((bar_x, POOL_Y + 220, bar_x + bar_w, POOL_Y + 220), color=TRACK, width=1, layer=60)

    rows = (
        ("池内价 (B/A)", lambda t: f"{pool.spot_price:.4f}", INK),
        ("外部价 (B/A)", lambda t: f"{state.external_price:.4f}", ORANGE),  # type: ignore[attr-defined]
        ("份额 Shares", lambda t: f"{pool.shares:,.2f}", INK),
    )
    for index, (label, value, color) in enumerate(rows):
        y = POOL_Y + 196 - index * 24
        _text(bar_x, y, label, size=12, color=MUTED)
        _text(bar_x + bar_w, y, value, size=13, color=color, anchor="e", bold=True)

    # 价格轨迹
    _text(bar_x, POOL_Y + 116, "价格轨迹 (B/A)", size=12, color=MUTED)
    _text(bar_x + bar_w, POOL_Y + 116, "池内价", size=10, color=BLUE, anchor="e")
    _text(bar_x + bar_w - 48, POOL_Y + 116, "外部价", size=10, color=ORANGE, anchor="e")

    chart_x0, chart_x1 = bar_x, bar_x + bar_w
    chart_y0, chart_y1 = POOL_Y + 24, POOL_Y + 100
    low = min(calendar_prices) * 0.95
    high = max(calendar_prices) * 1.05
    span = high - low or 1.0

    def _points(field: str) -> list[float]:
        points: list[float] = []
        for snapshot in snapshots:
            x = chart_x0 + (snapshot["time_h"] / duration) * (chart_x1 - chart_x0)
            y = chart_y0 + (snapshot[field] - low) / span * (chart_y1 - chart_y0)
            points.extend((x, max(chart_y0, min(chart_y1, y))))
        return points

    _rect(
        chart_x0,
        chart_y0,
        chart_x1 - chart_x0,
        chart_y1 - chart_y0,
        "#f7f9fc",
        line=TRACK,
        radius=4,
        layer=45,
    )
    for fraction in (0.25, 0.5, 0.75):
        y = chart_y0 + fraction * (chart_y1 - chart_y0)
        _line((chart_x0, y, chart_x1, y), color="#e8edf4", width=1, layer=44)
    _line(lambda t: _points("external_price"), color=ORANGE, width=3, layer=42)
    _line(lambda t: _points("pool_price"), color=BLUE, width=1.5, layer=41)

    # 出口计数
    _text(
        SINK_X + SINK_W - 18,
        SINK_Y["filled"] + 44,
        lambda t: f"{metrics['Success']:,.0f}",
        size=20,
        anchor="e",
        bold=True,
    )
    _text(
        SINK_X + SINK_W - 18,
        SINK_Y["rejected"] + 44,
        lambda t: f"{metrics['SlipReject'] + metrics['StockReject']:,.0f}",
        size=20,
        anchor="e",
        bold=True,
        color=RED,
    )
    _text(
        SINK_X + SINK_W - 18,
        SINK_Y["lp"] + 44,
        lambda t: f"{metrics['LPAdds']:,.0f} / {metrics['LPRemoves']:,.0f}",
        size=16,
        anchor="e",
        bold=True,
    )
    _text(
        SINK_X + SINK_W - 18,
        SINK_Y["arb"] + 44,
        lambda t: f"{metrics['ArbTrades']:,.0f}",
        size=20,
        anchor="e",
        bold=True,
        color=GOLD,
    )

    _text(
        SINK_X + 18,
        SINK_Y["rejected"] + 16,
        lambda t: f"滑点 {metrics['SlipReject']:,.0f} / 储备 {metrics['StockReject']:,.0f}",
        size=10,
        color=MUTED,
    )
    _text(
        SINK_X + 18,
        SINK_Y["lp"] + 16,
        lambda t: f"添加 {metrics['LPAdds']:,.0f} / 移除 {metrics['LPRemoves']:,.0f}",
        size=10,
        color=MUTED,
    )
    _text(SINK_X + 18, SINK_Y["arb"] + 16, "利润 > 25 B 才执行", size=10, color=MUTED)

    # 指标看板
    _rect(40, 204, 1200, 20, "#1b2a45", radius=4, layer=50)
    _text(52, 214, "LIVE MODEL METRICS", size=11, color="#c8d4e8", layer=5)

    def _lp_net_income(t: float) -> float:
        return snapshots[-1]["lp_net_income_b"] if snapshots else 0.0

    tiles: tuple[tuple[str, Callable[[float], str], str], ...] = (
        ("A 储备 / Token A", lambda t: f"{pool.reserve_a:,.0f}", BLUE),
        ("B 储备 / Token B", lambda t: f"{pool.reserve_b:,.0f}", GREEN),
        ("累计手续费 (B)", lambda t: f"{metrics['FeeB']:,.1f}", ORANGE),
        ("成交 / 到达", lambda t: f"{metrics['Success']:,.0f} / {metrics['Arrivals']:,.0f}", GREEN),
        (
            "拒绝：滑点 / 储备",
            lambda t: f"{metrics['SlipReject']:,.0f} / {metrics['StockReject']:,.0f}",
            RED,
        ),
        ("累计交易量 (A)", lambda t: f"{metrics['VolumeA']:,.0f}", BLUE),
        ("池价 / 外部价", lambda t: f"{pool.spot_price:.4f} / {state.external_price:.4f}", PURPLE),  # type: ignore[attr-defined]
        ("LP 净收益 (B)", lambda t: f"{_lp_net_income(t):,.1f}", GOLD),
    )
    for index, (label, value, accent) in enumerate(tiles):
        column, row = index % 4, index // 4
        x = 40 + column * 302
        y = 118 - row * 90
        _rect(x, y, 292, 82, PANEL, line=PANEL_BORDER)
        _rect(x, y + 78, 292, 4, accent, radius=2)
        _text(x + 16, y + 52, label, size=11, color=MUTED)
        _text(x + 16, y + 16, value, size=19, bold=True)


# ---------- 视频编码 ----------


def _run_ffmpeg(source: Path, output: Path, fps: int, scale_width: int = 0) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise SystemExit("未找到 ffmpeg；请安装 ffmpeg 后再导出视频")
    suffix = output.suffix.lower()
    if suffix == ".mp4":
        command = [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-framerate",
            str(fps),
            "-i",
            str(source),
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            "20",
            "-movflags",
            "+faststart",
            str(output),
        ]
    elif suffix == ".gif":
        filters = ""
        if scale_width:
            filters = f"scale={scale_width}:-1:flags=lanczos,"
        # 拖尾是半透明渐变，默认 256 色 + 抖动会让 GIF 膨胀到 25 MB；
        # 限制调色板并关闭抖动，同时从 MP4 转码，体积可控制在约 6 MB。
        filters += (
            "split[s0][s1];[s0]palettegen=max_colors=128:stats_mode=diff[p];"
            "[s1][p]paletteuse=dither=none"
        )
        command = [
            ffmpeg,
            "-y",
            "-loglevel",
            "error",
            "-i",
            str(source),
            "-vf",
            filters,
            "-loop",
            "0",
            str(output),
        ]
    else:
        raise SystemExit(f"不支持的输出格式 {output.suffix}；请使用 .mp4 或 .gif")
    subprocess.run(command, check=True)
    print(f"已写入 {output.relative_to(REPO_ROOT) if output.is_relative_to(REPO_ROOT) else output}")


def _encode(frames: Path, output: Path, fps: int, *, want_gif: bool = False) -> None:
    """把 salabim 的逐帧 PNG 重排为连续编号后交给 ffmpeg。

    salabim 的 ``snapshots`` 每帧会把 ``frame_number`` 加两次，文件名是
    0、2、4……；ffmpeg 的 ``%06d`` 需要连续序号，因此先重命名为 ``seq_`` 序列。
    GIF 从 MP4 转码而不是直接从 PNG 序列生成：半透明拖尾会让 PNG→GIF 膨胀到
    约 20 MB，MP4→GIF 可控制在约 6 MB。
    """
    output.parent.mkdir(parents=True, exist_ok=True)
    source_files = sorted(frames.glob("frame*.png"))
    if source_files:
        for index, source in enumerate(source_files):
            source.rename(frames / f"seq_{index:06d}.png")
    elif not list(frames.glob("seq_*.png")):
        raise SystemExit("没有生成任何动画帧；请检查 salabim 动画环境")

    suffix = output.suffix.lower()
    if suffix == ".mp4":
        _run_ffmpeg(frames / "seq_%06d.png", output, fps)
        video, gif_target = output, output.with_suffix(".gif") if want_gif else None
    elif suffix == ".gif":
        video = frames / "_silent.mp4"
        _run_ffmpeg(frames / "seq_%06d.png", video, fps)
        gif_target = output
    else:
        raise SystemExit(f"不支持的输出格式 {output.suffix}；请使用 .mp4 或 .gif")

    if gif_target is not None:
        _run_ffmpeg(video, gif_target, fps, scale_width=960)


# ---------- 主流程 ----------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="salabim 设施视图动画（Simio 风格）")
    parser.add_argument("--scenario", default="S3", help="方案名，默认 S3")
    parser.add_argument("--seed", type=int, default=20261026, help="共同日历种子标签")
    parser.add_argument("--seconds", type=float, default=30.0, help="视频时长（秒），默认 30")
    parser.add_argument("--fps", type=int, default=12, help="帧率，默认 12")
    parser.add_argument(
        "--output",
        type=Path,
        default=ANIMATIONS_DIR / "salabim_facility_view.mp4",
        help="主输出文件（.mp4 或 .gif）",
    )
    parser.add_argument("--gif", action="store_true", help="同时导出同名 .gif")
    parser.add_argument("--interactive", action="store_true", help="只打开实时窗口，不导出视频")
    return parser


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        scenario = SCENARIOS_BY_NAME[args.scenario]
    except KeyError as error:
        choices = ", ".join(sorted(SCENARIOS_BY_NAME))
        raise SystemExit(f"未知方案 {args.scenario}；可用：{choices}") from error

    params = DEFAULT_PARAMETERS
    duration = float(params.duration_hours)
    calendar = build_calendar(args.seed, CalendarSet.COMMON)
    prices = calendar.prices_for(scenario.sigma, params)

    with tempfile.TemporaryDirectory(prefix="salabim_facility_") as temp_dir:
        frames = Path(temp_dir)
        if args.interactive:
            env, state, recorder = build_simulation(scenario, calendar, params, animate=True)
            env.animation_parameters(
                speed=1.0,
                width=CANVAS_W,
                height=CANVAS_H,
                show_time=False,
                show_menu_buttons=False,
            )
            env.animation_parameters(visible=True)
            _build_static_layout(scenario)
            _build_live_layout(state, recorder, scenario, prices, duration, env)
            _FacilityView(recorder=recorder, duration=duration)
            print("打开 salabim 动画窗口；关闭窗口即退出。")
            env.run()
            return

        speed = duration / max(args.seconds, 1e-6)
        env, state, recorder = build_simulation(scenario, calendar, params, animate=True)
        env.animation_parameters(
            speed=speed,
            width=CANVAS_W,
            height=CANVAS_H,
            fps=args.fps,
            video=str(frames / "frame*.png"),
            visible=False,
            show_time=False,
            show_menu_buttons=False,
        )
        _build_static_layout(scenario)
        _build_live_layout(state, recorder, scenario, prices, duration, env)
        _FacilityView(recorder=recorder, duration=duration)
        env.run()
        env.video_close()

        frame_files = sorted(frames.glob("frame*.png"))
        if not frame_files:
            raise SystemExit("没有生成任何动画帧；请检查 salabim 动画环境")
        print(
            f"已渲染 {len(frame_files)} 帧（{scenario.name}，种子 {args.seed}，"
            f"{CANVAS_W:.0f}x{CANVAS_H:.0f} @ {args.fps} fps）"
        )
        _encode(frames, args.output, args.fps, want_gif=args.gif)

    result = recorder.build_result(scenario, calendar.seed, calendar.run_id, state.pool, params)
    print(
        f"数值校验：Snapshots={result.metrics['Snapshots']:.0f}，"
        f"Arrivals={result.metrics['Arrivals']:.0f}，"
        f"Success={result.metrics['Success']:.0f}，"
        f"ArbTrades={result.metrics['ArbTrades']:.0f}，"
        f"AccountingErrorB={result.metrics['AccountingErrorB']:.2e}"
    )


if __name__ == "__main__":
    main()
