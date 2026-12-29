"""Компоновка в помещении: агрегаты в плане и в объёме, вводы, выводы, трубы между ними, проверка проходов.

Координаты — метры от внутреннего левого нижнего угла помещения, Z от пола. Что стоит на своём месте, а что программа расставила сама,
различает поле manual: положение, заданное мышью, хранится в Project.layout и при пересчёте не меняется.
"""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from math import ceil, cos, floor, hypot, pi, sin
from statistics import median
from typing import Any

from . import clash, piping, sizes
from . import hydraulics as HY
from .clash import Clash
from .piping import Item, Loss, Part, Tree, joints, names
from .project import Project
from .result import PumpGroup, Result
from .route import QUICK, TRIES, Router
from .ugo import SYMS
from .units import fmt

Rect = tuple[float, float, float, float]
P3 = tuple[float, float, float]
EPS = 1e-6
WALLS = ("S", "E", "N", "W")               # поворот агрегата спиной к стене: 0, 90, 180, 270°
BACK = 0.15                                # зазор до стены у того, что ставят вплотную
NEAR = 0.05                                # меньше к стене не подходит ничего, кроме щита
DOOR = (0.9, 2.1)
HEIGHT = 2.7
NODE_Z = 0.8                               # ось счётчика над полом
FRAME = 0.08                               # высота рамы под насосами
STEP = 0.1                                 # шаг, с которым программа ищет место
NODE = "Водомерный узел"


@dataclass
class Solid:
    """Тело: коробка между углами a и b или цилиндр по оси от a до b."""
    a: P3
    b: P3
    r: float = 0.0
    tone: str = "steel"
    rough: bool = False                    # вместо него в подробном виде рисуется деталь (Thing)


@dataclass
class Thing:
    """Деталь для подробного вида: вид, начало на оси, направление оси, длина. В проверке коллизий вместо неё — тела solids."""
    kind: str                              # ball | disk | gate | check | filter | flex | meter | prv | evalve | gauge | sensor | pump | inline | wet | tank | panel | res | wt
    a: P3
    way: str                               # x — вдоль агрегата, y — от стены, z — вверх
    ln: float
    dn: float = 50.0
    conn: str = "flange"
    title: str = ""
    size: tuple[float, ...] = ()           # для насоса — ось, низ двигателя, высота, диаметр двигателя, ширина; для остальных — габарит


@dataclass
class Stream:
    """Кусок пути воды внутри агрегата, по ходу воды. q и qf — расход в обычном режиме и при пожаре."""
    a: P3
    b: P3
    dn: float
    q: float
    qf: float
    out: bool = True                       # после насоса: труба напорной системы


@dataclass
class Unit:
    key: str
    name: str
    kind: str                              # node | pumps | tank | panel | res | wt | pit
    l: float                               # noqa: E741  вдоль стены
    b: float                               # от стены
    h: float
    src: str = ""                          # откуда размеры
    guess: bool = False                    # размеры — допущение
    x: float | None = None
    y: float | None = None
    z: float = 0.0
    rot: int = 0
    manual: bool = False
    flip: bool = False                     # вход с другого конца
    dn: float = 0.0                        # напорный патрубок насоса
    fire: bool = False
    pack: bool = False                     # комплектная установка на раме
    motor: float | None = None             # низ двигателя над полом
    carry: tuple[float, float] = (0.0, 0.0)      # самая крупная часть: ширина, высота
    mass: float | None = None              # самая тяжёлая часть, кг
    solids: list[Solid] = field(default_factory=list)
    ports: dict[str, P3] = field(default_factory=dict)
    keys: list[str] = field(default_factory=list)          # элементы схемы
    size: str = ""                         # для списка: из чего сложился размер
    things: list[Thing] = field(default_factory=list)      # то же подробно, для показа
    streams: list[Stream] = field(default_factory=list)    # куда внутри него идёт вода
    items: list[Item] = field(default_factory=list)        # фитинги, крепёж и рама самого агрегата
    tubes: dict[float, float] = field(default_factory=dict)      # трубы внутри него: DN → м
    drop: tuple[float, float] | None = None                # потери в обвязке насосов до и после насоса, м

    @property
    def placed(self) -> bool:
        return self.x is not None

    @property
    def dims(self) -> tuple[float, float]:
        return (self.b, self.l) if self.rot % 180 else (self.l, self.b)

    @property
    def rect(self) -> Rect:
        assert self.x is not None and self.y is not None
        w, h = self.dims
        return self.x, self.y, self.x + w, self.y + h

    def world(self, p: P3) -> P3:
        """Точка агрегата (вдоль, от стены, над полом) — в координатах помещения."""
        assert self.x is not None and self.y is not None
        u, v = (self.l - p[0] if self.flip else p[0]), p[1]
        x, y = {0: (u, v), 90: (self.b - v, u), 180: (self.l - u, self.b - v), 270: (v, self.l - u)}[self.rot]
        return self.x + x, self.y + y, p[2]

    def arm(self, port: str) -> tuple[int, int, int] | None:
        """Направление от патрубка внутрь агрегата; None — труба подходит с любой стороны."""
        if self.kind == "tank":
            p = self.ports[port]                             # патрубок снизу выведен вперёд: труба подходит спереди, сбоку или из-под потолка
            return piping.way(self.world(p), self.world((p[0], p[1] - 0.1, p[2])))
        if self.kind not in ("pumps", "node"):
            return None
        p = self.ports[port]
        a, b = self.world(p), self.world((p[0] + (0.1 if p[0] < self.l / 2 else -0.1), p[1], p[2]))
        return piping.way(a, b)

    def ahead(self, d: float) -> Rect:
        """Полоса шириной d перед лицевой стороной."""
        x0, y0, x1, y1 = self.rect
        return {0: (x0, y1, x1, y1 + d), 90: (x0 - d, y0, x0, y1), 180: (x0, y0 - d, x1, y0), 270: (x1, y0, x1 + d, y1)}[self.rot]


@dataclass
class Opening:
    """Ввод, вывод или дверь в стене."""
    key: str
    name: str
    wall: str
    at: float                              # от начала стены: для S и N — слева, для E и W — снизу
    z: float = 0.0
    dn: float = 0.0
    sysm: str = ""
    w: float = 0.0                         # ширина и высота проёма двери
    h: float = 0.0
    manual: bool = False
    out: bool = False


@dataclass
class Problem:
    level: str                             # clash — тела пересекаются, norm — нарушена норма, tip — неудобно или не проверено
    text: str
    keys: list[str]
    ref: str = ""
    line: tuple[tuple[float, float], tuple[float, float]] | None = None      # где не хватает расстояния
    p: P3 | None = None                    # где пересечение


@dataclass
class Route:
    sysm: str
    dn: float
    pts: list[P3]
    name: str

    @property
    def length(self) -> float:
        return sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) + abs(a[2] - b[2]) for a, b in zip(self.pts, self.pts[1:], strict=False))


@dataclass
class Link:
    a: str                                 # «агрегат.патрубок» или ключ проёма
    b: str
    sysm: str
    dn: float
    name: str
    q: float = 0.0                         # расход в обычном режиме и при пожаре
    qf: float = 0.0
    trunk: float = 0.0                     # диаметр куска, общего с другими линиями


@dataclass
class Plan:
    l: float                               # noqa: E741
    w: float
    h: float
    units: list[Unit]
    openings: list[Opening]
    door: Opening
    links: list[Link] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    problems: list[Problem] = field(default_factory=list)
    unplaced: list[str] = field(default_factory=list)
    off: list[tuple[str, str]] = field(default_factory=list)      # что стоит в другом помещении: ключ, название
    auto_size: bool = False                # размеры помещения подобраны программой
    deep: bool = False
    pit: Unit | None = None
    trees: list[Tree] = field(default_factory=list)
    parts: list[Part] = field(default_factory=list)        # фитинги и крепления на своих местах
    bom: list[Item] = field(default_factory=list)          # материалы: трубы, фитинги, крепления, рамы
    clash: list[Clash] = field(default_factory=list)       # пересечения тел
    loss: dict[str, Loss] = field(default_factory=dict)    # потери в обвязке по насосным группам и зонам
    fitter: Callable[[Plan], piping.Fitter] | None = None
    reach: dict[str, float] = field(default_factory=dict)  # патрубок → радиус трубы с фитингом: столько места ему нужно вокруг
    stubs: list[clash.Body] = field(default_factory=list)  # место под ввод и вывод у стены: туда ничего не ставят
    walk: Walk | None = None                               # куда можно пройти от двери

    def unit(self, key: str) -> Unit | None:
        return next((u for u in [*self.units, *([self.pit] if self.pit else [])] if u.key == key), None)

    def opening(self, key: str) -> Opening | None:
        return next((o for o in [*self.openings, self.door] if o.key == key), None)

    def point(self, o: Opening, depth: float = 0.0) -> P3:
        return {"S": (o.at, depth, o.z), "N": (o.at, self.w - depth, o.z), "W": (depth, o.at, o.z), "E": (self.l - depth, o.at, o.z)}[o.wall]

    def side(self, wall: str) -> float:
        return self.l if wall in "SN" else self.w

    def pipes(self) -> dict[tuple[str, float], float]:
        """Длина труб между агрегатами по системам и диаметрам, м."""
        out: dict[tuple[str, float], float] = {}
        for t in self.trees:
            for n in t.nodes:
                if n.up >= 0:
                    k = t.sysm, piping.dn_of(self, n)
                    out[k] = out.get(k, 0.0) + sum(abs(a - b) for a, b in zip(n.p, t.nodes[n.up].p, strict=True))
        return out


# ------------------------------------------------------------------------------ геометрия
def gap(a: Rect, b: Rect) -> float:
    """Просвет в плане; наложение — отрицательный."""
    dx, dy = max(b[0] - a[2], a[0] - b[2]), max(b[1] - a[3], a[1] - b[3])
    return max(dx, dy) if dx < 0 and dy < 0 else hypot(max(dx, 0.0), max(dy, 0.0))


def nearest(a: Rect, b: Rect) -> tuple[tuple[float, float], tuple[float, float]]:
    """Отрезок, по которому измерен просвет."""
    def axis(a0: float, a1: float, b0: float, b1: float) -> tuple[float, float]:
        if b0 > a1:
            return a1, b0
        if a0 > b1:
            return a0, b1
        m = (max(a0, b0) + min(a1, b1)) / 2
        return m, m
    (ax, bx), (ay, by) = axis(a[0], a[2], b[0], b[2]), axis(a[1], a[3], b[1], b[3])
    return (ax, ay), (bx, by)


def sides(pl: Plan, r: Rect) -> dict[str, float]:
    return {"W": r[0], "S": r[1], "E": pl.l - r[2], "N": pl.w - r[3]}


def door_zone(pl: Plan, d: float) -> Rect:
    o = pl.door
    a, b = o.at, o.at + o.w
    return {"S": (a, 0.0, b, d), "N": (a, pl.w - d, b, pl.w), "W": (0.0, a, d, b), "E": (pl.l - d, a, pl.l, b)}[o.wall]


