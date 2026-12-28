"""Форма деталей для 3D: арматура, насосы, щиты, баки, отводы. Каждая деталь собрана из выпуклых тел — граней с цветом.

Деталь строится в своих осях: x — по ходу трубы, y — вбок, z — вверх; потом ставится на место. Размеры не выходят за тела, по которым
проверяются коллизии.
"""
from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from math import cos, pi, sin, sqrt

from vkcore import sizes
from vkcore.room import LEG, LEGS, P3, Thing, tank_base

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
    top, end = f + 0.08, c + min(0.16, f + 0.05)
    m.rod((c, 0, r * 0.8), (c, 0, r * 0.8 + 0.018), min(p * 0.7, 0.022), None, col, 6)          # сальник
    m.rod((c, 0, r * 0.8), (c, 0, top), 0.009, None, STEEL)
    m.box((c - 0.018, -0.010, top - 0.004), (c + (end - c) * 0.45, 0.010, top + 0.001), STEEL)
    m.box((c + (end - c) * 0.35, -0.012, top - 0.005), (end, 0.012, top + 0.006), RED)          # рукоять в чехле
    m.rod((c, 0, top - 0.004), (c, 0, top + 0.010), 0.010, None, DARK, 6)


def disk(m: Mesh, t: Thing) -> None:
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    m.rod((0, 0, 0), (t.ln, 0, 0), f * 0.84, None, BLUE, 16, IRON)
    for i in range(4):                                       # ушки корпуса под шпильки
        a = pi / 4 + i * pi / 2
        m.rod((0, f * 0.8 * cos(a), f * 0.8 * sin(a)), (t.ln, f * 0.8 * cos(a), f * 0.8 * sin(a)), f * 0.15, None, BLUE, 8)
    for s in (-1, 1):                                        # ответные фланцы с воротником
        a = 0.0 if s < 0 else t.ln
        m.rod((a, 0, 0), (a + s * 0.014, 0, 0), f * 0.98, None, STEEL, 16)
        m.rod((a + s * 0.014, 0, 0), (a + s * 0.026, 0, 0), t.dn / 2000 * 1.35 + 0.004, t.dn / 2000 + 0.005, STEEL, 14)
    bolts(m, f, (-0.014, t.ln + 0.014), 0.014)
    top, end = f + 0.08, c + min(0.16, f + 0.05)
    m.rod((c, 0, f * 0.8), (c, 0, top - 0.016), 0.02, None, BLUE)
    if t.kind == "disk_k":                                   # блок концевых выключателей: положение видно на посту
        m.box((c - 0.03, -0.033, top - 0.016), (c + 0.03, 0.033, top + 0.034), DARK)
        m.rod((c, 0, top + 0.034), (c, 0, top + 0.05), 0.02, 0.014, YELLOW, 12, RED)
        m.rod((c - 0.03, 0.02, top + 0.006), (c - 0.044, 0.02, top + 0.006), 0.008, None, BLACK, 8)          # кабельный ввод
        m.box((c + 0.028, -0.011, top - 0.012), (end, 0.011, top - 0.002), RED)
        return
    m.box((c - 0.034, -0.034, top - 0.016), (c + 0.034, 0.034, top - 0.012), STEEL)          # гребёнка положений
    m.rod((c, 0, top - 0.012), (c, 0, top - 0.004), 0.022, None, DARK, 8)
    m.box((c - 0.02, -0.010, top - 0.004), (c + (end - c) * 0.5, 0.010, top + 0.004), DARK)
    m.box((c + (end - c) * 0.4, -0.012, top - 0.005), (end, 0.012, top + 0.008), RED)


def gate(m: Mesh, t: Thing) -> None:
    p, x0, x1 = ends(m, t, BLUE)
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    w = min((x1 - x0) * 0.42, p * 1.5)
    m.rod((x0, 0, 0), (x1, 0, 0), p * 1.25, None, BLUE)
    m.rod((c, 0, -p * 1.35), (c, 0, f * 0.6), w, None, BLUE, 12)
    for z in (f * 0.6, f * 0.6 + 0.012):                     # разъём корпуса и крышки
        m.rod((c, 0, z), (c, 0, z + 0.01), w * 1.18, None, IRON if z > f * 0.6 else BLUE, 12)
    for i in range(6):
        a = 2 * pi * (i + 0.5) / 6
        m.rod((c + w * 1.04 * cos(a), w * 1.04 * sin(a), f * 0.6 - 0.005), (c + w * 1.04 * cos(a), w * 1.04 * sin(a), f * 0.6 + 0.029), 0.005, None, DARK, 6)
    m.rod((c, 0, f * 0.6 + 0.022), (c, 0, f + 0.03), w * 0.62, w * 0.34, BLUE, 12)
    m.rod((c, 0, f + 0.03), (c, 0, f + 0.07), 0.010, None, STEEL)
    wheel(m, (c, 0.0, f + 0.076), min(f * 0.8, 0.13))


