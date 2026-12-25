"""Пересечения тел в помещении: агрегаты, трубы с фитингами, крепления, двери, стены.

Все тела стоят по осям: коробка или цилиндр вдоль одной из осей. Поэтому проверка точная и быстрая, без сеток и приближений.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .room import Plan, Unit

P3 = tuple[float, float, float]
TOUCH = 0.002                              # касание — ещё не пересечение
FIT = 1.22                                 # фитинг толще трубы
SUPPORTS = ("hanger", "bracket", "stand", "clip")
DOOR = 0.6                                 # на столько вглубь помещения дверной проём должен быть свободен от труб


@dataclass(slots=True)
class Body:
    """Тело: сердцевина (отрезок или коробка) и радиус вокруг неё; box — габарит с плоскими торцами цилиндра."""
    own: str                               # ключ агрегата, «pipe:дерево», «part:номер», «door»
    name: str
    lo: P3
    hi: P3
    r: float = 0.0
    box: tuple[float, ...] = field(default=())

    def __post_init__(self) -> None:
        lo, hi = self.lo, self.hi
        self.lo = (min(lo[0], hi[0]), min(lo[1], hi[1]), min(lo[2], hi[2]))
        self.hi = (max(lo[0], hi[0]), max(lo[1], hi[1]), max(lo[2], hi[2]))
        r, d = self.r, [b - a for a, b in zip(self.lo, self.hi, strict=True)]
        k = d.index(max(d)) if r and max(d) > 0 else -1      # торец цилиндра плоский; точка с радиусом — шар
        self.box = (*(a - (r if i != k else 0.0) for i, a in enumerate(self.lo)), *(b + (r if i != k else 0.0) for i, b in enumerate(self.hi)))


def hit(a: Body, b: Body, m: float = -TOUCH) -> bool:
    """Тела ближе m друг к другу (по умолчанию — пересекаются)."""
    p, q = a.box, b.box
    if p[0] >= q[3] + m or q[0] >= p[3] + m or p[1] >= q[4] + m or q[1] >= p[4] + m or p[2] >= q[5] + m or q[2] >= p[5] + m:
        return False
    r = a.r + b.r
    if not r:
        return True
    al, ah, bl, bh, s = a.lo, a.hi, b.lo, b.hi, 0.0
    for k in (0, 1, 2):
        d = bl[k] - ah[k]
        if d <= 0.0:
            d = al[k] - bh[k]
        if d > 0.0:
            s += d * d
    return s < (r + m) ** 2


def where(a: Body, b: Body) -> P3:
    """Середина пересечения — туда ставится метка."""
    p, q = a.box, b.box
    return tuple(round((max(p[k], q[k]) + min(p[k + 3], q[k + 3])) / 2, 3) for k in range(3))      # type: ignore[return-value]


def along(a: Body, b: Body) -> bool:
    """Два отрезка лежат на одной прямой с нахлёстом."""
    return any(min(a.hi[k], b.hi[k]) - max(a.lo[k], b.lo[k]) > 0.01 for k in range(3)) and all(min(a.hi[k], b.hi[k]) - max(a.lo[k], b.lo[k]) > -0.003 for k in range(3))


def unit_bodies(u: Unit) -> list[Body]:
    return [Body(u.key, u.name, u.world(s.a), u.world(s.b), s.r) for s in u.solids]


def envelope(u: Unit) -> Body:
    x0, y0, x1, y1 = u.rect
    return Body(u.key, u.name, (x0, y0, u.z if u.kind == "panel" else 0.0), (x1, y1, u.z + u.h))


def door_body(pl: Plan) -> Body:
    d = pl.door
    a, b = d.at, d.at + d.w
    x0, y0, x1, y1 = {"S": (a, 0.0, b, DOOR), "N": (a, pl.w - DOOR, b, pl.w), "W": (0.0, a, DOOR, b), "E": (pl.l - DOOR, a, pl.l, b)}[d.wall]
    return Body("door", "Дверь", (x0, y0, 0.0), (x1, y1, d.h))


class Obstacles:
    """Всё, что стоит в помещении: для проверки креплений."""

    def __init__(self, us: Iterable[Unit], door: Body, tubes: list[Body]):
        self.units = [(envelope(u), unit_bodies(u)) for u in us]
        self.door, self.tubes = door, tubes

    def hits(self, s: Body) -> list[Body]:
        """Что задевает крепление. Своя труба — та, на которой лежит его конец."""
        out = [t for t in self.tubes if hit(s, t) and not (holds(s.lo, t) or holds(s.hi, t))]
        out += [e for e, vs in self.units if hit(s, e) and any(hit(s, v) for v in vs)]
        return out + ([self.door] if hit(s, self.door) else [])


def holds(p: P3, t: Body) -> bool:
    return all(t.lo[k] - 0.003 <= p[k] <= t.hi[k] + 0.003 for k in range(3))


@dataclass
class Clash:
    a: str                                 # чьё тело: ключ агрегата, проёма или «pipe:…», «part:…»
    b: str
    text: str
    p: P3
    keys: list[str] = field(default_factory=list)          # что подсветить и сдвинуть

    @property
    def pair(self) -> tuple[str, ...]:
        return tuple(sorted((self.a.split(":")[0] if self.a.startswith("part") else self.a, self.b.split(":")[0] if self.b.startswith("part") else self.b)))


def low(s: str) -> str:
    return s[0].lower() + s[1:] if s[1:2].islower() else s


def find(pl: Plan, pipes: list[tuple[Any, ...]], parts: Iterable[Any] = ()) -> list[Clash]:
    """Все пересечения плана.

    pipes — куски труб: (дерево, система, начало, конец, радиус, ключи агрегатов по концам линий, патрубки на концах).
    """
    out: list[Clash] = []
    us = [u for u in pl.units if u.placed]
    env = {u.key: envelope(u) for u in us}
    for i, u in enumerate(us):
        e = env[u.key]
        x0, y0, _, x1, y1, z1 = e.box
        if min(x0, y0, pl.l - x1, pl.w - y1) < -TOUCH:
            out.append(Clash(u.key, "wall", f"{u.name}: выходит за стену", (min(max((x0 + x1) / 2, 0.0), pl.l), min(max((y0 + y1) / 2, 0.0), pl.w), z1 / 2), [u.key]))
        if z1 > pl.h + TOUCH:
            out.append(Clash(u.key, "ceiling", f"{u.name}: не помещается по высоте — {z1:.2f} м, а помещение {pl.h:.2f} м".replace(".", ","), ((x0 + x1) / 2, (y0 + y1) / 2, pl.h), [u.key]))
        for v in us[i + 1:]:
            if hit(e, env[v.key]):
                out.append(Clash(u.key, v.key, f"{u.name} и {low(v.name)}: стоят друг на друге", where(e, env[v.key]), [u.key, v.key]))
    door = door_body(pl)
    solid = {u.key: unit_bodies(u) for u in us}
    tubes = [Body(f"pipe:{t}", f"труба {s}", a, b, r * FIT) for t, s, a, b, r, *_ in pipes]
    seen: set[tuple[str, ...]] = set()

    def add(a: Body, b: Body, text: str, keys: list[str]) -> None:
        c = Clash(a.own, b.own, text, where(a, b), keys)
        if c.pair not in seen:                               # одна пара тел — одно замечание
            seen.add(c.pair)
            out.append(c)
    for i, (t, (tree, _, _, _, _, ends, ports)) in enumerate(zip(tubes, pipes, strict=True)):
        mine = [k for k in ends if pl.unit(k)]
        if hit(t, door):
            add(t, door, f"Труба {pipes[i][1]}: перекрывает дверной проём", [*mine, "door"])
        for k, e in env.items():
            if not hit(t, e):
                continue
            near = [Body("", "", p, p, t.r) for u, p in ports if u == k]
            for s in solid[k]:
                if hit(t, s) and not any(hit(n, s, 0.0) for n in near):      # у патрубка труба соединена с агрегатом, это не пересечение
                    add(t, s, f"Труба {pipes[i][1]}: проходит сквозь {low(e.name)}", list(dict.fromkeys([k, *mine])))
                    break
        for j in range(i + 1, len(tubes)):
            q = pipes[j]
            joined = q[0] == tree and bool({q[2], q[3]} & {pipes[i][2], pipes[i][3]})      # соединены в узле: пересечение — только если легли друг на друга
            if along(t, tubes[j]) if joined else hit(t, tubes[j]):
                one = pipes[i][1] == q[1]
                add(t, tubes[j], f"Две трубы {q[1]}: проходят друг сквозь друга" if one else f"Трубы {pipes[i][1]} и {q[1]}: проходят друг сквозь друга", list(dict.fromkeys([*mine, *(k for k in q[5] if pl.unit(k))])))
    d = pl.door
    for i, o in enumerate(pl.openings):
        r = o.dn / 2000 + 0.025                              # гильза
        p = pl.point(o)
        if not r <= o.at <= pl.side(o.wall) - r or not r <= o.z <= pl.h - r:
            out.append(Clash(o.key, "wall", f"{o.name}: за пределами стены", p, [o.key]))
        if o.wall == d.wall and d.at - r < o.at < d.at + d.w + r and o.z < d.h + r:
            out.append(Clash(o.key, "door", f"{o.name}: попадает в дверь", p, [o.key, "door"]))
        for q in pl.openings[i + 1:]:
            if o.wall == q.wall and (o.at - q.at) ** 2 + (o.z - q.z) ** 2 < (r + q.dn / 2000 + 0.025) ** 2:
                out.append(Clash(o.key, q.key, f"{o.name} и {low(q.name)}: гильзы в стене накладываются", p, [o.key, q.key]))
    room = Obstacles(us, door, tubes)
    for i, d in enumerate(parts):
        if d.kind in SUPPORTS:
            for a, b, r, _ in d.solids[1:]:                   # первое тело — хомут на своей трубе
                s = Body(f"part:{i}", d.title, a, b, r)
                for o in room.hits(s):
                    k = next((j for j, t in enumerate(tubes) if t is o), None)
                    add(s, o, f"{d.title.split(':')[0].split(' с хомутом')[0]}: проходит сквозь {o.name if k is not None else 'дверной проём' if o is door else low(o.name)}".replace("сквозь труба", "сквозь трубу"), [a for a in (pipes[k][5] if k is not None else [o.own])])
    return out


__all__ = ["Body", "Clash", "Obstacles", "SUPPORTS", "door_body", "envelope", "find", "hit", "unit_bodies"]