# ------------------------------------------------------------------------------ проверка
class Rules:
    """Проходы из справочника норм."""

    def __init__(self, norms: Any, deep: bool):
        self.norms = norms
        self.n = {k: norms.data[k]["value"] for k in norms.data if k.startswith("room_")}
        self.refs = {k: norms.ref(k) for k in self.n}
        self.wall_key = "room_wall_deep" if deep else "room_wall"
        self.wall = self.n[self.wall_key]

    def wall_faults(self, pl: Plan, u: Unit) -> Iterator[tuple[str, str, float, float]]:
        """(что, пункт норм, нужно, есть) — всё, чем место у стен не годится."""
        g = sides(pl, u.rect)
        low = min(g.values())
        if low < -EPS:
            yield "out", "", 0.0, low
            return
        if u.kind == "pit":
            return
        long = ("W", "E") if u.rot % 180 else ("S", "N")
        face = {0: "N", 90: "W", 180: "S", 270: "E"}[u.rot]
        if u.kind == "panel":
            if g[face] < self.n["room_panel"] - EPS:
                yield "panel", "room_panel", self.n["room_panel"], g[face]
            return
        if low < NEAR - EPS:
            yield "touch", "", NEAR, low
        if u.kind == "pumps":
            strict = "room_fire" if u.fire and u.pack else self.wall_key if u.dn > self.n["room_dn"] else ""
            if strict:
                need = self.n[strict]
                if low < need - EPS:
                    yield "side", strict, need, low
            else:
                key = "room_unit" if u.pack and self.n["room_unit"] > self.wall else self.wall_key
                if max(g[k] for k in long) < self.n[key] - EPS:
                    yield "front", key, self.n[key], max(g[k] for k in long)
        else:
            have = g[face] if u.kind == "node" else max(g.values())
            if have < self.n["room_gap"] - EPS:
                yield "front", "room_gap", self.n["room_gap"], have

    def pair_fault(self, a: Unit, b: Unit) -> tuple[str, str, float, float] | None:
        g = gap(a.rect, b.rect)
        if g < -EPS:
            return "over", "", 0.0, g
        if "pit" in (a.kind, b.kind):
            return None
        for p, o in ((a, b), (b, a)):
            if p.kind == "panel":
                need = self.n["room_panel"]
                if o.kind != "panel" and gap(p.ahead(need), o.rect) < -EPS:
                    return "panel", "room_panel", need, g
        if "panel" in (a.kind, b.kind):
            return None
        key = "room_pumps" if a.kind == b.kind == "pumps" else "room_gap"
        return ("pass", key, self.n[key], g) if g < self.n[key] - EPS else None

    def fits(self, pl: Plan, u: Unit, done: list[Unit]) -> bool:
        if next(self.wall_faults(pl, u), None) or gap(u.rect, door_zone(pl, self.n["room_door"])) < -EPS:
            return False
        if pl.pit and pl.pit.placed and u is not pl.pit and gap(u.rect, pl.pit.rect) < -EPS:
            return False
        return all(self.pair_fault(u, o) is None for o in done) and room_for_pipes(pl, u, done)

    def check(self, pl: Plan) -> list[Problem]:
        out: list[Problem] = [Problem("clash", c.text, c.keys, "", None, c.p) for c in pl.clash]
        us = [u for u in [*pl.units, *([pl.pit] if pl.pit else [])] if u.placed]

        def m(v: float) -> str:
            return fmt(floor(max(v, 0.0) * 100 + 1e-4) / 100, 2, True) + " м"          # вниз: «1 м» вместо 0,997 спрятал бы нарушение

        def add(text: str, keys: list[str], ref: str = "", line: Any = None, level: str = "norm") -> None:
            out.append(Problem(level, text, keys, self.refs.get(ref, ""), line))
        for i, u in enumerate(us):
            r, g = u.rect, sides(pl, u.rect)
            for code, ref, need, have in self.wall_faults(pl, u):
                w = min(g, key=lambda k: g[k])
                cx, cy = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
                ln = {"W": ((0.0, cy), (r[0], cy)), "E": ((r[2], cy), (pl.l, cy)), "S": ((cx, 0.0), (cx, r[1])), "N": ((cx, r[3]), (cx, pl.w))}[w]
                if code == "out":                            # за стеной — это уже пересечение, оно в списке выше
                    if u.kind == "pit":
                        add(f"{u.name}: выходит за стену", [u.key])
                elif code == "touch":
                    add(f"{u.name}: вплотную к стене", [u.key], level="tip")
                elif code == "panel":
                    add(f"{u.name}: перед щитом {m(have)}, нужно {m(need)}", [u.key], ref)
                elif code == "side":
                    more = ". Меньше — только если это разрешает паспорт установки" if ref == "room_fire" else ""
                    add(f"{u.name}: до стены {m(have)}, нужно {m(need)}{more}", [u.key], ref, ln)
                else:
                    add(f"{u.name}: нет прохода для обслуживания — {m(have)}, нужно {m(need)}", [u.key], ref)
            if u.kind == "pit":
                continue
            if gap(r, door_zone(pl, 0.05)) < -EPS:
                add(f"{u.name}: загораживает дверь", [u.key, "door"], level="tip")
            elif gap(r, door_zone(pl, self.n["room_door"])) < -EPS:
                add(f"{u.name}: перед дверью меньше {m(self.n['room_door'])}", [u.key, "door"], "room_door", level="tip")
            if u.kind == "node" and not self.n["room_meter_lo"] - EPS <= u.z <= self.n["room_meter_hi"] + EPS:
                add(f"{u.name}: счётчик на высоте {m(u.z)}, нужно {fmt(self.n['room_meter_lo'], 1)}–{fmt(self.n['room_meter_hi'], 1)} м", [u.key], "room_meter_lo")
            if u.fire and pl.deep and u.motor is not None and u.motor < self.n["room_motor"] - EPS:
                add(f"{u.name}: низ двигателя {m(u.motor)} над полом, нужно {m(self.n['room_motor'])}", [u.key], "room_motor")
            if u.carry[0] and (u.carry[0] > pl.door.w - 0.05 or u.carry[1] > pl.door.h and u.carry[0] > pl.door.h):
                add(f"{u.name}: через дверь {fmt(pl.door.w, 2)} × {fmt(pl.door.h, 2)} м не занести, самая крупная часть — {fmt(u.carry[0], 2)} × {fmt(u.carry[1], 2)} м", [u.key, "door"], level="tip")
            self.service(pl, u, lambda t, ref, keys=[u.key]: add(t, keys, ref, level="tip"))
            for v in us[i + 1:]:
                f = self.pair_fault(u, v)
                if not f:
                    continue
                code, ref, need, have = f
                if code == "over":
                    if v.kind == "pit":
                        add(f"{u.name}: стоит над приямком", [u.key, v.key], level="tip")
                elif code == "panel":
                    p, o = (u, v) if u.kind == "panel" else (v, u)
                    add(f"{p.name}: перед ним ближе {m(need)} стоит {o.name[0].lower() + o.name[1:]}", [p.key, o.key], ref, nearest(p.rect, o.rect))
                else:
                    add(f"{u.name} — {v.name}: проход {m(have)}, нужно {m(need)}", [u.key, v.key], ref, nearest(u.rect, v.rect))
        if pl.walk and pl.walk.step:
            add("Труба лежит на полу поперёк прохода: сделайте переходный мостик или прижмите её к стене", [next((u.key for u in us if u.kind == "tank"), us[0].key)], "room_under", level="tip")
        for z in pl.walk.zones if pl.walk else []:
            if not z.ok:
                u = pl.unit(z.key)
                assert u is not None
                add(f"{u.name}: от двери не пройти — {z.why}", [z.key], z.ref)
        for key in pl.unplaced:
            u = pl.unit(key)
            assert u is not None
            add(f"{u.name}: не помещается с нужными проходами", [key])
        return out


    def service(self, pl: Plan, u: Unit, tip: Callable[[str, str], None]) -> None:
        """Обслуживание: место с боков по паспорту, высота арматуры, снятие двигателя, подъёмник."""
        g = sides(pl, u.rect)
        if u.kind == "pumps" and u.pack:
            need = self.n["room_unit"]
            ends = [g[k] for k in (("S", "N") if u.rot % 180 else ("W", "E"))]
            if min(ends) < need - EPS:
                tip(f"{u.name}: сбоку до стены {fmt(max(min(ends), 0.0), 2, True)} м, паспорта установок просят {fmt(need, 1)} м", "room_unit")
        high = [t for t in u.things if t.kind in ("ball", "disk", "disk_k", "gate", "evalve", "check", "filter") and t.dn >= 50 and t.a[2] > self.n["room_reach"] + EPS]
        if high:
            tip(f"{u.name}: арматура DN {fmt(high[0].dn, 0)} на высоте {fmt(max(t.a[2] for t in high), 2)} м — выше {fmt(self.n['room_reach'], 1)} м нужна площадка", "room_reach")
        if u.kind == "pumps" and u.motor and pl.h - u.h < self.n["room_lift"] - EPS:
            tip(f"{u.name}: над двигателем до потолка {fmt(max(pl.h - u.h, 0.0), 2)} м, чтобы снять его, нужно {fmt(self.n['room_lift'], 1)} м", "room_lift")
        if u.kind == "node" and (u.mass or 0) > self.n["room_hoist"]:
            tip(f"{u.name}: счётчик {fmt(u.mass or 0, 0)} кг — оставьте над ним место для подъёмника", "room_hoist")


# ------------------------------------------------------------------------------ подходы
@dataclass
class Zone:
    """Место обслуживания перед агрегатом: можно ли до него дойти от двери."""
    key: str
    rect: Rect
    ok: bool = True
    why: str = ""
    ref: str = ""


@dataclass
class Walk:
    """Куда можно пройти от двери: полосы сетки (x0, y0, x1, y1), расширенные на полширины прохода."""
    rows: list[Rect]
    zones: list[Zone]
    step: list[Rect] = field(default_factory=list)         # трубы на полу поперёк прохода: их перешагивают


CELL = 0.1
OVER = 0.2                                 # трубу, верх которой ниже, перешагивают — по мостику


def flood(pl: Plan, half: float, blocks: list[Rect]) -> tuple[set[tuple[int, int]], int, int]:
    """Клетки, куда от двери дойдёт человек: до преграды и стены не меньше half."""
    nx, ny = max(int(pl.l / CELL + 0.5), 1), max(int(pl.w / CELL + 0.5), 1)
    free = [bytearray(b"\x01") * nx for _ in range(ny)]
    edge = half - CELL / 2 - EPS                             # середина клетки: допуск — полклетки
    for j in range(ny):
        for i in range(nx):
            x, y = (i + 0.5) * CELL, (j + 0.5) * CELL
            if min(x, pl.l - x, y, pl.w - y) < edge:
                free[j][i] = 0
    for x0, y0, x1, y1 in blocks:
        for j in range(max(ceil((y0 - edge) / CELL - 0.5), 0), min(floor((y1 + edge) / CELL - 0.5), ny - 1) + 1):
            for i in range(max(ceil((x0 - edge) / CELL - 0.5), 0), min(floor((x1 + edge) / CELL - 0.5), nx - 1) + 1):
                free[j][i] = 0
    z = door_zone(pl, 2 * half + CELL)
    todo = [(i, j) for j in range(ny) for i in range(nx) if free[j][i] and z[0] <= (i + 0.5) * CELL <= z[2] and z[1] <= (j + 0.5) * CELL <= z[3]]
    seen = set(todo)
    while todo:
        i, j = todo.pop()
        for a, b in ((i + 1, j), (i - 1, j), (i, j + 1), (i, j - 1)):
            if 0 <= a < nx and 0 <= b < ny and free[b][a] and (a, b) not in seen:
                seen.add((a, b))
                todo.append((a, b))
    return seen, nx, ny