def wheel(m: Mesh, c: P3, r: float) -> None:
    """Маховик: обод, спицы, гайка."""
    x, y, z = c
    pts = [(x + r * 0.94 * p, y + r * 0.94 * q, z) for p, q in ring(14)]
    for a, b in zip(pts, [*pts[1:], pts[0]], strict=True):
        m.rod(a, b, 0.0075, None, RED, 6)
    for i in range(4):
        a = pi / 4 + i * pi / 2
        m.rod((x, y, z), (x + r * 0.92 * cos(a), y + r * 0.92 * sin(a), z), 0.006, None, RED, 6)
    m.rod((x, y, z - 0.006), (x, y, z + 0.011), max(r * 0.2, 0.014), None, DARK, 6)


def check(m: Mesh, t: Thing) -> None:
    col = BRASS if t.conn == "thread" else BLUE
    p, x0, x1 = ends(m, t, col)
    c, r = t.ln / 2, sizes.flange(t.dn) / 2 * 0.82
    m.rod((x0, 0, 0), (c, 0, 0), p * 1.15, r, col)
    m.rod((c, 0, 0), (x1, 0, 0), r, p * 1.15, col)
    top = sizes.flange(t.dn) / 2 * 0.95
    m.rod((c, 0, r * 0.6), (c, 0, top - 0.006), p * 0.55, None, col, 10)
    m.rod((c, 0, top - 0.006), (c, 0, top), p * 0.7, None, IRON, 6)
    for i in range(4) if t.dn >= 50 else ():
        a = pi / 4 + i * pi / 2
        m.rod((c + p * 0.55 * cos(a), p * 0.55 * sin(a), top - 0.002), (c + p * 0.55 * cos(a), p * 0.55 * sin(a), top + 0.003), 0.004, None, DARK, 6)
    y = -r - 0.003
    m.box((c - t.ln * 0.2, y, -0.006), (c + t.ln * 0.1, -r * 0.7, 0.006), WHITE)          # стрелка потока на корпусе
    m.rod((c + t.ln * 0.1, y + 0.004, 0), (c + t.ln * 0.22, y + 0.004, 0), 0.013, 0.0, WHITE, 6)


def strainer(m: Mesh, t: Thing) -> None:
    col = BRASS if t.conn == "thread" else BLUE
    p, x0, x1 = ends(m, t, col)
    f = sizes.flange(t.dn) / 2
    m.rod((x0, 0, 0), (x1, 0, 0), p * 1.3, None, col)
    d = min(f + 0.04, t.ln * 0.42) * 0.85
    a = (t.ln / 2 - d * 0.6, 0.0, 0.0)
    b = (a[0] + d, 0.0, -d)
    m.rod(a, b, p * 1.15, None, col)
    e = (b[0] + 0.012, 0.0, b[2] - 0.012)
    m.rod(b, e, p * 1.45, None, IRON, 12)                    # крышка сетки
    for i in range(4) if t.dn >= 50 else ():
        g = pi / 4 + i * pi / 2
        u, v = p * 1.22 * cos(g), p * 1.22 * sin(g)          # в плоскости крышки: ось отвода — (1, 0, −1)
        m.rod((e[0] + u * 0.707, v, e[2] + u * 0.707), (e[0] + u * 0.707 + 0.005, v, e[2] + u * 0.707 - 0.005), 0.006, None, DARK, 6)
    m.rod(e, (b[0] + 0.022, 0, b[2] - 0.022), 0.012, None, DARK, 6)          # пробка промывки
    m.box((t.ln * 0.3, -p * 1.3 - 0.003, -0.005), (t.ln * 0.6, -p, 0.005), WHITE)


