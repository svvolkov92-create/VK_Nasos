"""Лист «План размещения оборудования»: помещение, агрегаты с позициями, вводы и выводы, трубы, привязки к стенам."""
from __future__ import annotations

from math import cos, pi, sin

from . import font
from .insert import chain
from .room import Plan, Solid, Unit
from .sheet import Page, table
from .units import fmt

SCALES = (25, 50, 75, 100, 200)
AREA = (28.0, 28.0, 222.0, 268.0)              # место плана на А3, мм
WALL = 0.25


def page(pl: Plan) -> Page:
    pg = Page("План размещения оборудования", "А3", 420, 297, tab="План")
    x0, y0, x1, y1 = AREA
    k = next((s for s in SCALES if (pl.l + 3.0) * 1000 / s <= x1 - x0 and (pl.w + 3.0) * 1000 / s <= y1 - y0 - 24), SCALES[-1])
    m = 1000 / k
    ox, oy = (x0 + x1) / 2 - pl.l * m / 2, (y0 + y1) / 2 - pl.w * m / 2
    pg.text("План размещения оборудования", 217, 283, 5, "MC")
    pg.text(f"М 1:{k}", 217, 276, 3.5, "MC")

    def at(x: float, y: float) -> tuple[float, float]:
        return ox + x * m, oy + y * m

    def ring(pts: list[tuple[float, float]], thin: bool = False) -> None:
        for a, b in zip(pts, [*pts[1:], pts[0]], strict=True):
            pg.line(at(*a), at(*b), thin)
    walls(pg, pl, at)
    num = {u.key: i for i, u in enumerate((u for u in pl.units if u.placed), 1)}
    if pl.pit and pl.pit.placed:
        a, b, c, d = pl.pit.rect
        ring([(a, b), (c, b), (c, d), (a, d)], True)
        pg.line(at(a, b), at(c, d), True)
        pg.line(at(a, d), at(c, b), True)
    for r in pl.routes:
        for p, q in zip(r.pts, r.pts[1:], strict=False):
            if abs(p[2] - q[2]) < 0.01 and (p[0], p[1]) != (q[0], q[1]):
                pg.pipes.append(([at(p[0], p[1]), at(q[0], q[1])], r.sysm))
    for u in pl.units:
        if not u.placed:
            continue
        a, b, c, d = u.rect
        ring([(a, b), (c, b), (c, d), (a, d)])
        for s in u.solids:
            if s.tone in ("motor", "tank", "meter") and s.r and abs(s.a[2] - s.b[2]) > 0.05:
                circle(pg, u, s, m, at)
        bubble(pg, u, num[u.key], at)
    for o in pl.openings:
        px, py, _ = pl.point(o)
        nx, ny = {"S": (0, -1), "N": (0, 1), "W": (-1, 0), "E": (1, 0)}[o.wall]
        a, b = at(px, py), at(px + nx * 0.55, py + ny * 0.55)
        pg.pipes.append(([a, b], o.sysm))
        s = f"{o.sysm} DN{fmt(o.dn, 0)}"
        t = (b[0] + nx * 2, b[1] + ny * 3)
        pg.text(s, t[0], t[1], 2.5, {"S": "TC", "N": "BC", "W": "MR", "E": "ML"}[o.wall])
    used = {o.wall for o in pl.openings}
    bottom, left = at(0, -0.55)[1] - (9 if "S" in used else 0), at(-0.55, 0)[0] - (21 if "W" in used else 0)      # за подписями вводов и выводов
    chain(pg, [(at(0, 0)[0], at(pl.l, 0)[0], pl.l * 1000)], bottom, at(0, -WALL)[1])
    upright(pg, left, at(0, 0)[1], at(0, pl.w)[1], pl.w * 1000, at(-WALL, 0)[0])
    rows = [[str(num[u.key]), u.name + (" *" if u.guess else ""), f"{fmt(u.l * 1000, 0)}×{fmt(u.b * 1000, 0)}×{fmt((u.h + (u.z if u.kind == 'node' else 0)) * 1000, 0)}", fmt(u.rect[0] * 1000, 0), fmt(u.rect[1] * 1000, 0), fmt(u.mass, 0) if u.mass else "—"] for u in pl.units if u.placed]
    y = table(pg, 230, 268, [("Поз.", 10.0), ("Наименование", 72.0), ("Длина × глубина × высота, мм", 38.0), ("От левой стены, мм", 20.0), ("От нижней стены, мм", 20.0), ("Масса насоса, бака, кг", 22.0)], rows, "Экспликация оборудования", head=14, rh=8, left=1)
    notes(pg, pl, y - 8)
    return pg