def fronts(u: Unit, d: float) -> list[Rect]:
    """Откуда обслуживают: у щита и узла учёта — лицо, у насосов — любая длинная сторона, у остального — любая."""
    x0, y0, x1, y1 = u.rect
    s = {0: (x0, y1, x1, y1 + d), 90: (x0 - d, y0, x0, y1), 180: (x0, y0 - d, x1, y0), 270: (x1, y0, x1 + d, y1)}
    first = [s[u.rot]] if u.kind in ("panel", "node") else [s[u.rot], s[(u.rot + 180) % 360]]
    return first if u.kind in ("panel", "node", "pumps") else [*first, s[(u.rot + 90) % 360], s[(u.rot + 270) % 360]]


def walk(pl: Plan, r: Rules) -> Walk:
    """Проход шириной room_gap от двери к каждому агрегату: мимо агрегатов и труб, под которыми не пройти."""
    d, low = r.n["room_gap"], r.n["room_under"]
    us = [u for u in pl.units if u.placed]
    solid = [u.rect for u in us]
    tubes: list[tuple[Rect, float]] = []
    flat: list[Rect] = []
    for t in pl.trees:
        for n in t.nodes:
            if n.up < 0:
                continue
            a, b, rr = t.nodes[n.up].p, n.p, piping.dn_of(pl, n) / 2000
            z = min(a[2], b[2]) - rr
            if z < low - EPS and z > -EPS:
                box = min(a[0], b[0]) - rr, min(a[1], b[1]) - rr, max(a[0], b[0]) + rr, max(a[1], b[1]) + rr
                if not any(gap(box, s) < -EPS and box[0] >= s[0] - 0.2 and box[1] >= s[1] - 0.2 and box[2] <= s[2] + 0.2 and box[3] <= s[3] + 0.2 for s in solid):          # над самим агрегатом труба никому не мешает
                    if max(a[2], b[2]) + rr <= OVER:
                        flat.append(box)
                    else:
                        tubes.append((box, z))
    got, _, _ = flood(pl, d / 2, solid + [b for b, _ in tubes])
    bare: set[tuple[int, int]] | None = None

    def reach(cells: set[tuple[int, int]], z: Rect) -> bool:
        """До середины полосы доходят хотя бы на половине её длины."""
        wide = z[2] - z[0] > z[3] - z[1]
        n = max(int((z[2] - z[0] if wide else z[3] - z[1]) / CELL), 1)
        hit = 0
        for k in range(n):
            s = (k + 0.5) / n
            x, y = (z[0] + (z[2] - z[0]) * s, (z[1] + z[3]) / 2) if wide else ((z[0] + z[2]) / 2, z[1] + (z[3] - z[1]) * s)
            c = int(x / CELL), int(y / CELL)
            hit += any((c[0] + i, c[1] + j) in cells for i in (-1, 0, 1) for j in (-1, 0, 1))
        return hit >= n / 2
    zones = []
    for u in us:
        opts = [z for z in fronts(u, d) if z[0] > -0.05 and z[1] > -0.05 and z[2] < pl.l + 0.05 and z[3] < pl.w + 0.05] or fronts(u, d)[:1]
        z = Zone(u.key, next((o for o in opts if reach(got, o)), opts[0]))
        z.ok = reach(got, z.rect)
        if not z.ok:
            if bare is None:
                bare = flood(pl, d / 2, solid)[0]
            pipe = any(reach(bare, o) for o in opts)
            hs = sorted(h for b, h in tubes)
            z.why = f"мешают трубы ниже {fmt(low, 1)} м" + (f" (низ на {fmt(hs[0], 2)} м)" if hs else "") + ": поднимите их или сделайте переходный мостик" if pipe else f"нет прохода шириной {fmt(d, 1)} м"
            z.ref = "room_under" if pipe else "room_gap"
        zones.append(z)
    rows: list[Rect] = []
    by: dict[int, list[int]] = {}
    for i, j in got:
        by.setdefault(j, []).append(i)
    e = d / 2 - CELL / 2
    for j, xs in sorted(by.items()):
        xs.sort()
        a = b = xs[0]
        for i in [*xs[1:], -9]:
            if i == b + 1:
                b = i
                continue
            rows.append((max(a * CELL - e, 0.0), max(j * CELL - e, 0.0), min((b + 1) * CELL + e, pl.l), min((j + 1) * CELL + e, pl.w)))
            a = b = i
    mid = [(i, j) for i, j in got]
    step = [b for b in flat if any(b[0] - CELL < (i + 0.5) * CELL < b[2] + CELL and b[1] - CELL < (j + 0.5) * CELL < b[3] + CELL for i, j in mid)]
    return Walk(rows, zones, step)


# ------------------------------------------------------------------------------ агрегаты из схемы
def pitch(dn: float, w: float, pack: bool, n: int, r: Rules) -> list[float]:
    """Середины насосов вдоль коллектора. На раме — шаг, который берут изготовители установок (Antarus: 0,3–0,6 м), россыпью — парами с проходами по норме."""
    out = [w / 2]
    for i in range(1, n):
        if pack:
            step = max(0.3 if dn <= 40 else 0.5 if dn <= 65 else 0.6, w + 0.06)
        elif dn <= r.n["room_dn"]:
            step = w + (r.n["room_pair"] if i % 2 else max(r.n["room_gap"], r.n["room_pair"]))
        else:
            step = w + r.n["room_pumps"]
        out.append(out[-1] + step)
    return out


def fitting(e: Any, a: float, ln: float, x: float, z: float) -> list[Solid]:
    """Арматура на трубе вдоль оси v (от стены): начало a, длина ln."""
    return [Solid((x + dx, a + dy, z + dz), (x + dx2, a + dy2, z + dz2), rr, tone, True) for (dx, dy, dz), (dx2, dy2, dz2), rr, tone in shape(e, ln)]


def shape(e: Any, ln: float) -> Iterator[tuple[P3, P3, float, str]]:
    f = sizes.flange(e.dn) / 2
    if e.kind == "meter":
        yield (0, 0, 0), (0, ln, 0), f * 0.8, "meter"
        yield (0, ln / 2, 0), (0, ln / 2, f + 0.09), f * 0.7, "meter"
    elif e.kind == "filter":
        yield (0, 0, 0), (0, ln, 0), f * 0.75, "steel"
        yield (0, ln / 2, -f - 0.05), (0, ln / 2, 0), f * 0.55, "steel"
    elif e.kind == "flex":
        yield (0, 0, 0), (0, ln, 0), f * 0.85, "rubber"
    elif e.kind == "check":
        yield (0, 0, 0), (0, ln, 0), f * 0.9, "steel"
    elif e.kind in ("prv", "evalve", "kip"):
        yield (0, 0, 0), (0, ln, 0), f * 0.85, "steel"
        yield (0, ln / 2, 0), (0, ln / 2, f + 0.12), f * 0.6, "steel"
    else:
        yield (0, 0, 0), (0, ln, 0), f, "valve"
        yield (0, ln / 2, 0), (0, ln / 2, f + 0.08), 0.012, "valve"
        if e.block.startswith("ZADV"):                       # маховик
            yield (0, ln / 2, f + 0.07), (0, ln / 2, f + 0.088), min(f * 0.8, 0.13), "handle"
        else:
            yield (0, ln / 2 - 0.02, f + 0.08), (0, ln / 2 + min(0.16, f + 0.05), f + 0.08), 0.014, "handle"
        if e.block == "ZATVOR_K":                            # блок концевых выключателей
            yield (0, ln / 2, f + 0.06), (0, ln / 2, f + 0.13), 0.045, "valve"


def frame(x0: float, x1: float, b: float) -> list[Solid]:
    """Рама из швеллера: две продольные балки и три поперечины."""
    t = 0.05
    out = [Solid((x0, y, 0.0), (x1, y + t, FRAME), 0.0, "frame", True) for y in (0.02, b - 0.02 - t)]
    return out + [Solid((x, 0.02 + t, 0.0), (x + t, b - 0.02 - t, FRAME), 0.0, "frame", True) for x in (x0, (x0 + x1 - t) / 2, x1 - t)]


STUB = 0.09                                # вылет патрубка бака перед корпусом: труба с фитингом проходит мимо стенки
LEG = 0.36                                 # ножки бака: доля диаметра от оси
LEGS = (pi / 6, 5 * pi / 6, 3 * pi / 2)


def tank_base(h: float) -> float:
    """Низ корпуса бака над полом: под ним патрубок и труба."""
    return min(0.2, h * 0.4)