def flex(m: Mesh, t: Thing) -> None:
    p, x0, x1 = ends(m, t, STEEL)
    r = sizes.flange(t.dn) / 2 * 0.74
    c, w = t.ln / 2, (x1 - x0)
    m.rod((x0, 0, 0), (x0 + w * 0.16, 0, 0), p * 1.5, p * 1.2, RUBBER)
    for a, b, q0, q1 in ((x0 + w * 0.16, c - w * 0.12, p * 1.2, r), (c - w * 0.12, c + w * 0.12, r, r), (c + w * 0.12, x1 - w * 0.16, r, p * 1.2)):          # шаровая волна
        m.rod((a, 0, 0), (b, 0, 0), q0, q1, RUBBER)
    m.rod((x1 - w * 0.16, 0, 0), (x1, 0, 0), p * 1.2, p * 1.5, RUBBER)
    m.rod((c - 0.004, 0, 0), (c + 0.004, 0, 0), r * 1.02, None, BLACK, 16)
    if t.dn >= 65 and t.conn == "flange":                    # тяги, ограничивающие растяжение
        f = sizes.flange(t.dn) / 2 * 0.9
        for i in range(2):
            y = f * (1 if i else -1)
            m.rod((0.0, y, 0), (t.ln, y, 0), 0.006, None, STEEL, 6)


def meter(m: Mesh, t: Thing) -> None:
    p, x0, x1 = ends(m, t, BLUE)
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    r = f * 0.68
    m.rod((x0, 0, 0), (x1, 0, 0), p * 1.35, None, BLUE)
    m.rod((c, 0, -p * 1.4), (c, 0, f * 0.72), r, None, BLUE)
    m.rod((c, 0, f * 0.72), (c, 0, f * 0.8), r * 1.1, None, BLUE, 16)
    for i in range(6) if t.dn >= 40 else ():
        a = 2 * pi * (i + 0.5) / 6
        m.rod((c + r * 0.98 * cos(a), r * 0.98 * sin(a), f * 0.72), (c + r * 0.98 * cos(a), r * 0.98 * sin(a), f * 0.8 + 0.006), 0.006, None, DARK, 6)
    m.rod((c, 0, f * 0.8), (c, 0, f + 0.07), r * 0.86, None, BRASS)
    m.rod((c, 0, f + 0.07), (c, 0, f + 0.082), r * 0.96, None, DARK, 16, WHITE)
    m.box((c - r * 0.55, -r * 0.16, f + 0.082), (c + r * 0.4, r * 0.16, f + 0.085), BLACK)          # счётный механизм: барабаны и стрелка
    for i in range(5):
        a = c - r * 0.5 + r * 0.17 * i
        m.box((a, -r * 0.11, f + 0.085), (a + r * 0.13, r * 0.11, f + 0.086), WHITE if i < 4 else RED)
    m.rod((c + r * 0.3, -r * 0.45, f + 0.082), (c + r * 0.3, -r * 0.45, f + 0.084), r * 0.2, None, WHITE, 12)
    m.rod((c - r * 0.8, 0, f + 0.04), (c - r * 1.02, 0, f + 0.04), 0.008, None, BLACK, 8)          # импульсный выход
    m.rod((c, r * 0.8, f + 0.03), (c, r * 0.95, f + 0.03), 0.009, None, "#c0453a", 8)          # пломба


def regulator(m: Mesh, t: Thing) -> None:
    p, x0, x1 = ends(m, t, BLUE)
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    m.rod((x0, 0, 0), (x1, 0, 0), p * 1.3, None, BLUE)
    r = f * 0.58
    m.rod((c, 0, -p * 1.3), (c, 0, f * 0.55), r * 0.9, None, BLUE)
    m.rod((c, 0, f * 0.55), (c, 0, f * 0.55 + 0.016), r * 1.02, None, IRON, 16)          # мембрана между фланцами крышки
    for i in range(6):
        a = 2 * pi * (i + 0.5) / 6
        m.rod((c + r * 0.88 * cos(a), r * 0.88 * sin(a), f * 0.55 - 0.004), (c + r * 0.88 * cos(a), r * 0.88 * sin(a), f * 0.55 + 0.021), 0.005, None, DARK, 6)
    m.rod((c, 0, f * 0.55 + 0.016), (c, 0, f + 0.075), r * 0.8, r * 0.42, BLUE)
    m.rod((c, 0, f + 0.075), (c, 0, f + 0.095), r * 0.26, None, STEEL, 6)          # настроечный винт с контргайкой
    m.rod((c, 0, f + 0.095), (c, 0, f + 0.115), r * 0.14, None, STEEL, 6)
    z = f * 0.55 + 0.03
    m.rod((x1 - 0.02, 0, p * 1.2), (x1 - 0.02, 0, z), 0.004, None, BRASS, 6)          # импульсная трубка
    m.rod((x1 - 0.02, 0, z), (c + r * 0.6, 0, z), 0.004, None, BRASS, 6)
    m.box((c - 0.02, -r * 0.92, -0.01), (c + 0.02, -r * 0.8, 0.012), WHITE)


