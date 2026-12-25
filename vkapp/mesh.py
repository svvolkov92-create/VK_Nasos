"""Форма деталей для 3D: арматура, насосы, щиты, баки, отводы. Каждая деталь собрана из выпуклых тел — граней с цветом.

Деталь строится в своих осях: x — по ходу трубы, y — вбок, z — вверх; потом ставится на место. Размеры не выходят за тела, по которым
проверяются коллизии.
"""
from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from math import cos, pi, sin, sqrt

from vkcore import sizes
from vkcore.room import P3, Thing

Face = tuple[list[P3], P3, str, str]           # вершины, наружная нормаль, цвет, чьё
Put = Callable[[float, float, float], P3]

STEEL, IRON, DARK, BLUE, RED, BRASS, RUBBER, WHITE, BLACK, YELLOW, GREEN = "#b4bac0", "#8d959c", "#6b7178", "#3f73ad", "#c43c2c", "#c9a34a", "#3b3b3d", "#eef0f0", "#26282a", "#e3b32c", "#3fa556"
MOTOR, FINS, COVER = "#3f7a52", "#356845", "#2f5a3d"


@lru_cache(maxsize=16)
def ring(n: int) -> list[tuple[float, float]]:
    return [(cos(2 * pi * (i + 0.5) / n), sin(2 * pi * (i + 0.5) / n)) for i in range(n)]