class Maker:
    def __init__(self, p: Project, r: Result, rules: Rules, items: Callable[[str], list[dict[str, Any]]]):
        self.p, self.r, self.d, self.s, self.rules, self.items = p, r, r.data, r.scheme, rules, items
        self.len = sizes.lengths(items)
        self.z_axis = self.d["ps"]["axis"] or 0.3
        self.by_key = {e.key: e for e in self.s.els}
        self.mat = self.d["pref"]["mat"]
        self.z = {k: a["value"] for k, a in rules.norms.data.items() if k.startswith("zeta_")}

    def rec(self, kind: str, model: str) -> dict[str, Any]:
        return next((a for a in self.items(kind) if a["model"] == model), {}) if model else {}

    def conn(self, e: Any) -> str:
        """Как арматура присоединяется: по марке из базы, без марки — по диаметру."""
        t = str(self.rec(e.kind, e.model).get("conn") or "") if e.kind else ""
        if t:
            return "wafer" if "межфлан" in t else "flange" if "флан" in t else "thread"
        big = (e.dn or 0) >= piping.FLANGED
        return "flange" if e.kind in ("flex", "pump") else "wafer" if big and e.block.startswith("ZATVOR") else "flange" if big else "thread"

    def fit(self, kind: str, dn: float, d2: float = 0.0, n: int = 1) -> list[Item]:
        return [Item(kind, *names(self.mat, kind, dn, d2), n)] if n > 0 else []

    def lost(self, els: list[Any], q: float, d: float) -> float:
        return sum(piping.device(e, q, d, self.rec(e.kind, e.model) or self.typical(e), self.z) for e in els)

    def typical(self, e: Any) -> dict[str, Any]:
        """Марки нет: обратный клапан и фильтр — со средним Kv базы для этого DN."""
        kv = [a["kv"] for a in self.items(e.kind) if a.get("kv") and a.get("dn") == e.dn] if e.kind in ("check", "filter") else []
        return {"kv": median(kv)} if kv else {}

    def pumps(self, g: PumpGroup) -> Unit | None:
        n = g.n_work + g.n_res
        rows = [(f"{g.key}.{i + 1}", g) for i in range(n)]
        f = next((f for f in self.r.x.get("fire_zones", []) if f.group is g), None)
        if f and f.jockey:
            rows.append((f"{g.key}.j", f.jockey))
        z = next((z for z in self.r.zones if z.group is g), None)
        if z and z.small:
            rows.append((f"{g.key}.j", z.small))
        rows = [a for a in rows if a[0] + ".p" in self.by_key]
        if not rows or not (g.suction and g.pressure and g.branch):
            return None
        gabs = []
        for k, gg in rows:
            e = self.by_key[k + ".p"]
            rec = self.rec("pump", e.model)
            gabs.append((sizes.pump(rec, gg.branch.dn if gg.branch else 32, gg.p_motor), rec))
        main, rec = gabs[0]
        pack = bool(self.d["ps"]["unit"])
        cs, cp = sizes.flange(g.suction.dn) / 2, sizes.flange(g.pressure.dn) / 2
        base = max(self.z_axis - main.axis, 0.1 if pack else 0.05)
        z = base + main.axis
        chain: list[list[tuple[Any, float]]] = []
        for (k, _), (gb, _) in zip(rows, gabs, strict=True):
            els = [e for e in self.s.els if e.line == k and SYMS[e.block].length]
            chain.append([(e, gb.l if e.kind == "pump" else self.len(e)) for e in els])
        joint = 0.03
        past = [(e, self.len(e)) for e in self.s.els if e.line == g.key + ".by" and SYMS[e.block].length]          # обводная линия — ещё одна ветвь, без насоса
        depth = max(sum(v + joint for _, v in c) for c in [*chain, past]) + 2 * joint
        dn = max(rec.get("dn") or g.branch.dn, g.branch.dn)
        w = max(a.w for a, _ in gabs)
        xs = pitch(dn, w, pack, len(rows), self.rules)
        # арматура на концах коллекторов, слева направо: всасывающий слева и справа, напорный справа и слева
        sl, sr, pr, pl_ = ([e for t in ts if (e := self.by_key.get(g.key + t))] for ts in ((".sc", ".sv", ".vb1"), (".vb3", ".sv2", ".sc2"), (".vb2", ".ov"), (".ov2", ".vb4")))

        def span(els: list[Any], end: float) -> float:
            return sum(self.len(e) + joint for e in els) + (0.1 if els else 0.0) + end
        es, ep = (0.02 + 2 * clash.FIT * col.d_out / 2 for col in (g.suction, g.pressure))      # место под отвод у патрубка: стояк не задевает арматуру
        tail = sizes.flange(g.branch.dn) / 2 + max(es, ep)
        left = max(span(sl, es), span(pl_, ep), tail - w / 2)
        right = max(span(pr, ep), span(sr, es))
        xs = [x + left for x in xs]
        xb = xs[-1] + w / 2 + 0.05 + sizes.flange(g.pressure.dn) / 2 if past else 0.0          # ось обводной линии
        xe = max(xb, xs[-1])
        ln = xe + (sizes.flange(g.pressure.dn) / 2 if past else w / 2) + right
        x_in2, x_out2 = ln if sr else xe + tail, 0.0 if pl_ else xs[0] - tail
        v0, v1 = cs + 0.02, cs + 0.02 + depth               # оси коллекторов
        b = v1 + cp + 0.02
        u = Unit(g.key, f"{'Пожарные насосы' if g.fire else 'Насосы циркуляции' if g.key == 'circ' else 'Насосы'} {g.sysm}", "pumps", ln, b, 0.0, main.source, not main.exact, dn=dn, fire=g.fire, pack=pack, mass=rec.get("mass"))
        fx0, fx1 = max(left - 0.1, left * 0.5), min(xs[-1] + w / 2 + 0.1, ln - right * 0.5)
        u.solids += frame(fx0, fx1, b)
        u.things.append(Thing("skid", (fx0, 0.0, 0.0), "x", fx1 - fx0, 0.0, "", u.name + ": рама", (fx1 - fx0, b, FRAME)))
        rs, rp = g.suction.dn / 1000 / 2 + 0.004, g.pressure.dn / 1000 / 2 + 0.004
        ds, dp = 0.0 if sr else rs * 0.5, 0.0 if pl_ else rp * 0.5          # глухой конец коллектора — заглушка
        u.solids += [Solid((0.0, v0, z), (x_in2 - ds, v0, z), rs, "in"), Solid((x_out2 + dp, v1, z), (ln, v1, z), rp, "out")]
        for x, v, r_, way, dd in ((x_in2, v0, rs, 1.0, ds), (x_out2, v1, rp, -1.0, dp)):
            if dd:
                u.solids.append(Solid((x - way * dd, v, z), (x, v, z), r_, "steel", True))
                u.things.append(Thing("cap", (x - way * dd, v, z), "x", dd, 0.0, "", "Заглушка коллектора", (r_, way)))
        for x in {round((a + c) / 2, 4) for a, c in (*zip(xs[:1], xs[1:2], strict=False), *zip(xs[-2:-1], xs[-1:], strict=False))}:          # опоры коллекторов — между крайними насосами
            for v, r_ in ((v0, rs), (v1, rp)):
                if z - r_ > FRAME + 0.02:
                    u.solids.append(Solid((x - 0.02, v - 0.03, FRAME), (x + 0.02, v + 0.03, z - r_), 0.0, "frame", True))
                    u.things.append(Thing("saddle", (x, v, FRAME), "x", z - FRAME, 0.0, "", "Опора коллектора", (r_,)))
        for els_, x0, v_ in ((sl, es, v0), (sr, ln - span(sr, es) + 0.1, v0), (pr, ln - span(pr, ep) + 0.1, v1), (pl_, ep, v1)):
            for e in els_:
                u.keys.append(e.key)
                u.solids += [Solid((a[1] + x0, v_, a[2] + z), (c[1] + x0, v_, c[2] + z), rr, t, True) for a, c, rr, t in shape(e, self.len(e))]
                u.things.append(self.thing(e, (x0, v_, z), "x", self.len(e)))
                x0 += self.len(e) + joint
        if past:
            y = v0 + joint + (depth - 2 * joint - sum(v + joint for _, v in past)) / 2
            u.solids += [Solid((xb, a, z), (xb, b_, z), g.pressure.dn / 1000 / 2 + 0.003, t) for a, b_, t in ((v0, y, "in"), (y, v1, "out"))]
            for e, v in past:
                u.keys.append(e.key)
                u.solids += fitting(e, y, v, xb, z)
                u.things.append(self.thing(e, (xb, y, z), "y", v))
                y += v + joint
        top = 0.0
        for x, c, (gb, _), (k, _) in zip(xs, chain, gabs, rows, strict=True):
            zz = base + gb.axis
            slack = depth - 2 * joint - sum(v + joint for _, v in c)
            y = v0 + joint
            mid = v0 + joint + slack + sum(v + joint for e, v in c[:next((i for i, (e, _) in enumerate(c) if e.kind == "pump"), 0)])
            u.solids += [Solid((x, a, zz), (x, b_, zz), g.branch.dn / 1000 / 2 + 0.003, t) for a, b_, t in ((v0, mid, "in"), (mid, v1, "out"))]
            for e, v in c:
                u.keys.append(e.key)
                if e.kind == "pump":
                    y += slack
                    ym, rb = y + v / 2, max(gb.d * 0.36, 0.05)
                    foot = min(gb.w, gb.l) * 0.42
                    how = "wet" if not gb.motor else "stage" if gb.motor > 2.4 * gb.axis and gb.d < 1.15 * gb.w else "inline"
                    u.things.append(Thing(how, (x, y, zz), "y", v, g.branch.dn, "flange", e.name + (f", {e.maker} {e.model}" if e.model else ""), (gb.axis, gb.motor, gb.h, gb.d, gb.w)))
                    u.solids += [Solid((x - foot, ym - foot, base - 0.03), (x + foot, ym + foot, base), 0.0, "frame"), Solid((x, ym, base), (x, ym, base + max(gb.motor, gb.axis * 1.4)), rb, "pump", True),
                                 Solid((x, y, zz), (x, y + v, zz), sizes.flange(g.branch.dn) / 2 * 0.8, "pump", True), Solid((x, ym, base + gb.motor), (x, ym, base + gb.h), gb.d / 2, "motor", True)]
                    if gb.w > gb.d * 1.15:
                        u.solids.append(Solid((x + gb.d * 0.35, ym - 0.05, base + gb.motor + (gb.h - gb.motor) * 0.35), (x + min(gb.w / 2, gb.d / 2 + 0.09), ym + 0.05, base + gb.motor + (gb.h - gb.motor) * 0.75), 0.0, "motor", True))
                else:
                    u.solids += fitting(e, y, v, x, zz)
                    u.things.append(self.thing(e, (x, y, zz), "y", v))
                y += v + joint
                for t in self.taps(k, e, c):                 # манометры и датчики — в стыке за арматурой
                    self.dial(u, t, (x, y - joint / 2, zz), g.branch.dn)
            top = max(top, base + gb.h)
        u.h = top
        u.motor = base + min(gb.motor for gb, _ in gabs) if main.motor else None
        u.carry = (min(main.w, main.l), main.h)
        u.ports = {"in": (0.0, v0, z), "in2": (x_in2, v0, z), "out": (ln, v1, z), "out2": (x_out2, v1, z)}
        q1, qf1 = (0.0, g.q / g.n_work) if g.fire else (g.q / g.n_work, g.q / g.n_work)
        for i in range(g.n_work):                            # вода идёт через рабочие насосы: расход коллектора убывает и нарастает
            x0, x1, rest = 0.0 if i == 0 else xs[i - 1], ln if i == g.n_work - 1 else xs[i + 1], g.n_work - i
            u.streams += [Stream((x0, v0, z), (xs[i], v0, z), g.suction.dn, q1 * rest, qf1 * rest, False), Stream((xs[i], v0, z), (xs[i], v1, z), g.branch.dn, q1, qf1),
                          Stream((xs[i], v1, z), (x1, v1, z), g.pressure.dn, q1 * (i + 1), qf1 * (i + 1))]
        if past:                                             # мимо насосов вода идёт, только когда они отключены
            u.streams.append(Stream((xb, v0, z), (xb, v1, z), g.pressure.dn, 0.0, 0.0))
        if sr:
            u.streams.append(Stream((x_in2, v0, z), (xs[max(g.n_work - 1, 0)], v0, z), g.suction.dn, 0.0, 0.0, False))
        if pl_:
            u.streams.append(Stream((xs[0], v1, z), (x_out2, v1, z), g.pressure.dn, 0.0, 0.0))
        n1, mass = len(rows), piping.CHANNEL * (2 * (fx1 - fx0) + 3 * (b - 0.04))
        u.items = [Item("frame", f"Рама под {u.name[0].lower() + u.name[1:]}, {fmt((fx1 - fx0) * 1000, 0)}×{fmt((b - 0.04) * 1000, 0)} мм, швеллер 8П", "ГОСТ 8240-97", 1, "шт.", round(mass, 1), "в поставке комплектной установки" if pack else ""), Item("anchor", "Анкер М12 в пол", "", 6)]
        if not pack:                                         # у комплектной установки фитинги и коллекторы — из поставки
            for els in chain:
                u.items += joints([(self.conn(e), e.dn or g.branch.dn) if e.kind != "pump" else ("flange", g.branch.dn) for e, _ in els])
            for els_ in (sl, sr, pr, pl_, [e for e, _ in past]):
                if els_:
                    u.items += joints([(self.conn(e), e.dn or g.suction.dn) for e in els_])
            if past:
                u.items += self.fit("tee", g.suction.dn, g.pressure.dn) + self.fit("tee", g.pressure.dn)
                u.tubes[g.pressure.dn] = u.tubes.get(g.pressure.dn, 0.0) + max(depth - sum(v for _, v in past), 0.0)
            for col in (g.suction, g.pressure):
                u.items += self.fit("tee", col.dn, g.branch.dn, n1 - 1) + self.fit("elbow", g.branch.dn) + (self.fit("reducer", col.dn, g.branch.dn) if col.dn != g.branch.dn else [])
                u.tubes[col.dn] = u.tubes.get(col.dn, 0.0) + xs[-1] - xs[0] + 0.1
            if dn != g.branch.dn:
                u.items += self.fit("reducer", max(dn, g.branch.dn), min(dn, g.branch.dn), 2 * n1)
            u.tubes[g.branch.dn] = u.tubes.get(g.branch.dn, 0.0) + sum(max(depth - sum(v for _, v in c), 0.0) for c in chain)
        q1, vb = g.q / g.n_work, HY.velocity(g.q / g.n_work, g.branch.d) ** 2 / 19.61
        first = [e for e, _ in chain[0]]
        k = next(i for i, e in enumerate(first) if e.kind == "pump")
        turn = (self.z["zeta_branch"] + (self.z["zeta_reducer"] if dn != g.branch.dn else 0.0)) * vb
        u.drop = tuple(HY.loss(col, g.q, ln) + self.lost(e, g.q, col.d) + self.lost(els, q1, g.branch.d) + turn for col, e, els in ((g.suction, sl, first[:k]), (g.pressure, pr, first[k + 1:])))      # type: ignore[assignment]
        model = f"{rec.get('maker', '')} {rec.get('model', '')}".strip() or "марка не подобрана"
        u.size = f"{model}: {len(rows)} шт., шаг {fmt(xs[1] - xs[0], 2)} м" if len(xs) > 1 else model
        return u

    def node(self, key: str, name: str, els: list[Any], z: float) -> Unit | None:
        """Узел учёта: ряды арматуры друг над другом, счётчик — на оси z."""
        els = [e for e in els if SYMS[e.block].length and e.line and e.kind]
        rows: dict[str, list[Any]] = {}
        for e in els:
            rows.setdefault("in1" if e.line == "main" else e.line, []).append(e)          # общая труба продолжает линию первого ввода
        if not rows:
            return None
        order = sorted(rows.values(), key=lambda es: not any(e.kind == "meter" for e in es))
        lv = [z, z + 0.45, z - 0.4, z + 0.85, z + 1.25]
        from .insert import REDUCER
        dm = max(e.dn or 0 for e in els)
        inlet = self.d["inlet"]
        pad = max(0.15 + dm / 1000, 0.06 + 0.005 * dm) if len(rows) > 1 else 0.08
        spans, joint = [], 0.03
        cones: dict[tuple[int, int], tuple[float, float]] = {}          # где на ряду переход: диаметры до и после
        for k, es in enumerate(order):
            seq: list[tuple[Any, float]] = []
            cur = dm

            def turn(to: float, k: int = k, seq: list[tuple[Any, float]] = seq) -> None:
                """Переход на другой диаметр — со своей длиной."""
                nonlocal cur
                if to and to != cur:
                    cones[k, len(seq)] = cur, to
                    seq.append((None, REDUCER.get((int(max(cur, to)), int(min(cur, to))), (80, 0))[0] / 1000))
                    cur = to
            for e in es:
                turn(e.dn or 0)
                if e.kind == "meter":
                    seq.append((None, (inlet["l_before"] or 0) * (e.dn or 0) / 1000))
                seq.append((e, self.len(e)))
                if e.kind == "meter":
                    seq.append((None, (inlet["l_after"] or 0) * (e.dn or 0) / 1000))
            turn(dm)
            spans.append(seq)
        ln = max(sum(v + joint for _, v in s) for s in spans) + 2 * pad
        f = max(sizes.flange(dm), 0.16)
        b = max(0.3, f + 0.1)
        yc = b / 2
        exact = all(e.model for e in els)
        u = Unit(key, name, "node", ln, b, 0.4, "сумма длин арматуры" + ("" if exact else ": где марка не выбрана — средняя по базе"), not exact, dn=dm, z=z)
        for k, s in enumerate(spans):
            zz = lv[min(k, len(lv) - 1)]
            pipe = dm / 2000 + 0.003
            last, rr0 = 0.0 if k == 0 else pad / 2, pipe
            x = pad + (ln - 2 * pad - sum(v + joint for _, v in s)) / 2
            for i, (_, v) in enumerate(s):                    # труба того диаметра, что на этом куске: до перехода и после
                if (k, i) in cones:
                    r0, r1 = (c / 2000 + 0.003 for c in cones[k, i])
                    u.solids += [Solid((last, yc, zz), (x, yc, zz), r0, "in"), Solid((x, yc, zz), (x + v, yc, zz), max(r0, r1), "steel", True)]
                    u.things.append(Thing("cone", (x, yc, zz), "x", v, 0.0, "", f"Переход DN {fmt(max(cones[k, i]), 0)}×{fmt(min(cones[k, i]), 0)}", (r0, r1)))
                    last, rr0 = x + v, r1
                x += v + joint
            u.solids.append(Solid((last, yc, zz), (ln if k == 0 else ln - pad / 2, yc, zz), rr0, "in"))
            if k:
                for x in (pad / 2, ln - pad / 2):
                    u.solids.append(Solid((x, yc, min(z, zz)), (x, yc, max(z, zz)), pipe, "in"))
            x = pad + (ln - 2 * pad - sum(v + joint for _, v in s)) / 2
            for e, v in s:
                if e:
                    u.keys.append(e.key)
                    u.solids += [Solid((x + a[1], yc, zz + a[2]), (x + c[1], yc, zz + c[2]), rr, t, True) for a, c, rr, t in shape(e, v)]
                    u.things.append(self.thing(e, (x, yc, zz), "x", v))
                x += v + joint
        u.h = max(max(s.a[2], s.b[2]) + s.r for s in u.solids) - z
        legs = max(2, ceil(ln / 2.0) + 1) if ln > 2.5 else 2                 # стойки рамы: не реже чем через 2 м
        for i in range(legs):
            x = pad * 0.7 + (ln - 1.4 * pad) * i / (legs - 1)
            u.solids += [Solid((x - 0.025, yc - 0.025, 0.0), (x + 0.025, yc + 0.025, z), 0.0, "frame"), Solid((x - 0.05, 0.02, 0.0), (x + 0.05, b - 0.02, 0.01), 0.0, "frame")]
        u.solids.append(Solid((pad * 0.7, yc - 0.025, 0.05), (ln - pad * 0.7, yc + 0.025, 0.1), 0.0, "frame"))
        u.items = [Item("frame", f"Рама: {name[0].lower() + name[1:]}, стоек {legs}, уголок 50×50×5", "ГОСТ 8509-93", 1, "шт.", round(piping.ANGLE * (legs * (z + b) + ln), 1)), Item("anchor", "Анкер М12 в пол", "", 2 * legs)]
        for k, s in enumerate(spans):
            devs = [e for e, _ in s if e]
            u.items += joints([(self.conn(e), e.dn or dm) if e else ("pipe", 0.0) for e, v in s if e or v > 0.02])
            own = next((e.dn for e in devs if e.kind == "meter"), None) or max(e.dn or 0 for e in devs)
            dns = [dm, *(e.dn or dm for e in devs), dm]
            for a, c in zip(dns, dns[1:], strict=False):       # счётчик меньше трубы: переходы до и после него
                if a != c:
                    u.items += self.fit("reducer", max(a, c), min(a, c))
            u.tubes[dm] = u.tubes.get(dm, 0.0) + 2 * pad
            u.tubes[own] = u.tubes.get(own, 0.0) + max(ln - 2 * pad - sum(v for i, (e, v) in enumerate(s) if e or (k, i) in cones), 0.0)
            if k:                                            # обводная линия и второй ряд: врезки, повороты, стояки
                u.items += self.fit("tee", dm, 0.0, 2) + self.fit("elbow", dm, 0.0, 2)
                u.tubes[dm] += 2 * abs(lv[min(k, len(lv) - 1)] - z)
        u.ports = {"in": (0.0, yc, z), "out": (ln, yc, z)}
        u.streams = self.through(spans, lv, ln, pad, yc, dm) if key == "node" else []
        u.size = f"{len(els)} шт. арматуры, DN {fmt(dm, 0)}"
        return u

    def thing(self, e: Any, a: P3, way: str, ln: float) -> Thing:
        """Деталь для подробного вида по элементу схемы."""
        kind = e.kind if e.kind in ("check", "filter", "flex", "meter", "prv", "evalve") else "disk_k" if e.block == "ZATVOR_K" else "disk" if e.block.startswith("ZATVOR") else "gate" if e.block.startswith("ZADV") else "sensor" if e.kind == "kip" else "ball"
        return Thing(kind, a, way, ln, e.dn or 50, self.conn(e), f"{e.name} DN {fmt(e.dn or 50, 0)}" + (f", {e.maker} {e.model}" if e.model else ""))

    def taps(self, k: str, e: Any, row: list[tuple[Any, float]]) -> list[Any]:
        """Приборы ветви, которые на схеме стоят сразу за элементом e."""
        line = [a for a in self.s.els if a.line == k]
        rest = line[line.index(e) + 1:]
        n = next((i for i, a in enumerate(rest) if SYMS[a.block].length), len(rest))
        return [a for a in rest[:n] if a.block in ("MANOMETR", "DATCHIK")]

    def dial(self, u: Unit, e: Any, p: P3, dn: float) -> None:
        """Манометр или датчик на бобышке."""
        h = sizes.flange(dn) / 2 + 0.07
        gauge = e.block == "MANOMETR"
        u.things.append(Thing("gauge" if gauge else "sensor", p, "z", h, dn, "", e.name))
        u.solids += [Solid(p, (p[0], p[1], p[2] + h), 0.008, "steel", True), Solid((p[0], p[1] - 0.012, p[2] + h + 0.035), (p[0], p[1] + 0.012, p[2] + h + 0.035), 0.036, "steel", True)]

    def through(self, spans: list[Any], lv: list[float], ln: float, pad: float, yc: float, dm: float) -> list[Stream]:
        """Путь воды в узле учёта: через счётчики, а при пожаре с электрозатвором — мимо."""
        x = self.r.x
        q, qf = x.get("q_in") or 0.0, (x.get("q_in") or 0.0) + (x.get("q_fire") or 0.0)
        met = [k for k, s in enumerate(spans) if any(e and e.kind == "meter" for e, _ in s)] or [0]
        past = [k for k in range(len(spans)) if k not in met] if x.get("bypass_electro") else []
        fire = past or met
        x0, x1, z = pad / 2, ln - pad / 2, lv[0]
        out = [Stream((0.0, yc, z), (x0, yc, z), dm, q, qf), Stream((x1, yc, z), (ln, yc, z), dm, q, qf)]
        for k in dict.fromkeys([*met, *fire[:1]]):
            zz = lv[min(k, len(lv) - 1)]
            a, b = q / len(met) if k in met else 0.0, (0.0 if k not in fire else qf if past else qf / len(met))
            dn = next((e.dn for e, _ in spans[k] if e and e.kind == "meter"), None) or dm
            if zz != z:
                out += [Stream((x0, yc, z), (x0, yc, zz), dm, a, b), Stream((x1, yc, zz), (x1, yc, z), dm, a, b)]
            out.append(Stream((x0, yc, zz), (x1, yc, zz), dn, a, b))
        return out

    def box(self, key: str, name: str, kind: str, dims: tuple[float, float, float], tone: str, src: str, z: float = 0.0) -> Unit:
        ln, b, h = dims
        u = Unit(key, name, kind, ln, b, h, src, True, z=z)
        u.ports = {"in": (0.0, b / 2, min(1.0, h * 0.7) + z), "out": (ln, b / 2, 0.25 + z)}
        u.solids = [Solid((0.0, 0.0, z), (ln, b, z + h), 0.0, tone, True)]
        u.things = [Thing(kind, (0.0, 0.0, z), "z", h, title=name, size=(ln, b, h))]
        if kind == "panel":
            u.items = [Item("anchor", "Анкер М8 в стену", "", 4)]
        return u

    def cylinder(self, key: str, name: str, v: float, model: str) -> Unit:
        rec = self.rec("tank", model)
        d, h, exact = sizes.tank(rec, v)
        u = Unit(key, name, "tank", d, d, h, "размеры из базы оборудования" if exact else "размеров нет: приняты по объёму", not exact, carry=(d, h), mass=rec.get("mass"))
        z0 = tank_base(h)
        u.solids = [Solid((d / 2, d / 2, z0), (d / 2, d / 2, h), d / 2, "tank", True), Solid((d / 2, d / 2, z0 - 0.08), (d / 2, d / 2, z0), 0.02, "steel", True), Solid((d / 2, d / 2, z0 - 0.08), (d / 2, d + STUB, z0 - 0.08), 0.02, "steel", True)]
        u.solids += [Solid((d / 2 + d * LEG * cos(a), d / 2 + d * LEG * sin(a), 0.0), (d / 2 + d * LEG * cos(a), d / 2 + d * LEG * sin(a), z0 + 0.05), 0.018, "frame", True) for a in LEGS]
        u.things = [Thing("tank", (d / 2, d / 2, 0.0), "z", h, title=f"{name}, {fmt(v * 1000, 0)} л" + (f", {model}" if model else ""), size=(d, d, h))]
        u.ports = {"in": (d / 2, d + STUB, z0 - 0.08)}       # патрубок снизу, между ножками выведен вперёд: труба опускается перед баком
        if d >= 0.4:
            u.items = [Item("anchor", "Анкер М10 в пол", "", 3)]
        u.size = f"{fmt(v * 1000, 0)} л" + (f", {model}" if model else "")
        return u