def driven(m: Mesh, t: Thing) -> None:
    f, c = sizes.flange(t.dn) / 2, t.ln / 2
    m.rod((0, 0, 0), (t.ln, 0, 0), f * 0.86, None, BLUE, 16, IRON)
    bolts(m, f, (0.0, t.ln), 0.012)
    m.rod((c, 0, f * 0.7), (c, 0, f + 0.022), 0.02, None, BLUE)
    r = f * 0.42
    m.box((c - r * 0.7, -r * 0.7, f + 0.022), (c + r * 0.7, r * 0.7, f + 0.03), STEEL)          # монтажная площадка
    m.box((c - r, -r, f + 0.03), (c + r, r, f + 0.085), YELLOW)
    m.box((c - r * 0.94, -r * 0.94, f + 0.085), (c + r * 0.94, r * 0.94, f + 0.105), "#c89a20")
    m.rod((c, 0, f + 0.105), (c, 0, f + 0.118), r * 0.42, r * 0.34, BLACK, 14, GREEN)          # указатель положения
    m.rod((c, r * 0.99, f + 0.055), (c, r * 1.08, f + 0.055), r * 0.3, None, DARK, 12)          # ручной дублёр
    for s in (-1, 1):
        m.rod((c + s * r * 0.45, -r, f + 0.05), (c + s * r * 0.45, -r * 1.08, f + 0.05), 0.008, None, BLACK, 8)          # кабельные вводы
    m.box((c - r * 0.6, r * 0.995, f + 0.07), (c + r * 0.1, r * 1.01, f + 0.083), WHITE)


def dial(m: Mesh, t: Thing) -> None:
    """Манометр: штуцер, трёхходовой кран, циферблат к лицевой стороне. Ось z от 0 до ln."""
    h = t.ln
    m.rod((0, 0, 0), (0, 0, h), 0.006, None, BRASS)
    m.rod((0, 0, 0), (0, 0, 0.012), 0.013, None, STEEL, 8)          # бобышка
    m.rod((0, 0, h * 0.5), (0, 0, h * 0.72), 0.013, None, BRASS, 6)
    m.rod((-0.02, 0, h * 0.61), (0.02, 0, h * 0.61), 0.007, None, BRASS, 6)
    m.box((-0.004, -0.02, h * 0.61 - 0.004), (0.004, -0.011, h * 0.61 + 0.022), RED)          # флажок крана
    if t.kind == "gauge":
        m.rod((0, 0, h - 0.008), (0, 0, h + 0.002), 0.010, None, BRASS, 6)
        m.rod((0, -0.012, h + 0.033), (0, 0.010, h + 0.033), 0.034, None, DARK, 18, WHITE)
        for i in range(7):                                   # шкала
            a = pi * (1.25 - 1.5 * i / 6)
            x, z = 0.027 * cos(a), h + 0.033 + 0.027 * sin(a)
            m.box((x - 0.0018, 0.010, z - 0.0018), (x + 0.0018, 0.0112, z + 0.0018), BLACK if i < 5 else RED)
        m.rod((0, 0.011, h + 0.033), (0.013, 0.011, h + 0.051), 0.0016, None, RED, 6)
        m.rod((0, 0.010, h + 0.033), (0, 0.0125, h + 0.033), 0.004, None, BLACK, 8)
    else:
        m.rod((0, 0, h), (0, 0, h + 0.012), 0.014, None, STEEL, 6)
        m.rod((0, 0, h + 0.012), (0, 0, h + 0.05), 0.016, None, STEEL)
        m.rod((0, 0, h + 0.05), (0, 0, h + 0.062), 0.012, 0.008, BLACK)
        m.rod((0, 0, h + 0.062), (0, 0, h + 0.07), 0.004, None, BLACK, 6)


# ------------------------------------------------------------------------------ насосы: ось x от фланца до фланца, z — от оси патрубков
def terminal(d: float, w: float) -> float:
    """На сколько клеммная коробка выступает за двигатель: по ширине насоса из каталога."""
    return min(w / 2, d / 2 + 0.09) - d / 2 if w > d * 1.15 else 0.0


