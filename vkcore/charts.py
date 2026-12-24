"""График насосной группы: кривая одного насоса, параллельная работа, сеть, рабочая точка (ТЗ 4.5)."""
from __future__ import annotations

from io import BytesIO
from math import ceil, floor, log10

from PIL import Image, ImageDraw, ImageFont

from . import font
from . import pumps as P
from .result import PumpGroup
from .select import pump_curve
from .units import M3H, fmt

INK, MUT, GRID, ACC, BLUE, GREEN = "#1b1a18", "#68655f", "#e4e2dd", "#e8731a", "#1f5fa8", "#2d7a33"


def _step(span: float, n: int = 6) -> float:
    raw = span / n
    k = 10 ** floor(log10(raw))
    return next(m * k for m in (1, 2, 2.5, 5, 10) if m * k >= raw)


def pump_chart(g: PumpGroup, rec: dict, scale: int = 2) -> bytes:
    w, h, ml, mr, mt, mb = 900, 470, 70, 25, 70, 55
    curve = pump_curve(rec)
    im = Image.new("RGB", (w * scale, h * scale), "white")
    d = ImageDraw.Draw(im)
    gost, other = font.gost_file(), font.fallback_file()
    k = 1.0 if gost else 0.82                                              # Arial шире ГОСТ
    file = gost or other
    fonts = {s: ImageFont.truetype(str(file), int(s * scale * k)) if file else ImageFont.load_default(s * scale * k) for s in (18, 20, 24)}
    series: list[tuple[list[tuple[float, float]], str, int]] = []
    if curve:
        one = [(q / M3H, y) for q, y in curve]
        if g.n_work > 1:
            series.append((one, "#f3b98d", 3))
        series.append(([(q * g.n_work, y) for q, y in one], ACC, 4))
        if g.vfd and g.ratio and g.ratio < 0.995:
            series.append(([(q * g.n_work * g.ratio, y * g.ratio ** 2) for q, y in one], "#8f8a82", 3))
    qmax = max([g.q / M3H * 1.25] + [q for s, _, _ in series for q, _ in s])
    hmax = max([g.h * 1.15] + [y for s, _, _ in series for _, y in s])
    sysq = [(qmax * i / 60, g.system.h(qmax * i / 60 * M3H)) for i in range(61)]
    series.append(([(q, y) for q, y in sysq if 0 <= y <= hmax * 1.05], BLUE, 3))
    sx, sy = _step(qmax), _step(hmax)
    qmax, hmax = ceil(qmax / sx) * sx, ceil(hmax * 1.02 / sy) * sy

    def xy(q: float, y: float) -> tuple[float, float]:
        return (ml + q / qmax * (w - ml - mr)) * scale, (h - mb - y / hmax * (h - mt - mb)) * scale

    def txt(s: str, x: float, y: float, a: str = "la", c: str = INK, f: int = 20) -> None:
        d.text((x, y), font.clean(s), font=fonts[f], fill=c, anchor=a)
    for i in range(int(round(qmax / sx)) + 1):
        a, b = xy(i * sx, 0), xy(i * sx, hmax)
        d.line([a, b], fill=GRID, width=scale)
        txt(fmt(i * sx, 1, True), a[0], a[1] + 6 * scale, "ma", MUT)
    for i in range(int(round(hmax / sy)) + 1):
        a, b = xy(0, i * sy), xy(qmax, i * sy)
        d.line([a, b], fill=GRID, width=scale)
        txt(fmt(i * sy, 1, True), a[0] - 8 * scale, a[1], "rm", MUT)
    d.line([xy(0, hmax), xy(0, 0), xy(qmax, 0)], fill=MUT, width=2 * scale)
    txt("Q, м³/ч", (w - mr) * scale, (h - 26) * scale, "ra", MUT)
    txt("H, м", 4 * scale, (mt - 29) * scale, "la", MUT, 18)
    for pts, c, lw in series:
        if len(pts) > 1:
            d.line([xy(*a) for a in pts], fill=c, width=lw * scale, joint="curve")
    x, y = xy(g.q / M3H, g.h)
    r = 7 * scale
    d.line([(x - r, y), (x + r, y)], fill=INK, width=2 * scale)
    d.line([(x, y - r), (x, y + r)], fill=INK, width=2 * scale)
    if g.point:
        x, y = xy(g.point[0] / M3H, g.point[1])
        d.ellipse([x - 6 * scale, y - 6 * scale, x + 6 * scale, y + 6 * scale], outline=GREEN, width=3 * scale)
    txt(f"{g.title}: {rec['maker']} {rec['model']}", ml * scale, 8 * scale, f=24)
    x0 = 40.0 * scale
    legend = [(ACC, "насосы вместе" if g.n_work > 1 else "насос")] + ([("#f3b98d", "один насос")] if g.n_work > 1 else [])
    if g.vfd and g.ratio and g.ratio < 0.995:
        legend.append(("#8f8a82", f"{fmt(g.ratio * 100, 0)} % оборотов"))
    legend += [(BLUE, "сеть"), (INK, "+ требуется"), (GREEN, "o рабочая точка")]
    for c, s in legend:
        if s[0] not in "+o":
            d.rectangle([x0, 48 * scale, x0 + 16 * scale, 52 * scale], fill=c)
            x0 += 21 * scale
        txt(s, x0, 41 * scale, c=c if s[0] in "+o" else INK, f=18)
        x0 += d.textlength(font.clean(s), font=fonts[18]) + 16 * scale
    buf = BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


__all__ = ["pump_chart", "P"]