def build(p: Project, r: Result, rules: Rules, items: Callable[[str], list[dict[str, Any]]]) -> tuple[list[Unit], Unit | None, list[Opening], list[Link], dict[str, str]]:
    """Агрегаты, приямок, проёмы и связи. Последнее — что по умолчанию стоит в другом помещении и почему."""
    mk, d, s, x = Maker(p, r, rules, items), r.data, r.scheme, r.x
    us: list[Unit] = []
    links: list[Link] = []
    ops: list[Opening] = []
    away: dict[str, str] = {}
    floor = d["bld"]["z_pump"] or 0.0
    h = d["room"]["h"] or HEIGHT
    ed = p.layout.get("units", {})
    zi = d["inlet"]["z"]
    zi = min(max((zi if zi is not None else floor + 0.5) - floor, 0.3), h - 0.3)
    dn_in = x["inlet_pipe"].dn if x.get("inlet_pipe") else 50.0
    node = mk.node("node", NODE, [e for e in s.els if e.node == NODE], (ed.get("node") or {}).get("z") or NODE_Z)
    if node:
        us.append(node)
        zm = d["bld"]["z_meter"]
        if zm is not None and abs(zm - floor) > 0.5:
            away["node"] = "пол водомерного узла на другой отметке"
    src = "node.out" if node else "in1"
    qi, qf = x.get("q_in") or 0.0, x.get("q_fire") or 0.0
    main = x["main_pipe"].dn if x.get("main_pipe") else dn_in
    n_in = int(d["inlet"]["count"])
    for k in range(n_in):
        name = "Ввод водопровода" + (f" {k + 1}" if n_in > 1 else "")
        ops.append(Opening(f"in{k + 1}", name, "S", 0.4 + 0.5 * k, zi, dn_in, "В0"))
        if node:
            links.append(Link(f"in{k + 1}", "node.in", "В0", dn_in, name, qi, qi + qf, dn_in))
    if d["wt"]["on"]:
        us.append(mk.box("wt", "Блок водоподготовки", "wt", (1.4, 0.7, 1.8), "box", "размеры условные: впишите по паспорту"))
    if x.get("reservoir"):
        us.append(mk.box("res", "Резервуар", "res", (2.0, 1.5, 1.5), "tank", "на плане условно: размеры по расчёту — на странице «Насосная»"))
        links.append(Link(src, "res.in", "В0", dn_in, "К резервуару", qi, qi + qf, main))
        src = "res.out"
    top = h - 0.35
    outs = 0

    def out(key: str, name: str, a: str, sysm: str, dn: float, q: float, qf: float) -> None:
        nonlocal outs
        ops.append(Opening(key, name, "N", 0.4 + 0.4 * outs, top, dn, sysm, out=True))
        links.append(Link(a, key, sysm, dn, name, q, qf, main if a == src else dn))
        outs += 1
    for zr in r.zones:                                       # зоны на напоре сети питаются до резервуара
        if not zr.pumped and zr.pipe:
            out(f"net{zr.idx}", f"В1, зона {zr.n}: в сеть", "node.out" if node else "in1", "В1", zr.pipe.dn, zr.q, zr.q)
    hh = ff = False
    for g in r.groups:
        if g.key.startswith(("jockey", "night")):
            continue
        u = mk.pumps(g)
        if not u:
            continue
        us.append(u)
        if g.key == "circ":
            place = str(d["gvs"].get("place") or "").strip()
            if place and "насосн" not in place.lower():
                away["circ"] = f"стоит там, где готовят горячую воду: {place}"
            continue
        assert g.suction and g.pressure
        ff, hh = ff or g.fire, hh or not g.fire
        two = g.fire and x.get("fire_lines") == 2
        second_in = f"{g.key}.sv2" in mk.by_key                 # второй подвод есть и у хозяйственных насосов, если магистралей две
        q, f = (0.0, g.q) if g.fire else (g.q, g.q)
        links.append(Link(src, f"{g.key}.in", "В0", g.suction.dn, f"К насосам {g.sysm}", q, f, main))
        out("o:" + g.key, f"{g.sysm}: в сеть", f"{g.key}.out", g.sysm, g.pressure.dn, q, f)
        if two or second_in:                                 # второй трубопровод — резерв: весь расход идёт по любому из двух
            links.append(Link(src, f"{g.key}.in2", "В0", g.suction.dn, f"К насосам {g.sysm}, второй трубопровод", trunk=main))
        if two:
            out("o2:" + g.key, f"{g.sysm}: второй трубопровод", f"{g.key}.out2", g.sysm, g.pressure.dn, 0.0, 0.0)
        for ek in (g.key + ".tank", g.key + ".j.tank"):
            e = mk.by_key.get(ek)
            v = (e.params.get("v") if e else None) or 0.0
            if e and (v or e.model):
                us.append(mk.cylinder("tank:" + ek.rsplit(".", 1)[0], f"Бак {g.sysm}", v or mk.rec("tank", e.model).get("v", 0) / 1000, e.model))
                links.append(Link(f"{g.key}.out", f"{us[-1].key}.in", g.sysm, 32.0, f"К баку {g.sysm}", trunk=g.pressure.dn))
    if d["gvs"]["scheme"] == "closed":
        for z in r.zones:
            pre = f"zone{z.idx}.gvs."
            es = [e for e in s.els if e.key.startswith(pre)]
            u = mk.node(f"gvs{z.idx}", f"Счётчик ГВС, зона {z.n}" if len(r.zones) > 1 else "Счётчик ГВС", es, (ed.get(f"gvs{z.idx}") or {}).get("z") or NODE_Z)
            if u:
                us.append(u)
                away[u.key] = f"стоит у теплообменника: {d['gvs'].get('place') or 'ИТП'}"
    for on, key, name in ((hh, "panel", "Щит хозяйственных насосов"), (ff, "panel_f", "Щит пожарных насосов")):
        if on:
            us.append(mk.box(key, name, "panel", (0.6, 0.25, 1.0), "panel", "размеры условные: впишите по паспорту", 0.7))
    pit = None
    if d["room"]["pit"]:
        v = [float(a.replace(",", ".")) for a in re.findall(r"\d+(?:[.,]\d+)?", str(d["room"]["pit_size"] or ""))]
        k = 0.001 if v and max(v) > 20 else 1.0
        own = len(v) >= 2 and min(v[:2]) > 0
        a, b = (v[0] * k, v[1] * k) if own else (0.5, 0.5)
        pit = Unit("pit", "Приямок", "pit", a, b, 0.0, "из поля «Размеры приямка»" if own else "размеры не заданы: принято 0,5 × 0,5 м", not own)
    return us, pit, ops, links, away