def head(m: Mesh, c: float, z0: float, z1: float, r: float, box: float) -> None:
    """Электродвигатель: рёбра, кожух вентилятора, клеммная коробка с вводами, рым-болт, табличка."""
    h = z1 - z0
    m.rod((c, 0, z0), (c, 0, z0 + h * 0.05), r, None, IRON, 20)
    for i in range(4):                                       # болты фланца двигателя
        a = pi / 4 + i * pi / 2
        m.rod((c + r * 0.9 * cos(a), r * 0.9 * sin(a), z0 - 0.004), (c + r * 0.9 * cos(a), r * 0.9 * sin(a), z0 + h * 0.05 + 0.006), 0.007, None, DARK, 6)
    m.rod((c, 0, z0 + h * 0.05), (c, 0, z0 + h * 0.74), r * 0.93, None, MOTOR, 28, "", FINS)
    m.rod((c, 0, z0 + h * 0.74), (c, 0, z0 + h * 0.77), r * 0.99, None, IRON, 18)
    m.rod((c, 0, z0 + h * 0.77), (c, 0, z0 + h * 0.95), r * 0.97, None, COVER, 18)
    m.rod((c, 0, z0 + h * 0.95), (c, 0, z1), r * 0.97, r * 0.8, COVER, 18, BLACK)
    for q in (0.3, 0.55):                                    # решётка вентилятора
        m.rod((c, 0, z1 - 0.0005), (c, 0, z1 + 0.001), r * q, None, COVER if q > 0.4 else BLACK, 12)
    m.box((c + r * 0.86, -r * 0.3, z0 + h * 0.36), (c + r * 0.945, r * 0.3, z0 + h * 0.52), WHITE)          # табличка
    if box > 0.02:
        a, b = z0 + h * 0.36, z0 + h * 0.72
        m.box((c - 0.045, -r * 0.8, a), (c + 0.045, -r - box, b), IRON)
        m.box((c - 0.05, -r - box + 0.012, a - 0.004), (c + 0.05, -r - box, b + 0.004), COVER)
        for s in (-1, 1):
            m.rod((c + s * 0.022, -r - box * 0.55, a), (c + s * 0.022, -r - box * 0.55, a - 0.02), 0.011, 0.007, BLACK, 8)
    else:
        m.box((c - 0.04, -r * 0.8, z0 + h * 0.4), (c + 0.04, -r * 0.995, z0 + h * 0.66), IRON)


def stage(m: Mesh, t: Thing) -> None:
    axis, mot, h, d, w = t.size
    f, c, p = sizes.flange(t.dn) / 2 * 0.8, t.ln / 2, t.dn / 2000 + 0.004
    rb = max(d * 0.36, 0.05)
    low, top = -axis, max(mot, axis * 1.4) - axis
    for x0, x1 in ((0.0, 0.016), (t.ln - 0.016, t.ln)):
        m.rod((x0, 0, 0), (x1, 0, 0), f, None, IRON, 14, STEEL)
    bolts(m, f, (0.0, t.ln), 0.016)
    m.rod((0.016, 0, 0), (t.ln - 0.016, 0, 0), min(p * 1.35, f * 0.9), None, IRON)
    m.rod((c, 0, low), (c, 0, low + 0.02), rb * 0.99, None, DARK, 16)
    m.rod((c, rb * 0.9, low + 0.045), (c, rb * 1.0, low + 0.045), 0.009, None, BRASS, 6)          # сливная пробка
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
    for y in (-1, 1):                                         # щитки муфты
        m.box((c - rb * 0.4, y * rb * 0.62, neck + 0.004), (c + rb * 0.4, y * rb * 0.7, top - 0.014), "#a9b0b6")
    m.rod((c, 0, top - 0.012), (c, 0, top), rb * 0.98, None, IRON)
    head(m, c, mot - axis, h - axis, d / 2, terminal(d, w))