def walls(pg: Page, pl: Plan, at) -> None:                      # type: ignore[no-untyped-def]
    d, t = pl.door, WALL
    ends = {"S": ((0.0, 0.0), (1, 0), (0, -1), pl.l), "N": ((0.0, pl.w), (1, 0), (0, 1), pl.l), "W": ((0.0, 0.0), (0, 1), (-1, 0), pl.w), "E": ((pl.l, 0.0), (0, 1), (1, 0), pl.w)}
    for k, (a, ax, n, ln) in ends.items():
        def p(s: float, out: float, a: tuple[float, float] = a, ax: tuple[int, int] = ax, n: tuple[int, int] = n) -> tuple[float, float]:
            return at(a[0] + ax[0] * s + n[0] * out, a[1] + ax[1] * s + n[1] * out)
        spans = [(0.0, d.at), (d.at + d.w, ln)] if d.wall == k else [(0.0, ln)]
        for s0, s1 in spans:
            pg.line(p(s0, 0), p(s1, 0))
            pg.line(p(s0 - (t if s0 == 0 else 0), t), p(s1 + (t if s1 == ln else 0), t))
        if d.wall == k:
            for s in (d.at, d.at + d.w):
                pg.line(p(s, 0), p(s, t))
            pg.line(p(d.at + d.w, t), p(d.at + d.w, t + d.w))
            arc = [p(d.at + d.w * (1 - cos(i * pi / 20)), t + d.w * sin(i * pi / 20)) for i in range(11)]
            for g, h in zip(arc, arc[1:], strict=False):
                pg.line(g, h, True)


def circle(pg: Page, u: Unit, s: Solid, m: float, at) -> None:  # type: ignore[no-untyped-def]
    x, y, _ = u.world(s.b)
    ps = [at(x + s.r * cos(i * pi / 10), y + s.r * sin(i * pi / 10)) for i in range(21)]
    if s.r * m > 0.8:
        for a, b in zip(ps, ps[1:], strict=False):
            pg.line(a, b, True)


def bubble(pg: Page, u: Unit, n: int, at) -> None:              # type: ignore[no-untyped-def]
    """Номер — на полке у угла агрегата: внутри его закрыли бы насосы."""
    _, _, x1, y1 = u.rect
    a = at(x1, y1)
    b = (a[0] + 3, a[1] + 3)
    pg.line(a, b, True)
    pg.line(b, (b[0] + 5, b[1]), True)
    pg.text(str(n), b[0] + 2.5, b[1] + 2.4, 3.5, "MC")


def upright(pg: Page, x: float, y0: float, y1: float, v: float, part: float) -> None:
    """Вертикальный размер с засечками."""
    for y in (y0, y1):
        pg.line((part - 2, y), (x - 2, y), True)
        pg.line((x - 1.2, y - 1.2), (x + 1.2, y + 1.2))
    pg.line((x, y0 - 1.5), (x, y1 + 1.5), True)
    pg.text(fmt(v, 0), x - 2.6, (y0 + y1) / 2, 3.5, "MC", 90)


def notes(pg: Page, pl: Plan, y: float) -> None:
    ns = [f"Высота помещения {fmt(pl.h * 1000, 0)} мм, дверь {fmt(pl.door.w * 1000, 0)}×{fmt(pl.door.h * 1000, 0)} мм.", "Трубы показаны по осям, условно: рабочую трассу, опоры и отметки назначают при разработке чертежей."]
    if pl.auto_size:
        ns.append("Размеры помещения подобраны программой по габаритам оборудования.")
    if any(u.guess for u in pl.units if u.placed):
        ns.append("* Габариты условные: уточнить по паспортам.")
    ns += ["Проходы меньше нормы: " + a.text + (f" ({a.ref})" if a.ref else "") + "." for a in pl.problems if a.level == "norm"]
    pg.text("Примечания", 321, y, 3.5, "MC")
    y -= 2
    for i, s in enumerate(ns, 1):
        for ln in font.wrap(f"{i}. {s}", 2.5, 178):
            y -= 4.6
            if y < 64:
                return
            pg.text(ln, 232, y)


__all__ = ["page"]