# ------------------------------------------------------------------------------ расстановка
def room_for_pipes(pl: Plan, u: Unit, done: list[Unit]) -> bool:
    """К патрубкам можно подвести трубу: рядом ни стены, ни двери, ни соседа; ввод ничем не заставлен."""
    env = clash.envelope(u)
    if any(clash.hit(env, s) for s in pl.stubs):
        return False
    door = clash.door_body(pl)
    others = [clash.envelope(o) for o in done]
    for ref, r in pl.reach.items():
        key, _, port = ref.rpartition(".")
        if key == u.key:
            p = u.world(u.ports[port])
            at = clash.Body("", "", p, (p[0], p[1], max(p[2], pl.h - 0.3)), r)          # стояк от патрубка до потолка: значит, труба пройдёт всегда
            if min(p[0], p[1], pl.l - p[0], pl.w - p[1]) < r + 0.005 or clash.hit(at, door, 0.045) or any(clash.hit(at, e, 0.045) for e in others):
                return False
        else:
            o = next((o for o in done if o.key == key), None)
            if o:
                p = o.world(o.ports[port])
                if clash.hit(clash.Body("", "", p, (p[0], p[1], max(p[2], pl.h - 0.3)), r), env, 0.045):
                    return False
    return True


def reserve(pl: Plan) -> None:
    """Сколько места нужно трубам: у патрубков, у вводов и у выводов, поставленных рукой."""
    assert pl.fitter
    rad = pl.fitter(pl).rad
    pl.reach, pl.stubs = {}, []
    for ln in pl.links:
        r = rad(max(ln.dn, ln.trunk)) * clash.FIT
        for ref in (ln.a, ln.b):
            o = pl.opening(ref)
            if o is None:
                pl.reach[ref] = max(r, pl.reach.get(ref, 0.0))
            elif o.manual or not o.out:
                m, d = r + 0.045, 0.2 + 2 * r
                a, b = o.at - m, o.at + m
                x0, y0, x1, y1 = {"S": (a, 0.0, b, d), "N": (a, pl.w - d, b, pl.w), "W": (0.0, a, d, b), "E": (pl.l - d, a, pl.l, b)}[o.wall]
                pl.stubs.append(clash.Body(o.key, o.name, (x0, y0, o.z - m), (x1, y1, pl.h)))