def inline(m: Mesh, t: Thing) -> None:
    axis, mot, h, d, w = t.size
    f, c, p = sizes.flange(t.dn) / 2 * 0.8, t.ln / 2, t.dn / 2000 + 0.004
    rb = max(d * 0.36, 0.05)
    for x0, x1 in ((0.0, 0.018), (t.ln - 0.018, t.ln)):
        m.rod((x0, 0, 0), (x1, 0, 0), f, None, BLUE, 14, STEEL)
    bolts(m, f, (0.0, t.ln), 0.018)
    m.rod((0.018, 0, 0), (t.ln - 0.018, 0, 0), min(p * 1.35, f * 0.92), None, BLUE)
    top = max(mot, axis * 1.4) - axis
    m.rod((c, 0, -axis), (c, 0, -axis * 0.55), rb * 0.55, rb * 0.6, BLUE)
    m.rod((c, 0, -axis * 0.55), (c, 0, min(axis * 0.7, top * 0.6)), rb * 0.99, None, BLUE, 18)          # улитка
    z = min(axis * 0.7, top * 0.6)
    m.rod((c, 0, z), (c, 0, z + 0.012), rb * 0.95, None, IRON, 16)
    for i in range(6):
        a = 2 * pi * (i + 0.5) / 6
        m.rod((c + rb * 0.84 * cos(a), rb * 0.84 * sin(a), z + 0.01), (c + rb * 0.84 * cos(a), rb * 0.84 * sin(a), z + 0.02), 0.007, None, DARK, 6)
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
    m.box((0.02, b * 0.93, 0.02), (ln - 0.02, b * 0.965, h - 0.02), "#dde0e2")          # дверца
    y0, y1 = b * 0.965, b * 0.985
    m.box((ln * 0.14, y0, h * 0.72), (ln * 0.62, y1, h * 0.88), BLACK)                  # экран контроллера
    m.box((ln * 0.17, y1, h * 0.76), (ln * 0.59, b * 0.99, h * 0.865), "#5fb6c9")
    for i in range(3):                                                                  # строки на экране
        m.box((ln * 0.2, b * 0.99, h * (0.78 + 0.026 * i)), (ln * (0.5 - 0.06 * i), b * 0.992, h * (0.788 + 0.026 * i)), WHITE)
    for i in range(4):
        m.box((ln * (0.19 + 0.1 * i), y1, h * 0.73), (ln * (0.25 + 0.1 * i), b * 0.992, h * 0.748), STEEL)
    for i, col in enumerate((GREEN, YELLOW, RED)):
        x = ln * (0.2 + 0.16 * i)
        m.rod((x, y0, h * 0.64), (x, y1, h * 0.64), min(0.018, ln * 0.036), None, STEEL, 12)
        m.rod((x, y1, h * 0.64), (x, b * 0.995, h * 0.64), min(0.013, ln * 0.028), None, col, 10)
        m.box((x - ln * 0.05, y0, h * 0.585), (x + ln * 0.05, b * 0.97, h * 0.605), WHITE)          # подписи
        m.rod((x, y0, h * 0.53), (x, b * 0.99, h * 0.53), min(0.012, ln * 0.026), None, DARK, 10)          # переключатели «руч. — 0 — авт.»
        m.box((x - 0.002, b * 0.99, h * 0.518), (x + 0.002, b * 0.996, h * 0.542), WHITE)
    m.box((ln * 0.72, y0, h * 0.68), (ln * 0.86, y1, h * 0.86), YELLOW)                 # вводной рубильник
    m.rod((ln * 0.79, y1, h * 0.77), (ln * 0.79, b * 0.99, h * 0.77), ln * 0.045, None, BLACK, 12)
    m.box((ln * 0.775, b * 0.99, h * 0.72), (ln * 0.805, b * 0.998, h * 0.82), RED)
    for z in (0.3, 0.62):                                                               # замки
        m.rod((ln * 0.92, y0, h * z), (ln * 0.92, b * 0.99, h * z), 0.010, None, DARK, 8)
    for z in (0.14, 0.86):                                                              # петли
        m.rod((0.012, b * 0.95, h * z - 0.03), (0.012, b * 0.95, h * z + 0.03), 0.007, None, STEEL, 6)
    for i in range(6):                                                                  # решётка вентиляции
        m.box((ln * 0.28, y0, h * (0.1 + 0.026 * i)), (ln * 0.72, y1, h * (0.111 + 0.026 * i)), DARK)
    m.box((ln * 0.3, y0, h * 0.36), (ln * 0.7, b * 0.97, h * 0.42), WHITE)              # табличка щита


def tank(m: Mesh, t: Thing) -> None:
    d, _, h = t.size
    r, z0 = d / 2 * 0.985, tank_base(h)
    cap = min(r * 0.45, (h - z0) * 0.25)
    m.rod((0, 0, z0 + cap), (0, 0, h - cap), r, None, RED, 24)
    m.dome((0, 0, h - cap), 1, r, cap * 0.96, RED)
    m.dome((0, 0, z0 + cap), -1, r, cap, RED)
    m.rod((0, 0, h - cap * 0.1), (0, 0, h), min(0.022, r * 0.2), None, BLACK, 8)          # колпачок ниппеля
    for z in (z0 + cap, h - cap):
        m.rod((0, 0, z - 0.004), (0, 0, z + 0.004), d / 2 * 0.998, None, "#a03326", 24)          # сварные швы
    for a in LEGS:
        x, y = d * LEG * cos(a), d * LEG * sin(a)
        m.box((x - 0.016, y - 0.016, 0.008), (x + 0.016, y + 0.016, z0 + cap * 0.7), "#a03326")
        m.box((x - 0.035, y - 0.035, 0.0), (x + 0.035, y + 0.035, 0.008), DARK)
        m.rod((x, y + 0.026, 0.008), (x, y + 0.026, 0.02), 0.006, None, STEEL, 6)
    m.rod((0, 0, z0 - 0.08), (0, 0, z0 + cap * 0.2), 0.02, None, STEEL)
    if d >= 0.4:                                              # фланец мембраны
        m.rod((0, 0, z0 - 0.012), (0, 0, z0 + 0.004), min(0.09, r * 0.4), None, STEEL, 16)
        for i in range(6):
            a = 2 * pi * i / 6
            q = min(0.09, r * 0.4) * 0.8
            m.rod((q * cos(a), q * sin(a), z0 - 0.02), (q * cos(a), q * sin(a), z0 + 0.006), 0.006, None, DARK, 6)
    m.box((-r * 0.3, r * 0.955, h * 0.5), (r * 0.3, d / 2, h * 0.62), WHITE)              # табличка