class Mesh:
    """Копилка граней одной детали."""

    def __init__(self, put: Put, own: str):
        self.put, self.own, self.out = put, own, []      # type: ignore[var-annotated]

    def hull(self, faces: list[list[P3]], cols: list[str], center: P3) -> None:
        """Выпуклое тело: наружу — от центра. Работает и для зеркально поставленных агрегатов."""
        c = self.put(*center)
        for f, col in zip(faces, cols, strict=True):
            ps = [self.put(*p) for p in f]
            a, b, d = ps[0], ps[1], ps[2]
            u, v = (b[0] - a[0], b[1] - a[1], b[2] - a[2]), (d[0] - b[0], d[1] - b[1], d[2] - b[2])
            n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
            q = sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2])
            if q < 1e-12:
                continue
            s = 1 / q if n[0] * (a[0] - c[0]) + n[1] * (a[1] - c[1]) + n[2] * (a[2] - c[2]) > 0 else -1 / q
            self.out.append((ps, (n[0] * s, n[1] * s, n[2] * s), col, self.own))

    def rod(self, a: P3, b: P3, r0: float, r1: float | None = None, col: str = STEEL, n: int = 0, cap: str = "", alt: str = "") -> None:
        """Цилиндр или усечённый конус в любом направлении. cap — цвет торцов, alt — цвет через грань (рёбра двигателя)."""
        r1 = r0 if r1 is None else r1
        d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])
        ln = sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2])
        if ln < 1e-5:
            return
        d = (d[0] / ln, d[1] / ln, d[2] / ln)
        k = min(range(3), key=lambda i: abs(d[i]))
        e = (float(k == 0), float(k == 1), float(k == 2))
        u = (d[1] * e[2] - d[2] * e[1], d[2] * e[0] - d[0] * e[2], d[0] * e[1] - d[1] * e[0])
        q = sqrt(u[0] * u[0] + u[1] * u[1] + u[2] * u[2])
        u = (u[0] / q, u[1] / q, u[2] / q)
        v = (d[1] * u[2] - d[2] * u[1], d[2] * u[0] - d[0] * u[2], d[0] * u[1] - d[1] * u[0])
        big = max(r0, r1)
        n = n or (6 if big < 0.012 else 8 if big < 0.03 else 12 if big < 0.08 else 16)
        cs = ring(n)
        c0 = [(a[0] + (u[0] * p + v[0] * w) * r0, a[1] + (u[1] * p + v[1] * w) * r0, a[2] + (u[2] * p + v[2] * w) * r0) for p, w in cs]
        c1 = [(b[0] + (u[0] * p + v[0] * w) * r1, b[1] + (u[1] * p + v[1] * w) * r1, b[2] + (u[2] * p + v[2] * w) * r1) for p, w in cs]
        side = [[c0[i], c0[(i + 1) % n], c1[(i + 1) % n], c1[i]] for i in range(n)]
        if r1 < 1e-6:
            side = [f[:3] for f in side]
        ends = ([c0] if r0 > 1e-6 else []) + ([c1] if r1 > 1e-6 else [])
        self.hull([*side, *ends], [*(alt if alt and i % 2 else col for i in range(n)), *[cap or col] * len(ends)], ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2))

    def box(self, a: P3, b: P3, col: str, front: str = "") -> None:
        x0, y0, z0, x1, y1, z1 = *(min(p, q) for p, q in zip(a, b, strict=True)), *(max(p, q) for p, q in zip(a, b, strict=True))
        fs: list[list[P3]] = [[(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)],
                              [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)], [(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)]]
        self.hull(fs, [col, col, col, front or col, col, col], ((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2))

    def dome(self, a: P3, up: float, r: float, h: float, col: str) -> None:
        """Выпуклое днище вдоль z."""
        prof = [(cos(t * pi / 8), sin(t * pi / 8)) for t in range(5)]
        for (p, q), (s, t) in zip(prof, prof[1:], strict=False):
            self.rod((a[0], a[1], a[2] + up * q * h), (a[0], a[1], a[2] + up * t * h), p * r, max(s * r, 0.0), col, 16)


# ------------------------------------------------------------------------------ арматура: ось x от 0 до ln
def ends(m: Mesh, t: Thing, col: str = IRON) -> tuple[float, float, float]:
    """Присоединение: фланцы с болтами, муфты под ключ или ответные фланцы межфланцевой арматуры. Возвращает радиус трубы и где начинается корпус."""
    f, p, ln = sizes.flange(t.dn) / 2, t.dn / 2000 + 0.004, t.ln
    if t.conn == "thread":
        w = min(0.018 + t.dn / 4000, ln * 0.3)
        for x in (0.0, ln - w):
            m.rod((x, 0, 0), (x + w, 0, 0), p * 1.32, None, col, 6)
        return p, w, ln - w
    w = min(0.016, ln * 0.18)
    for x in (0.0, ln - w):
        m.rod((x, 0, 0), (x + w, 0, 0), f * 0.98, None, col, 16, STEEL)
    bolts(m, f, (0.0, ln), w)
    return p, w, ln - w


def bolts(m: Mesh, f: float, at: tuple[float, ...], w: float) -> None:
    k = 4 if f < 0.1 else 8
    for x in at:
        for i in range(k):
            a = 2 * pi * (i + 0.5) / k
            y, z = f * 0.8 * cos(a), f * 0.8 * sin(a)
            s = -0.006 if x == at[0] else 0.006
            m.rod((x + s, y, z), (x + (w if s < 0 else -w) * 1.4, y, z), max(f * 0.085, 0.006), None, DARK, 6)


def ball(m: Mesh, t: Thing) -> None:
    p, x0, x1 = ends(m, t, BRASS if t.conn == "thread" else IRON)
    c, r, f = t.ln / 2, p * 1.55, sizes.flange(t.dn) / 2
    col, h = BRASS if t.conn == "thread" else IRON, min((x1 - x0) / 2, r)
    m.rod((x0, 0, 0), (c - h * 0.45, 0, 0), p * 1.12, r, col)
    m.rod((c - h * 0.45, 0, 0), (c + h * 0.45, 0, 0), r, None, col)
    m.rod((c + h * 0.45, 0, 0), (x1, 0, 0), r, p * 1.12, col)
    top = f + 0.08
    m.rod((c, 0, r * 0.8), (c, 0, top), 0.011, None, STEEL)
    m.rod((c, 0, top - 0.004), (c, 0, top + 0.012), 0.017, None, DARK, 6)
    m.box((c - 0.018, -0.011, top - 0.004), (c + min(0.16, f + 0.05), 0.011, top + 0.006), RED)


def disk(m: Mesh, t: Thing) -> None:
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    m.rod((0, 0, 0), (t.ln, 0, 0), f * 0.86, None, BLUE, 16, IRON)
    for s in (-1, 1):                                        # ответные фланцы
        a = 0.0 if s < 0 else t.ln
        m.rod((a, 0, 0), (a + s * 0.014, 0, 0), f * 0.98, None, STEEL, 16)
    bolts(m, f, (-0.014, t.ln + 0.014), 0.014)
    top = f + 0.08
    m.rod((c, 0, f * 0.8), (c, 0, top - 0.016), 0.02, None, BLUE)
    m.rod((c, 0, top - 0.016), (c, 0, top - 0.004), 0.036, None, DARK, 8)
    m.box((c - 0.02, -0.012, top - 0.004), (c + min(0.16, f + 0.05), 0.012, top + 0.008), RED)


def gate(m: Mesh, t: Thing) -> None:
    p, x0, x1 = ends(m, t, BLUE)
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    w = min((x1 - x0) * 0.42, p * 1.5)
    m.rod((x0, 0, 0), (x1, 0, 0), p * 1.25, None, BLUE)
    m.rod((c, 0, -p * 1.35), (c, 0, f * 0.75), w, None, BLUE, 12)
    m.rod((c, 0, f * 0.75), (c, 0, f * 0.75 + 0.014), w * 1.15, None, IRON, 12)
    m.rod((c, 0, f * 0.75), (c, 0, f + 0.07), 0.012, None, STEEL)
    r, z = min(f * 0.8, 0.13), f + 0.07
    m.rod((c, 0, z), (c, 0, z + 0.013), r, None, RED, 16, "#8f2b20")
    m.rod((c, 0, z), (c, 0, z + 0.018), r * 0.25, None, DARK, 8)


def check(m: Mesh, t: Thing) -> None:
    col = BRASS if t.conn == "thread" else BLUE
    p, x0, x1 = ends(m, t, col)
    c, r = t.ln / 2, sizes.flange(t.dn) / 2 * 0.82
    m.rod((x0, 0, 0), (c, 0, 0), p * 1.15, r, col)
    m.rod((c, 0, 0), (x1, 0, 0), r, p * 1.15, col)
    m.rod((c, 0, r * 0.6), (c, 0, sizes.flange(t.dn) / 2 * 0.95), p * 0.5, None, IRON, 6)
    m.box((c - t.ln * 0.2, -r - 0.003, -0.006), (c + t.ln * 0.2, -r * 0.7, 0.006), WHITE)          # стрелка потока на корпусе


def strainer(m: Mesh, t: Thing) -> None:
    col = BRASS if t.conn == "thread" else BLUE
    p, x0, x1 = ends(m, t, col)
    f = sizes.flange(t.dn) / 2
    m.rod((x0, 0, 0), (x1, 0, 0), p * 1.3, None, col)
    d = min(f + 0.04, t.ln * 0.42) * 0.85
    a = (t.ln / 2 - d * 0.6, 0.0, 0.0)
    b = (a[0] + d, 0.0, -d)
    m.rod(a, b, p * 1.15, None, col)
    m.rod(b, (b[0] + 0.012, 0, b[2] - 0.012), p * 1.45, None, IRON, 12)
    m.rod((b[0] + 0.012, 0, b[2] - 0.012), (b[0] + 0.022, 0, b[2] - 0.022), 0.012, None, DARK, 6)


def flex(m: Mesh, t: Thing) -> None:
    p, x0, x1 = ends(m, t, STEEL)
    n, r = 3, sizes.flange(t.dn) / 2 * 0.8
    w = (x1 - x0) / n
    for i in range(n):
        a = x0 + i * w
        m.rod((a, 0, 0), (a + w / 2, 0, 0), p * 1.12, r, RUBBER)
        m.rod((a + w / 2, 0, 0), (a + w, 0, 0), r, p * 1.12, RUBBER)


def meter(m: Mesh, t: Thing) -> None:
    p, x0, x1 = ends(m, t, BLUE)
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    r = f * 0.68
    m.rod((x0, 0, 0), (x1, 0, 0), p * 1.35, None, BLUE)
    m.rod((c, 0, -p * 1.4), (c, 0, f * 0.8), r, None, BLUE)
    m.rod((c, 0, f * 0.8), (c, 0, f + 0.07), r * 0.9, None, BRASS)
    m.rod((c, 0, f + 0.07), (c, 0, f + 0.082), r * 0.96, None, DARK, 16, WHITE)
    m.box((c - r * 0.5, -r * 0.16, f + 0.082), (c + r * 0.5, r * 0.16, f + 0.085), BLACK)          # окошко счётного механизма
    m.box((c - r * 0.42, -r * 0.1, f + 0.085), (c + r * 0.25, r * 0.1, f + 0.086), WHITE)


def regulator(m: Mesh, t: Thing) -> None:
    p, x0, x1 = ends(m, t, BLUE)
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    m.rod((x0, 0, 0), (x1, 0, 0), p * 1.3, None, BLUE)
    r = f * 0.58
    m.rod((c, 0, -p * 1.3), (c, 0, f * 0.55), r, None, BLUE)
    m.rod((c, 0, f * 0.55), (c, 0, f * 0.55 + 0.012), r * 1.02, None, IRON, 12)
    m.rod((c, 0, f * 0.55 + 0.012), (c, 0, f + 0.08), r * 0.9, r * 0.45, BLUE)
    m.rod((c, 0, f + 0.08), (c, 0, f + 0.115), r * 0.3, None, STEEL, 6)


def driven(m: Mesh, t: Thing) -> None:
    disk_body = Thing("disk", t.a, t.way, t.ln, t.dn, t.conn)
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    m.rod((0, 0, 0), (t.ln, 0, 0), f * 0.86, None, BLUE, 16, IRON)
    bolts(m, f, (0.0, disk_body.ln), 0.012)
    m.rod((c, 0, f * 0.7), (c, 0, f + 0.03), 0.02, None, STEEL)
    r = f * 0.42
    m.box((c - r, -r, f + 0.03), (c + r, r, f + 0.11), YELLOW)
    m.box((c - r * 0.5, -r * 0.5, f + 0.11), (c + r * 0.5, r * 0.5, f + 0.118), BLACK)


def dial(m: Mesh, t: Thing) -> None:
    """Манометр: штуцер, трёхходовой кран, циферблат к лицевой стороне. Ось z от 0 до ln."""
    h = t.ln
    m.rod((0, 0, 0), (0, 0, h), 0.007, None, BRASS)
    m.rod((0, 0, h * 0.55), (0, 0, h * 0.7), 0.014, None, BRASS, 6)
    if t.kind == "gauge":
        m.rod((0, -0.012, h + 0.033), (0, 0.011, h + 0.033), 0.034, None, DARK, 14, WHITE)
        m.box((-0.003, 0.011, h + 0.03), (0.017, 0.0125, h + 0.035), RED)
    else:
        m.rod((0, 0, h), (0, 0, h + 0.05), 0.017, None, STEEL)
        m.rod((0, 0, h + 0.05), (0, 0, h + 0.065), 0.012, 0.007, BLACK)


# ------------------------------------------------------------------------------ насосы: ось x от фланца до фланца, z — от оси патрубков
def terminal(d: float, w: float) -> float:
    """На сколько клеммная коробка выступает за двигатель: по ширине насоса из каталога."""
    return min(w / 2, d / 2 + 0.09) - d / 2 if w > d * 1.15 else 0.0


def head(m: Mesh, c: float, z0: float, z1: float, r: float, box: float) -> None:
    """Электродвигатель: рёбра, кожух вентилятора, клеммная коробка."""
    h = z1 - z0
    m.rod((c, 0, z0), (c, 0, z0 + h * 0.06), r, None, IRON, 20)
    m.rod((c, 0, z0 + h * 0.06), (c, 0, z0 + h * 0.76), r * 0.93, None, MOTOR, 24, "", FINS)
    m.rod((c, 0, z0 + h * 0.76), (c, 0, z0 + h * 0.95), r * 0.97, None, COVER, 16)
    m.rod((c, 0, z0 + h * 0.95), (c, 0, z1), r * 0.97, r * 0.8, COVER, 16, BLACK)
    if box > 0.02:
        a, b = z0 + h * 0.36, z0 + h * 0.72
        m.box((c - 0.045, -r * 0.8, a), (c + 0.045, -r - box, b), IRON)
        m.box((c - 0.05, -r - box + 0.012, a - 0.004), (c + 0.05, -r - box, b + 0.004), COVER)


def stage(m: Mesh, t: Thing) -> None:
    axis, mot, h, d, w = t.size
    f, c, p = sizes.flange(t.dn) / 2 * 0.8, t.ln / 2, t.dn / 2000 + 0.004
    rb = max(d * 0.36, 0.05)
    low, top = -axis, max(mot, axis * 1.4) - axis
    for x0, x1 in ((0.0, 0.016), (t.ln - 0.016, t.ln)):
        m.rod((x0, 0, 0), (x1, 0, 0), f, None, IRON, 14, STEEL)
    m.rod((0.016, 0, 0), (t.ln - 0.016, 0, 0), min(p * 1.35, f * 0.9), None, IRON)
    m.rod((c, 0, low), (c, 0, low + 0.02), rb * 0.99, None, DARK, 16)
    knee = axis * 0.75
    m.rod((c, 0, low + 0.02), (c, 0, knee), rb * 0.98, None, IRON)
    neck = top - min(0.12, (top - knee) * 0.3)                # выше — фонарь с муфтой
    m.rod((c, 0, knee), (c, 0, neck - 0.03), rb * 0.8, None, "#c9ced3", 16)
    k = max(1, min(int((neck - 0.03 - knee) / 0.09), 7))
    for i in range(1, k + 1):                                 # ступени
        z = knee + (neck - 0.03 - knee) * i / (k + 1)
        m.rod((c, 0, z - 0.003), (c, 0, z + 0.003), rb * 0.83, None, STEEL, 16)
    for i in range(4):                                        # стяжные шпильки
        a = pi / 4 + i * pi / 2
        x, y = c + rb * 0.9 * cos(a), rb * 0.9 * sin(a)
        m.rod((x, y, knee), (x, y, neck), 0.006, None, DARK, 6)
    m.rod((c, 0, neck - 0.03), (c, 0, neck), rb * 0.98, None, IRON)
    m.rod((c, 0, neck), (c, 0, top), rb * 0.62, None, DARK, 12, "", STEEL)
    m.rod((c, 0, top - 0.012), (c, 0, top), rb * 0.98, None, IRON)
    head(m, c, mot - axis, h - axis, d / 2, terminal(d, w))


def inline(m: Mesh, t: Thing) -> None:
    axis, mot, h, d, w = t.size
    f, c, p = sizes.flange(t.dn) / 2 * 0.8, t.ln / 2, t.dn / 2000 + 0.004
    rb = max(d * 0.36, 0.05)
    for x0, x1 in ((0.0, 0.018), (t.ln - 0.018, t.ln)):
        m.rod((x0, 0, 0), (x1, 0, 0), f, None, BLUE, 14, STEEL)
    m.rod((0.018, 0, 0), (t.ln - 0.018, 0, 0), min(p * 1.35, f * 0.92), None, BLUE)
    top = max(mot, axis * 1.4) - axis
    m.rod((c, 0, -axis), (c, 0, -axis * 0.55), rb * 0.55, rb * 0.6, BLUE)
    m.rod((c, 0, -axis * 0.55), (c, 0, min(axis * 0.7, top * 0.6)), rb * 0.99, None, BLUE, 18)          # улитка
    z = min(axis * 0.7, top * 0.6)
    m.rod((c, 0, z), (c, 0, z + 0.012), rb * 0.95, None, IRON, 16)
    m.rod((c, 0, z + 0.012), (c, 0, top), rb * 0.62, rb * 0.85, DARK, 12)
    head(m, c, mot - axis, h - axis, d / 2, terminal(d, w))


def wet(m: Mesh, t: Thing) -> None:
    axis, _, h, d, _ = t.size
    f, c, p = sizes.flange(t.dn) / 2 * 0.8, t.ln / 2, t.dn / 2000 + 0.004
    for x0, x1 in ((0.0, 0.014), (t.ln - 0.014, t.ln)):
        m.rod((x0, 0, 0), (x1, 0, 0), f, None, IRON, 12)
    m.rod((0.014, 0, 0), (t.ln - 0.014, 0, 0), min(p * 1.3, f * 0.9), None, RED)
    r, z0, z1 = d / 2, -axis, h - axis
    m.rod((c, 0, z0), (c, 0, z0 + (z1 - z0) * 0.45), r * 0.7, r * 0.9, RED)
    m.rod((c, 0, z0 + (z1 - z0) * 0.45), (c, 0, z1 - 0.012), r * 0.98, None, DARK)
    m.rod((c, 0, z1 - 0.012), (c, 0, z1), r * 0.9, r * 0.7, BLACK, 14, GREEN)


# ------------------------------------------------------------------------------ щиты, баки, резервуар, водоподготовка: x — длина, y — от стены
def panel(m: Mesh, t: Thing) -> None:
    ln, b, h = t.size
    m.box((0, 0, 0), (ln, b * 0.93, h), "#cfd3d6")
    m.box((0.02, b * 0.93, 0.02), (ln - 0.02, b * 0.97, h - 0.02), "#dde0e2")          # дверца
    y0, y1 = b * 0.97, b * 0.985
    m.box((ln * 0.16, y0, h * 0.72), (ln * 0.62, y1, h * 0.86), BLACK)                  # экран контроллера
    m.box((ln * 0.19, y1, h * 0.745), (ln * 0.59, b * 0.99, h * 0.835), "#5fb6c9")
    for i, col in enumerate((GREEN, YELLOW, RED)):
        x = ln * (0.2 + 0.16 * i)
        m.rod((x, y0, h * 0.62), (x, b * 0.995, h * 0.62), min(0.014, ln * 0.03), None, col, 10)
    m.box((ln * 0.72, y0, h * 0.68), (ln * 0.86, y1, h * 0.86), YELLOW)                 # вводной рубильник
    m.box((ln * 0.77, y1, h * 0.7), (ln * 0.81, b * 0.998, h * 0.84), RED)
    m.box((ln * 0.9, y0, h * 0.42), (ln * 0.93, b * 0.995, h * 0.56), DARK)             # ручка
    for i in range(4):                                                                  # решётка
        m.box((ln * 0.3, y0, h * (0.1 + 0.035 * i)), (ln * 0.7, y1, h * (0.115 + 0.035 * i)), DARK)


def tank(m: Mesh, t: Thing) -> None:
    d, _, h = t.size
    r, z0 = d / 2 * 0.985, 0.12 if h > 0.3 else 0.02
    cap = min(r * 0.45, (h - z0) * 0.25)
    m.rod((0, 0, z0 + cap), (0, 0, h - cap), r, None, RED, 24)
    m.dome((0, 0, h - cap), 1, r, cap, RED)
    m.dome((0, 0, z0 + cap), -1, r, cap, RED)
    for z in (z0 + cap, h - cap):
        m.rod((0, 0, z - 0.004), (0, 0, z + 0.004), d / 2 * 0.998, None, "#a03326", 24)          # сварные швы
    for i in range(3):
        a = pi / 6 + i * 2 * pi / 3
        x, y = r * 0.62 * cos(a), r * 0.62 * sin(a)
        m.box((x - 0.018, y - 0.018, 0.0), (x + 0.018, y + 0.018, z0 + cap * 0.6), DARK)
        m.box((x - 0.035, y - 0.035, 0.0), (x + 0.035, y + 0.035, 0.008), DARK)
    m.rod((0, 0, 0.06 if h > 0.3 else 0.0), (0, 0, z0 + cap * 0.2), 0.02, None, STEEL)
    m.box((-r * 0.3, r * 0.955, h * 0.5), (r * 0.3, d / 2, h * 0.62), WHITE)              # табличка


def reservoir(m: Mesh, t: Thing) -> None:
    ln, b, h = t.size
    m.box((0.015, 0.015, 0), (ln - 0.015, b - 0.015, h - 0.03), "#5f93b8")
    n = max(2, int(ln / 0.5))
    for i in range(n + 1):
        x = 0.02 + (ln - 0.04) * i / n
        m.box((x - 0.02, 0, 0), (x + 0.02, b, h - 0.03), "#4d7c9d")
    m.box((0, 0, h - 0.03), (ln, b, h - 0.012), "#6fa2c6")
    m.rod((ln * 0.5, b * 0.5, h - 0.012), (ln * 0.5, b * 0.5, h), min(0.3, b * 0.3), None, DARK, 18)
    m.box((ln * 0.2 - 0.01, b - 0.012, h * 0.15), (ln * 0.2 + 0.01, b, h * 0.85), WHITE)          # указатель уровня


def softener(m: Mesh, t: Thing) -> None:
    ln, b, h = t.size
    r = min(b * 0.45, ln * 0.16)
    for x in (ln * 0.2, ln * 0.52):
        m.rod((x, b / 2, 0), (x, b / 2, 0.06), r * 0.9, None, BLACK)
        m.rod((x, b / 2, 0.06), (x, b / 2, h * 0.8), r, None, "#3d6f9e", 18)
        m.dome((x, b / 2, h * 0.8), 1, r, h * 0.07, "#3d6f9e")
        m.rod((x, b / 2, h * 0.87), (x, b / 2, h * 0.99), r * 0.5, None, BLACK, 12)
        m.box((x - r * 0.35, b / 2 + r * 0.45, h * 0.89), (x + r * 0.35, b / 2 + r * 0.55, h * 0.96), "#5fb6c9")
    m.rod((ln * 0.84, b / 2, 0), (ln * 0.84, b / 2, h * 0.45), r * 0.98, None, "#d8d3c6", 18, BLACK)


FORMS: dict[str, Callable[[Mesh, Thing], None]] = {"ball": ball, "disk": disk, "gate": gate, "check": check, "filter": strainer, "flex": flex, "meter": meter, "prv": regulator, "evalve": driven, "gauge": dial, "sensor": dial, "stage": stage, "inline": inline, "wet": wet,
                                                   "panel": panel, "tank": tank, "res": reservoir, "wt": softener}


def faces(t: Thing, world: Callable[[P3], P3], own: str) -> list[Face]:
    """Грани детали на своём месте."""
    ax, ay, az = t.a

    def put(x: float, y: float, z: float) -> P3:
        return world((ax + x, ay + y, az + z) if t.way in "xz" else (ax - y, ay + x, az + z))
    m = Mesh(put, own)
    FORMS[t.kind](m, t)
    return m.out


# ------------------------------------------------------------------------------ трубы помещения
def elbow(p: P3, w0: P3, w1: P3, k: float, r: float, col: str, own: str) -> list[Face]:
    """Крутоизогнутый отвод: дуга радиуса k из точки p + w0·k в p + w1·k."""
    m = Mesh(lambda x, y, z: (x, y, z), own)
    c = tuple(p[i] + (w0[i] + w1[i]) * k for i in range(3))
    n = 5
    pts = [tuple(c[i] - w1[i] * k * cos(t * pi / 2 / n) - w0[i] * k * sin(t * pi / 2 / n) for i in range(3)) for t in range(n + 1)]
    for a, b in zip(pts, pts[1:], strict=False):
        m.rod(a, b, r, None, col, 12)                        # type: ignore[arg-type]
    for a, b in ((pts[0], pts[1]), (pts[-1], pts[-2])):      # сварной шов или раструб
        d = tuple(b[i] - a[i] for i in range(3))
        m.rod(a, tuple(a[i] + d[i] * 0.25 for i in range(3)), r * 1.12, None, col, 12)      # type: ignore[arg-type]
    return m.out


def joint(solids: list[tuple[P3, P3, float, str]], col: str, own: str) -> list[Face]:
    """Тройник, муфта, отвод у патрубка: корпус и буртики по концам."""
    m = Mesh(lambda x, y, z: (x, y, z), own)
    for a, b, r, _ in solids:
        d = tuple(b[i] - a[i] for i in range(3))
        m.rod(a, b, r * 0.93, None, col, 12)
        m.rod(tuple(a[i] + d[i] * 0.72 for i in range(3)), b, r, None, col, 12)          # type: ignore[arg-type]
    return m.out


__all__ = ["Face", "Mesh", "elbow", "faces", "joint"]