def spots(pl: Plan, u: Unit, r: Rules) -> Iterator[tuple[float, float, int]]:
    """Места: спиной к каждой стене, затем посреди помещения."""
    back = 0.0 if u.kind == "panel" else BACK
    strict = u.kind == "pumps" and (u.fire and u.pack or u.dn > r.n["room_dn"])
    if not strict:
        for wall in WALLS:
            run = pl.side(wall) - u.l
            if run < 0:
                continue
            for i in range(int(run / STEP + EPS) + 1):
                a = min(i * STEP, run)
                yield {"S": (a, back, 0), "E": (pl.l - back - u.b, a, 90), "N": (a, pl.w - back - u.b, 180), "W": (back, a, 270)}[wall]
    if u.kind in ("panel", "node"):
        return
    m = r.n["room_fire"] if strict and u.fire and u.pack else r.wall if strict else r.n["room_gap"]
    for rot in (0, 90, 180, 270):
        w, h = (u.b, u.l) if rot % 180 else (u.l, u.b)
        nx, ny = int((pl.l - w - 2 * m) / 0.2 + EPS), int((pl.w - h - 2 * m) / 0.2 + EPS)
        for i in range(nx + 1 if pl.l - w - 2 * m >= -EPS else 0):
            for j in range(ny + 1 if pl.w - h - 2 * m >= -EPS else 0):
                yield m + i * 0.2, m + j * 0.2, rot


def end(pl: Plan, ref: str) -> P3 | None:
    """Точка связи: патрубок поставленного агрегата или проём."""
    o = pl.opening(ref)
    if o:
        return pl.point(o)
    key, _, port = ref.rpartition(".")
    u = pl.unit(key)
    return u.world(u.ports[port]) if u and u.placed and port in u.ports else None


def aims(pl: Plan, u: Unit) -> tuple[list[tuple[P3, P3]], list[Rect]]:
    """К чему тянется агрегат: его патрубки и уже известные точки, с которыми они соединены; для щита — его насосы."""
    out = []
    for ln in pl.links:
        for a, b in ((ln.a, ln.b), (ln.b, ln.a)):
            key, _, port = a.rpartition(".")
            o = pl.opening(b) if key == u.key else None
            q = end(pl, b) if key == u.key and not (o and o.out and not o.manual) else None
            if q:
                out.append((u.ports[port], q))
    return out, [v.rect for v in pl.units if u.kind == "panel" and v.placed and v.kind == "pumps" and v.fire == (u.key == "panel_f")]


def pull(u: Unit, to: tuple[list[tuple[P3, P3]], list[Rect]]) -> float:
    """Чем меньше, тем короче трубы к уже поставленному."""
    s = sum(gap(u.rect, r) for r in to[1])
    for p, q in to[0]:
        x, y, _ = u.world(p)
        s += abs(x - q[0]) + abs(y - q[1])
    return s


def layouts(pl: Plan, r: Rules) -> Iterator[tuple[int, list[Any]]]:
    """Расстановки того, что инженер не двигал: сколько не поместилось и места. Порядок пробуется разный; сначала — где трубы короче."""
    todo = [u for u in pl.units if not u.manual]
    if not todo:
        yield sum(not u.placed for u in pl.units), [(u.x, u.y, u.rot) for u in pl.units]
        return
    fixed = [u for u in pl.units if u.manual]
    rank = [{"node": 0, "res": 1, "wt": 1, "pumps": 2, "tank": 3, "panel": 4}, {"pumps": 0, "node": 1, "res": 1, "wt": 2, "panel": 3, "tank": 4}, {"panel": 0, "pumps": 1, "node": 2, "res": 2, "wt": 3, "tank": 4}]
    out: list[tuple[int, float, list[Any]]] = []
    for order in rank:
        for u in todo:
            u.x = u.y = None
        done, lost, total = list(fixed), 0, 0.0
        for u in sorted(todo, key=lambda u: (order[u.kind], -u.l * u.b)):
            pick: tuple[float, tuple[float, float, int]] | None = None
            to = aims(pl, u)
            for spot in spots(pl, u, r):
                u.x, u.y, u.rot = spot
                s = pull(u, to)
                if (pick is None or s < pick[0] - EPS) and r.fits(pl, u, done):      # сначала дешёвое сравнение, потом проверка места
                    pick = s, spot
            if pick:
                u.x, u.y, u.rot = pick[1]
                done.append(u)
                total += pick[0]
            else:
                u.x = u.y = None
                lost += 1 if u.kind in ("tank", "panel") else 3          # лучше остаться без бака, чем без насосов
        for u in todo:                                       # патрубки почти на одной оси — ставим точно: труба без двух лишних отводов
            if u.placed:
                was = u.x, u.y
                u.x, u.y = round(u.x or 0.0, 3), round(u.y or 0.0, 3)
                if align(pl, u, 0.1) and not r.fits(pl, u, [v for v in pl.units if v.placed and v is not u]):
                    u.x, u.y = was
        got = [(u.x, u.y, u.rot) for u in pl.units]
        if all(got != a[2] for a in out):
            out.append((lost, total, got))
    for lost, _, got in sorted(out, key=lambda a: a[:2]):
        yield lost, got


def align(pl: Plan, u: Unit, lim: float) -> bool:
    """Подвинуть агрегат, чтобы его патрубок встал на одну ось с тем, с чем он соединён. lim — на сколько можно сдвинуть."""
    near: dict[int, float] = {}
    for ln in pl.links:
        for a, b in ((ln.a, ln.b), (ln.b, ln.a)):
            o = pl.opening(b)
            if a.rpartition(".")[0] != u.key or o and o.out and not o.manual:
                continue
            p, q = end(pl, a), end(pl, b)
            for k in (0, 1):
                d = q[k] - p[k] if p and q else lim
                if abs(d) < lim and (k not in near or abs(d) < abs(near[k])):
                    near[k] = d
    if not any(abs(d) > 1e-4 for d in near.values()) or not u.placed:
        return False
    u.x, u.y = round((u.x or 0.0) + near.get(0, 0.0), 3), round((u.y or 0.0) + near.get(1, 0.0), 3)
    return True


def options(pl: Plan, o: Opening) -> list[tuple[str, float]]:
    """Места вывода, который не двигали: от ближайшего к патрубку; не в двери."""
    ln = next(a for a in pl.links if a.b == o.key)
    p = end(pl, ln.a) or (pl.l / 2, pl.w, 0.0)
    near = {"S": p[1], "N": pl.w - p[1], "W": p[0], "E": pl.l - p[0]}
    cand: dict[tuple[str, float], float] = {}
    for wall in WALLS:
        side = pl.side(wall)
        a0 = min(max(p[0] if wall in "SN" else p[1], 0.2), side - 0.2)
        for i in range(int(side / 0.1)):
            for a in (a0 + i * 0.1, a0 - i * 0.1):
                if 0.2 - EPS <= a <= side - 0.2 + EPS and not (wall == pl.door.wall and pl.door.at - 0.15 < a < pl.door.at + pl.door.w + 0.15):
                    cand.setdefault((wall, round(a, 3)), near[wall] + abs(a - a0))
    return sorted(cand, key=lambda k: (cand[k], k)) or [(o.wall, o.at)]


_routes: dict[Any, Any] = {}


def trace(pl: Plan, rad: Callable[[float], float], quick: bool = False) -> None:
    """Трубы: линии от одного патрубка — деревом, следующая врезается в ближайшее место. Обходят агрегаты, дверь и друг друга."""
    sign = (quick, pl.l, pl.w, pl.h, pl.door.wall, pl.door.at, pl.door.w, pl.door.h, *((u.key, u.x, u.y, u.rot, u.flip, u.l, u.b, u.h, *((s.a, s.b, s.r) for s in u.solids), *u.ports.items()) for u in pl.units if u.placed),
            *((o.key, o.manual, *((o.wall, o.at, o.z) if o.manual or not o.out else ())) for o in pl.openings), *((a.a, a.b, a.sysm, rad(a.dn), rad(max(a.dn, a.trunk))) for a in pl.links))
    if sign not in _routes:                                  # правка не трогала помещения — трассы те же
        if len(_routes) > 40:
            _routes.clear()
        way = Router(pl, rad, lambda ref: end(pl, ref), lambda ref: port_arm(pl, ref))
        if quick:
            way.cells = QUICK
        _routes[sign] = way.run(lambda o: options(pl, o), 2 if quick else TRIES)
    trees, got = _routes[sign]
    pl.trees, pl.routes = list(trees.values()), []
    for k, (j, pts, g) in sorted(got.items()):
        ln = pl.links[k]
        o = pl.opening(ln.b)
        if o and o.out and not o.manual:
            (o.wall, o.at), o.z = j.place[g], pts[-1][2]
        pl.routes.append(Route(ln.sysm, ln.dn, pts, ln.name))


def port_arm(pl: Plan, ref: str) -> tuple[int, int, int] | None:
    key, _, port = ref.rpartition(".")
    u = pl.unit(key)
    return u.arm(port) if u and port in u.ports else None


def outfit(pl: Plan, quick: bool = False) -> None:
    """Трубы, фитинги, крепления, материалы, потери и пересечения для нынешних мест."""
    if not pl.fitter:
        return
    f = pl.fitter(pl)
    trace(pl, f.rad, quick)
    f.tubes = piping.tubes(pl, f.rad, end)
    us = [u for u in pl.units if u.placed]
    f.room = clash.Obstacles(us, clash.door_body(pl), [clash.Body("", f"труба {s}", a, b, r * clash.FIT) for _, s, a, b, r, *_ in f.tubes])
    for t in pl.trees:
        f.tree(t)
    for u in pl.units:
        if u.placed:
            f.unit(u)
    f.openings()
    pl.parts, pl.bom, pl.loss = f.parts, f.bom(), piping.losses(pl, f)
    pl.clash = clash.find(pl, f.tubes, f.parts)


def fingerprint(pl: Plan) -> str:
    """Отпечаток плана: что где стоит и сколько материалов. Сдвинули агрегат или сменился насос — отпечаток другой."""
    keep = ([(u.key, round(u.x, 3), round(u.y, 3), round(u.l, 3), round(u.b, 3), round(u.h, 3), u.rot) for u in pl.units if u.placed], [(o.key, o.wall, round(o.at, 3), round(o.z, 3)) for o in pl.openings], [(a.name, round(a.qty, 2), a.unit) for a in pl.bom])
    return hashlib.sha256(repr(keep).encode()).hexdigest()[:16]


def approved(p: Project, pl: Plan | None) -> bool:
    """План утвердил инженер, и с тех пор он не менялся."""
    return pl is not None and bool(p.layout.get("approved")) and p.layout["approved"] == fingerprint(pl)


def place_pit(pl: Plan, r: Rules) -> None:
    """Приямок — в угол, где он никому не мешает."""
    u = pl.pit
    if not u or u.manual:
        return
    us = [a.rect for a in pl.units if a.placed]
    door = door_zone(pl, r.n["room_door"])
    xs, ys = ([round(0.1 + i * STEP, 3) for i in range(int(max(side - own - 0.2, 0) / STEP) + 1)] for side, own in ((pl.l, u.l), (pl.w, u.b)))
    spot = sorted((min(x, pl.l - x - u.l) + min(y, pl.w - y - u.b), x, y) for x in xs for y in ys)
    for _, u.x, u.y in spot:                                 # от углов к середине: первое свободное место и есть лучшее
        if gap(u.rect, door) >= -EPS and all(gap(u.rect, a) >= -EPS for a in us):
            return
    u.x, u.y = 0.1, 0.1