def reservoir(m: Mesh, t: Thing) -> None:
    ln, b, h = t.size
    m.box((0.015, 0.015, 0), (ln - 0.015, b - 0.015, h - 0.03), "#5f93b8")
    n = max(2, int(ln / 0.5))
    for i in range(n + 1):
        x = 0.02 + (ln - 0.04) * i / n
        m.box((x - 0.02, 0, 0), (x + 0.02, b, h - 0.03), "#4d7c9d")
    for z in (h * 0.33, h * 0.66):                            # горизонтальные рёбра
        m.box((0.005, 0.005, z - 0.012), (ln - 0.005, b - 0.005, z + 0.012), "#4d7c9d")
    m.box((0, 0, h - 0.03), (ln, b, h - 0.012), "#6fa2c6")
    q = min(0.3, b * 0.3)
    m.rod((ln * 0.5, b * 0.5, h - 0.012), (ln * 0.5, b * 0.5, h - 0.003), q, None, DARK, 18)          # люк
    m.box((ln * 0.5 - 0.06, b * 0.5 - 0.008, h - 0.003), (ln * 0.5 + 0.06, b * 0.5 + 0.008, h), STEEL)
    m.box((ln * 0.2 - 0.01, b - 0.012, h * 0.15), (ln * 0.2 + 0.01, b, h * 0.85), WHITE)          # указатель уровня
    for i in range(8):
        z = h * (0.18 + 0.09 * i)
        m.box((ln * 0.2 - 0.02, b - 0.008, z - 0.002), (ln * 0.2 - 0.01, b, z + 0.002), BLACK)
    for x in (ln * 0.74, ln * 0.74 + 0.3) if ln > 1.4 else ():          # лестница
        m.rod((x, b - 0.012, 0), (x, b - 0.012, h - 0.03), 0.011, None, STEEL, 8)
    for i in range(int((h - 0.2) / 0.28)) if ln > 1.4 else ():
        m.rod((ln * 0.74, b - 0.012, 0.25 + i * 0.28), (ln * 0.74 + 0.3, b - 0.012, 0.25 + i * 0.28), 0.009, None, STEEL, 6)


def softener(m: Mesh, t: Thing) -> None:
    ln, b, h = t.size
    r = min(b * 0.45, ln * 0.16)
    for x in (ln * 0.2, ln * 0.52):
        m.rod((x, b / 2, 0), (x, b / 2, 0.06), r * 0.9, None, BLACK)
        m.rod((x, b / 2, 0.06), (x, b / 2, h * 0.8), r, None, "#3d6f9e", 18)
        m.dome((x, b / 2, h * 0.8), 1, r, h * 0.07, "#3d6f9e")
        m.rod((x, b / 2, h * 0.86), (x, b / 2, h * 0.89), r * 0.4, None, DARK, 12)
        m.box((x - r * 0.5, b / 2 - r * 0.45, h * 0.89), (x + r * 0.5, b / 2 + r * 0.45, h * 0.985), BLACK)          # управляющий клапан
        m.box((x - r * 0.35, b / 2 + r * 0.45, h * 0.905), (x + r * 0.35, b / 2 + r * 0.5, h * 0.965), "#5fb6c9")
    y = b / 2 - r * 0.7
    for z in (h * 0.91, h * 0.95):                            # вход и выход
        m.rod((ln * 0.1, y, z), (ln * 0.62, y, z), 0.02, None, STEEL)
        for x in (ln * 0.2, ln * 0.52):
            m.rod((x, y, z), (x, b / 2 - r * 0.45, z), 0.016, None, STEEL)
    x = ln * 0.84
    m.rod((x, b / 2, 0), (x, b / 2, h * 0.42), r * 0.95, None, "#d8d3c6", 18)          # бак соли
    m.rod((x, b / 2, h * 0.42), (x, b / 2, h * 0.45), r * 0.98, None, BLACK, 18)
    m.rod((x - r * 0.3, y + r * 0.3, h * 0.45), (x - r * 0.3, y + r * 0.3, h * 0.5), 0.008, None, BLACK, 6)