# ------------------------------------------------------------------------------ сборка
def make(p: Project, r: Result, norms: Any, items: Callable[[str], list[dict[str, Any]]]) -> Plan | None:
    """План для показа и печати. None — схемы нет."""
    if not r.scheme or not r.data:
        return None
    d, ro, lay = r.data, r.data["room"], p.layout
    deep = (d["bld"]["z_pump"] or 0.0) < 0
    rules = Rules(norms, deep)
    us, pit, ops, links, away = build(p, r, rules, items)
    ed = lay.get("units", {})
    off = []
    for u in list(us):
        a = ed.get(u.key, {})
        if a.get("off", u.key in away):
            us.remove(u)
            off.append((u.key, u.name + (f" — {away[u.key]}" if u.key in away else "")))
    gone = {k for k, _ in off}
    if "node" in gone:                                       # узел учёта в другом месте: труба от него входит через стену
        links = [replace_end(a) for a in links if a.b != "node.in"]
    links = [a for a in links if a.a.rpartition(".")[0] not in gone and a.b.rpartition(".")[0] not in gone]
    ops = [o for o in ops if not o.out or any(a.b == o.key for a in links)]
    for u in [*us, *([pit] if pit else [])]:
        adjust(u, ed.get(u.key, {}))
    for o in ops:
        a = lay.get("ports", {}).get(o.key)
        if a:
            o.wall, o.at, o.z, o.manual = a["wall"], a["at"], a.get("z", o.z), True
    door = Opening("door", "Дверь", "E", 0.3, w=ro["door_w"] or DOOR[0], h=ro["door_h"] or DOOR[1])
    a = lay.get("door")
    if a:
        door.wall, door.at, door.manual = a["wall"], a["at"], True
    pl = Plan(ro["l"] or 0.0, ro["w"] or 0.0, ro["h"] or HEIGHT, us, ops, door, links, off=off, deep=deep, pit=pit)
    tubes = [HY.pipe_from(a) for a in r.x.get("db_pipes", [])]
    titles = {a["dn"]: a["name"] or a["model"] for a in reversed(r.x.get("db_pipes", []))}
    pl.fitter = lambda pl: piping.Fitter(pl, d["pref"]["mat"], tubes, titles, norms, bool(ro["insul"]))
    own = bool(ro["l"] and ro["w"])
    sign = (own, pl.l, pl.w, rules.wall, *rules.n.values(), door.manual, door.wall, door.at, door.w, *((u.key, round(u.l, 3), round(u.b, 3), u.dn, u.x, u.y, u.rot, u.flip) for u in [*us, *([pit] if pit else [])]), *((o.key, o.wall, o.at) for o in ops if o.manual or not o.out))
    got = _found.get(sign)
    if got:                                                  # правка не трогала ни размеров, ни мест: искать заново нечего
        pl.l, pl.w, pl.auto_size, door.wall, door.at, xs = got
        second(pl)
        put(us, xs)
    else:
        (settle if own else suggest)(pl, rules)
        if len(_found) > 20:
            _found.clear()
        _found[sign] = pl.l, pl.w, pl.auto_size, door.wall, door.at, [(u.x, u.y, u.rot) for u in us]
    reserve(pl)
    pl.unplaced = [u.key for u in pl.units if not u.placed]
    place_pit(pl, rules)
    refresh(pl, rules)
    return pl


_found: dict[Any, Any] = {}


def refresh(pl: Plan, r: Rules, quick: bool = False) -> None:
    """Выводы, трубы и проверка для нынешних мест. quick — на каждый шаг мыши: порядок прокладки не перебирается."""
    outfit(pl, quick)
    pl.walk = walk(pl, r)
    pl.problems = r.check(pl)


def keep(p: Project, pl: Plan) -> None:
    """Запоминает места всего, что стоит: после первой правки программа ничего сама не переставляет."""
    us = p.layout.setdefault("units", {})
    for u in [*pl.units, *([pl.pit] if pl.pit else [])]:
        if u.placed:
            us.setdefault(u.key, {}).update(x=round(u.x or 0.0, 3), y=round(u.y or 0.0, 3), rot=u.rot)
    p.layout["door"] = {"wall": pl.door.wall, "at": round(pl.door.at, 3)}


def forget(p: Project) -> None:
    """Расставить заново: места забываются, размеры и «стоит в другом месте» остаются."""
    for a in p.layout.get("units", {}).values():
        for k in ("x", "y", "rot", "flip"):
            a.pop(k, None)
    p.layout.pop("door", None)
    p.layout["ports"] = {k: v for k, v in p.layout.get("ports", {}).items() if k.startswith("in")}


def replace_end(a: Link) -> Link:
    return replace(a, a="in1") if a.a == "node.out" else a


def adjust(u: Unit, a: dict[str, Any]) -> None:
    """Правки инженера: размеры и место."""
    if any(a.get(k) for k in ("l", "b", "h")):
        ln, b, h = a.get("l") or u.l, a.get("b") or u.b, a.get("h") or u.h
        kl, kb, kh = ln / u.l, b / u.b, h / u.h if u.h else 1.0
        z = u.z if u.kind == "node" else 0.0

        def f(q: P3) -> P3:
            return q[0] * kl, q[1] * kb, q[2] if z else q[2] * kh
        u.solids = [replace(s, a=f(s.a), b=f(s.b), r=s.r * min(kl, kb, 1.0) if u.kind != "tank" else s.r * kl) for s in u.solids]
        u.streams = [replace(s, a=f(s.a), b=f(s.b)) for s in u.streams]
        u.things = [replace(t, a=f(t.a), ln=t.ln * {"x": kl, "y": kb, "z": kh if u.kind not in ("pumps", "node") else 1.0}[t.way], size=(t.size[0] * kl, t.size[1] * kb, t.size[2] * kh) if t.kind in ("tank", "panel", "res", "wt", "box") else t.size) for t in u.things]
        u.ports = {k: f(q) for k, q in u.ports.items()}
        u.l, u.b, u.h, u.src, u.guess = ln, b, h, "размеры заданы вручную", False
        if u.carry[0]:
            u.carry = (min(ln, b), h) if u.kind == "tank" else u.carry
    u.flip = bool(a.get("flip"))
    if a.get("x") is not None:
        u.x, u.y, u.rot, u.manual = a["x"], a["y"], int(a.get("rot", 0)) % 360, True


def put(us: list[Unit], xs: list[Any]) -> None:
    for u, a in zip(us, xs, strict=True):
        u.x, u.y, u.rot = a


def doors(pl: Plan) -> list[tuple[str, float]]:
    """Где может стоять дверь, если её не ставили рукой."""
    d = pl.door
    if d.manual:
        return [(d.wall, d.at)]
    got = [(w, round(at, 3)) for w, at in (("E", 0.3), ("E", pl.w - d.w - 0.3), ("N", pl.l - d.w - 0.3), ("S", pl.l - d.w - 0.3)) if at >= 0.05 and at + d.w <= pl.side(w) - 0.05]
    free = [(w, at) for w, at in got if not any(o.wall == w and at - 0.15 < o.at < at + d.w + 0.15 for o in pl.openings if o.manual or not o.out)]
    return free or got or [(d.wall, d.at)]


def second(pl: Plan) -> None:
    """Второй ввод, который не двигали: рядом с первым, внутри стены и не в двери."""
    a, b = pl.opening("in1"), pl.opening("in2")
    if not a or not b or b.manual:
        return
    d = pl.door
    b.wall = a.wall
    for at in (a.at + s * k * 0.1 for k in range(5, 40) for s in (1, -1)):
        if 0.2 <= at <= pl.side(a.wall) - 0.2 and not (d.wall == a.wall and d.at - 0.15 < at < d.at + d.w + 0.15):
            b.at = round(at, 3)
            return


def settle(pl: Plan, r: Rules) -> tuple[int, int, int]:
    """Первая расстановка, где поместилось всё и ничто ни во что не упирается; нет такой — лучшая из найденных. Пересечение хуже, чем
    агрегат, которому не нашлось места: с пересечениями документы не выпустить. Возвращает: пересечений, не поместилось, агрегатов без подхода."""
    best: tuple[tuple[int, int, int], Any] | None = None
    was = [(u.x, u.y, u.rot) for u in pl.units]
    for door in doors(pl):
        pl.door.wall, pl.door.at = door
        second(pl)
        reserve(pl)
        put(pl.units, was)
        for lost, xs in layouts(pl, r):
            if best and not best[0][0] and lost > best[0][1]:
                break
            put(pl.units, xs)
            place_pit(pl, r)
            outfit(pl)
            k = len(pl.clash), lost, sum(not z.ok for z in walk(pl, r).zones)
            if best is None or k < best[0]:
                best = k, (door, xs)
            if k == (0, 0, 0):
                return k
    assert best is not None
    (pl.door.wall, pl.door.at), xs = best[1]
    second(pl)
    put(pl.units, xs)
    return best[0]


def suggest(pl: Plan, r: Rules) -> None:
    """Размеры не заданы: наименьшее помещение с шагом 0,5 м, куда всё встаёт с проходами и без пересечений. Заданную сторону не меняет."""
    pl.auto_size = True
    ls = [pl.l] if pl.l else [2.5 + 0.5 * i for i in range(32)]
    ws = [pl.w] if pl.w else [2.5 + 0.5 * i for i in range(14)]
    need = sum(u.l * u.b for u in pl.units)
    big = max([min(u.l, u.b) for u in pl.units] or [0])
    long = max([u.l for u in pl.units] or [0])
    size = sorted(((a, b) for a in ls for b in ws if (b <= a <= 2.5 * b or pl.l or pl.w) and a * b > 1.6 * need and min(a, b) > big and max(a, b) > long + 0.1), key=lambda t: (t[0] * t[1], t[0]))
    was = [(u.x, u.y, u.rot) for u in pl.units]

    def take(t: tuple[float, float]) -> None:
        pl.l, pl.w = t
        put(pl.units, was)

    def fit(t: tuple[float, float]) -> bool:
        take(t)
        for door in doors(pl):
            pl.door.wall, pl.door.at = door
            second(pl)
            reserve(pl)
            put(pl.units, was)
            if next(layouts(pl, r))[0] == 0:
                return True
        return False
    if not size:
        take((pl.l or 6.0, pl.w or 4.0))
        settle(pl, r)
        return
    lo, hi = 0, len(size) - 1
    while lo < hi:                                           # по площади почти монотонно: точный минимум не нужен
        mid = (lo + hi) // 2
        if fit(size[mid]):
            hi = mid
        else:
            lo = mid + 1
    best: tuple[tuple[int, int, int], tuple[float, float]] | None = None
    for t in size[hi:hi + 10]:                               # поместилось, но трубам тесно — берём следующее по площади
        take(t)
        k = settle(pl, r)
        if best is None or k < best[0]:
            best = k, t
        if k == (0, 0, 0):
            return
    assert best is not None
    take(best[1])
    settle(pl, r)


__all__ = ["Plan", "Unit", "Opening", "Problem", "Route", "Rules", "Solid", "make", "refresh", "keep", "forget", "gap", "sides", "nearest"]