# ------------------------------------------------------------------------------ рама, переходы, опоры коллекторов
def skid(m: Mesh, t: Thing) -> None:
    """Рама из швеллера: стенка и полки, поперечины, виброопоры с анкерами. size — длина, глубина, высота."""
    ln, b, h = t.size
    w, s = 0.05, 0.007
    col, dark = "#5c666f", "#4a535b"

    def bar(a: P3, along: int, n: float, out: int) -> None:
        """Швеллер от точки a: along — вдоль x (0) или y (1), out — куда открыт."""
        x, y, z = a
        for lo, hi, zz0, zz1 in ((0.0, s, 0.0, h), (0.0, w, 0.0, s), (0.0, w, h - s, h)):
            p, q = (lo, hi) if out > 0 else (w - hi, w - lo)
            if along:
                m.box((x + p, y, z + zz0), (x + q, y + n, z + zz1), col if zz1 - zz0 > s else dark)
            else:
                m.box((x, y + p, z + zz0), (x + n, y + q, z + zz1), col if zz1 - zz0 > s else dark)
    bar((0, 0.02, 0), 0, ln, -1)
    bar((0, b - 0.02 - w, 0), 0, ln, 1)
    for x in (0.0, (ln - w) / 2, ln - w):
        bar((x, 0.02 + w, 0), 1, b - 0.04 - 2 * w, 1)
    k = max(2, int(ln / 0.8) + 1)
    for i in range(k):
        x = 0.05 + (ln - 0.1) * i / (k - 1)
        for y in (0.045, b - 0.045):
            m.rod((x, y, 0), (x, y, 0.014), 0.03, None, RUBBER, 12)          # виброопора
            m.rod((x, y, h), (x, y, h + 0.012), 0.009, None, STEEL, 6)


def cone(m: Mesh, t: Thing) -> None:
    """Переход: size — радиусы в начале и в конце."""
    a, b = t.size[:2]
    m.rod((0, 0, 0), (t.ln * 0.12, 0, 0), a, None, IRON, 14)
    m.rod((t.ln * 0.12, 0, 0), (t.ln * 0.88, 0, 0), a, b, IRON, 14)
    m.rod((t.ln * 0.88, 0, 0), (t.ln, 0, 0), b, None, IRON, 14)


def cap(m: Mesh, t: Thing) -> None:
    """Эллиптическая заглушка коллектора: size — радиус и куда выпукла (±1 по x)."""
    r, way = t.size[:2]
    prof = [(cos(k * pi / 8), sin(k * pi / 8)) for k in range(5)]
    for (p, q), (u, v) in zip(prof, prof[1:], strict=False):
        m.rod((way * q * t.ln, 0, 0), (way * v * t.ln, 0, 0), p * r, max(u * r, 0.0), IRON, 14)
    m.rod((-0.004, 0, 0), (0.004, 0, 0), r * 1.03, None, DARK, 14)


def saddle(m: Mesh, t: Thing) -> None:
    """Опора коллектора на раме: стойка, ложемент и хомут. ln — высота оси над рамой, size — радиус трубы."""
    r, z = t.size[0], t.ln
    m.box((-0.02, -0.03, 0), (0.02, 0.03, 0.006), DARK)
    m.box((-0.004, -0.025, 0.006), (0.004, 0.025, max(z - r, 0.007)), "#5c666f")
    n = 10
    pts = [(0.0, (r + 0.004) * cos(2 * pi * i / n), z + (r + 0.004) * sin(2 * pi * i / n)) for i in range(n)]
    for a, b in zip(pts, [*pts[1:], pts[0]], strict=True):
        m.rod(a, b, 0.004, None, STEEL, 6)


FORMS: dict[str, Callable[[Mesh, Thing], None]] = {"ball": ball, "disk": disk, "gate": gate, "check": check, "filter": strainer, "flex": flex, "meter": meter, "prv": regulator, "evalve": driven, "gauge": dial, "sensor": dial, "stage": stage, "inline": inline, "wet": wet,
                                                   "panel": panel, "tank": tank, "res": reservoir, "wt": softener, "disk_k": disk, "skid": skid, "cone": cone, "cap": cap, "saddle": saddle}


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
