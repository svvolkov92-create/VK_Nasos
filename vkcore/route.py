"""Прокладка труб между агрегатами: прямыми углами, мимо всего, что стоит в помещении.

Сначала пробуются простые трассы — под потолком или низом, если рядом. Не прошла ни одна — ищется обход по сетке. Если линии мешают друг
другу, та, которой не хватило места, прокладывается раньше остальных.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from heapq import heappop, heappush
from itertools import count
from typing import TYPE_CHECKING, Any

from . import piping
from .clash import FIT, TOUCH, Body, along, door_body, envelope, hit, unit_bodies
from .piping import LOW, P3, Node, Tree, tidy, way

if TYPE_CHECKING:
    from .room import Opening, Plan

HEAD = 1.9                                 # ниже труба поперёк помещения мешает ходить
NEAR = 2.0                                 # до этого расстояния трубу можно вести низом
MARGINS = (0.04, 0.003)                    # просвет между телами: желаемый и крайний
LANE = 0.5                                 # ниже на ряд — только если это экономит больше: у головы трубам не место
OPEN = 12.0                                # метр трубы поперёк прохода «стоит» столько: перешагивать её при обслуживании нельзя
SIDE = 0.15                                # ближе к стене или агрегату труба прохода не занимает
BEND = 0.35                                # поворот «стоит» столько метров трубы
TRIES = 4                                  # сколько раз менять порядок прокладки
CELLS = 12000                              # предел поиска обхода
QUICK = 1000                               # то же, пока агрегат тащат мышью
Way = tuple[int, int, int]


@dataclass
class Job:
    """Одна линия: откуда растёт, куда идёт."""
    k: int
    root: str
    sysm: str
    r: float                               # радиус с учётом фитингов
    goals: list[tuple[P3, P3 | None, float | None]]         # точка, точка в стене, высота вывода, если она свободна
    arm: Way | None                        # куда внутрь агрегата смотрит конечный патрубок
    lane: int                              # номер желаемой высоты под потолком
    place: list[tuple[str, float]] = field(default_factory=list)          # места вывода по порядку goals


class Router:
    def __init__(self, pl: Plan, rad: Callable[[float], float], end: Callable[[str], P3 | None], arm: Callable[[str], Way | None]):
        self.pl, self.rad, self.end, self.arm = pl, rad, end, arm
        self.units = [(envelope(u), unit_bodies(u)) for u in pl.units if u.placed]
        self.door = door_body(pl)
        self.ports: list[tuple[str, P3]] = [(u.key, u.world(p)) for u in pl.units if u.placed for p in u.ports.values()]
        big = max([rad(max(a.dn, a.trunk)) * FIT for a in pl.links] or [0.05])
        self.pitch = 2 * big + MARGINS[0] + 0.01
        top = pl.h - max(0.25, big + 0.1)
        self.lanes = [round(top - i * self.pitch, 3) for i in range(20) if top - i * self.pitch >= HEAD] or [round(max(top, big + 0.01), 3)]
        self.trees: dict[str, Tree] = {}
        self.laid: list[tuple[str, Body]] = []
        self.tried, self.cells = 0, CELLS

    # ---------------------------------------------------------------- свободно ли
    def clear(self, a: P3, b: P3, r: float, m: float, tree: str, joint: P3 | None = None, stub: bool = False) -> bool:
        """Проходит ли кусок a–b. joint — точка врезки: труба, которой она принадлежит, не мешает. stub — кусок уходит в стену."""
        pl = self.pl
        for k, lim in enumerate((pl.l, pl.w, pl.h)):
            lo, hi = (a[k], b[k]) if a[k] < b[k] else (b[k], a[k])
            if (lo < min(r, self.low[k]) - TOUCH or hi > lim - min(r, self.high[k]) + TOUCH) and not (stub and k < 2):
                return False
        t = Body("", "", a, b, r)
        x0, y0, z0, x1, y1, z1 = t.box
        x0, y0, z0, x1, y1, z1 = x0 - m, y0 - m, z0 - m, x1 + m, y1 + m, z1 + m
        if hit(t, self.door, m):
            return False
        for e, solids in self.units:
            c = e.box
            if x0 >= c[3] or c[0] >= x1 or y0 >= c[4] or c[1] >= y1 or z0 >= c[5] or c[2] >= z1:          # далеко: точная проверка не нужна, а таких большинство
                continue
            if hit(t, e, m):                                 # у самого патрубка тело агрегата соединено с трубой, а не мешает ей
                mine = [Body("", "", q, q, r) for k, q in self.ports if k == e.own and any(abs(q[0] - p[0]) + abs(q[1] - p[1]) + abs(q[2] - p[2]) < 0.005 for p in (a, b))]
                gap = -TOUCH if mine else m
                if any(hit(t, s, gap) and not any(hit(n, s, 0.0) for n in mine) for s in solids):
                    return False
        for own, s in self.laid:
            c = s.box
            if x0 >= c[3] or c[0] >= x1 or y0 >= c[4] or c[1] >= y1 or z0 >= c[5] or c[2] >= z1:
                continue
            if own == tree and joint and touches(joint, s):
                if along(t, s):
                    return False
            elif hit(t, s, m):
                return False
        return True

    def good(self, pts: list[P3], r: float, m: float, tree: str, arms: tuple[list[Way], Way | None], wall: P3 | None, first: P3 | None) -> bool:
        self.tried += 1
        if len(pts) < 2:
            return False
        if way(pts[0], pts[1]) in arms[0]:                   # назад внутрь агрегата или поверх трубы, в которую врезались
            return False
        own = [Body("", "", a, b, r) for a, b in zip(pts, pts[1:], strict=False)]
        if any(hit(a, b, 0.0) for i, a in enumerate(own) for b in own[i + 2:]):          # колено вплотную к колену
            return False
        end = len(pts) - (2 if wall else 1)
        if not wall and arms[1] and way(pts[-1], pts[-2]) == arms[1]:
            return False
        for i, (a, b) in enumerate(zip(pts, pts[1:], strict=False)):
            if not self.clear(a, b, r, m, tree, first if i == 0 else None, i >= end):
                return False
        return True

    # ---------------------------------------------------------------- простые трассы
    def taps(self, t: Tree, b: P3) -> list[tuple[int, P3]]:
        """Откуда можно начать: ближайшие места готовой сети. (кусок, точка)."""
        if len(t.nodes) == 1:
            return [(0, t.nodes[0].p)]
        got: dict[P3, tuple[float, int]] = {}
        for i, n in enumerate(t.nodes):
            if n.up < 0:
                continue
            a, c = t.nodes[n.up].p, n.p
            if abs(a[2] - c[2]) > 0.01 or self.outside(a) or self.outside(c):        # в стояк и в гильзу не врезаемся
                continue
            p: P3 = (min(max(b[0], min(a[0], c[0])), max(a[0], c[0])), min(max(b[1], min(a[1], c[1])), max(a[1], c[1])), a[2])
            for q in (a, c):
                if abs(q[0] - p[0]) + abs(q[1] - p[1]) < 0.2:
                    p = q
            got.setdefault(p, (abs(p[0] - b[0]) + abs(p[1] - b[1]) + 0.3 * abs(p[2] - b[2]), i))
        if not got:
            i = 1 if self.outside(t.nodes[0].p) else 0
            return [(i, t.nodes[i].p)]
        return [(i, p) for p, (_, i) in sorted(got.items(), key=lambda v: v[1])[:5]]

    def outside(self, p: P3) -> bool:
        return min(p[0], p[1], self.pl.l - p[0], self.pl.w - p[1]) < 0.002

    def simple(self, t: Tree, j: Job, g: int) -> Iterator[tuple[float, int, P3, list[P3]]]:
        b, wall, free = j.goals[g]
        lanes = sorted(self.lanes, key=lambda z: abs(self.lanes.index(z) - j.lane % len(self.lanes)))
        for at, a in self.taps(t, b):
            far = abs(a[0] - b[0]) + abs(a[1] - b[1])
            zs = [(z, LANE * i) for i, z in enumerate(lanes)]
            if far < NEAR and max(a[2], b[2]) < LOW:
                zs += [(a[2], -1.5), (b[2], -1.5)]
            elif a[2] >= HEAD:
                zs.append((a[2], 0.0))
            for z, extra in zs:
                e = (b[0], b[1], z) if free is not None and z >= HEAD else b
                w = (wall[0], wall[1], e[2]) if wall else None
                for c in dict.fromkeys(((b[0], a[1]), (a[0], b[1]))):
                    pts = tidy([a, (a[0], a[1], z), (*c, z), (b[0], b[1], z), e, *([w] if w else [])])
                    yield cost(pts, j.r) + extra + 0.6 * g + OPEN * self.across(pts), at, a, pts

    def across(self, pts: list[P3]) -> float:
        """Сколько метров трубы лежит ниже головы посреди прохода: не у стены и не вплотную к агрегату."""
        out = 0.0
        for a, b in zip(pts, pts[1:], strict=False):
            ln = abs(a[0] - b[0]) + abs(a[1] - b[1])
            if a[2] >= HEAD or ln < 0.05:
                continue
            n = max(int(ln / 0.1), 1)
            for i in range(n):
                x, y = (a[k] + (b[k] - a[k]) * (i + 0.5) / n for k in (0, 1))
                if min(x, y, self.pl.l - x, self.pl.w - y) > SIDE and not any(e.box[0] - SIDE < x < e.box[3] + SIDE and e.box[1] - SIDE < y < e.box[4] + SIDE for e, _ in self.units):
                    out += ln / n
        return out

    def direct(self, t: Tree, j: Job, m: float) -> tuple[int, P3, list[P3], int] | None:
        """Лучшая из простых трасс, которая ничего не задевает."""
        every = sorted(((s, g, at, a, pts) for g in range(len(j.goals)) for s, at, a, pts in self.simple(t, j, g)), key=lambda v: v[0])
        done: set[tuple[P3, ...]] = set()
        for _, g, at, a, pts in every:
            if tuple(pts) in done:
                continue
            done.add(tuple(pts))
            if self.good(pts, j.r, m, j.root, (self.busy(t, at, a), j.arm), j.goals[g][1], a):
                return at, a, pts, g
        return None

    def busy(self, t: Tree, at: int, p: P3) -> list[Way]:
        """Стороны, в которые из этой точки уже идёт труба или стоит агрегат."""
        out: list[Way] = []
        for n in t.nodes:
            if n.up < 0:
                if n.p == p and n.arm:
                    out.append(n.arm)
                continue
            a, c = t.nodes[n.up].p, n.p
            if touches(p, Body("", "", a, c)):
                out += [way(p, q) for q in (a, c) if q != p]
        return out

    # ---------------------------------------------------------------- обход по сетке
    def around(self, t: Tree, j: Job, m: float, g: int) -> tuple[int, P3, list[P3], int] | None:
        """Кратчайший обход (A*) по линиям сетки: оси патрубков, высоты под потолком и края препятствий."""
        b, wall, free = j.goals[g]
        r, pl, gap = j.r, self.pl, j.r + m + 0.002
        starts = self.taps(t, b)
        ax: list[set[float]] = [{b[k]} | {a[k] for _, a in starts} for k in (0, 1)]
        zs = {b[2], *self.lanes} | {a[2] for _, a in starts}
        for e, _ in self.units:
            for k in (0, 1):
                ax[k] |= {e.box[k] - gap, e.box[k + 3] + gap}
            zs.add(e.box[5] + gap)
        for k in (0, 1):
            ax[k] |= {self.door.box[k] - gap, self.door.box[k + 3] + gap, gap}
        ax[0].add(pl.l - gap)
        ax[1].add(pl.w - gap)
        for _, s in self.laid:
            for k in (0, 1):
                if s.hi[k] - s.lo[k] < 0.01:
                    ax[k] |= {s.lo[k] - s.r - gap, s.hi[k] + s.r + gap}
            if s.hi[2] - s.lo[2] < 0.01:
                zs |= {s.lo[2] - s.r - gap, s.lo[2] + s.r + gap}
        size = (pl.l, pl.w, pl.h)
        grid = [thin(v, {b[k]} | {a[k] for _, a in starts}, r, size[k]) for k, v in enumerate((*ax, zs))]
        pos = [{v: i for i, v in enumerate(a)} for a in grid]
        goal = tuple(pos[k][round(b[k], 3)] for k in range(3))
        heap: list[tuple[float, int, float, float, Any]] = []            # оценка, номер, цена, длина прямого куска, (узел, направление, хватает ли его на поворот)
        best: dict[Any, float] = {}
        back: dict[Any, Any] = {}
        root: dict[Any, tuple[int, P3]] = {}
        seq = count()
        block: dict[tuple[int, P3], list[Way]] = {}
        for at, a in starts:
            s = tuple(pos[k][round(a[k], 3)] for k in range(3))
            block[at, a] = self.busy(t, at, a)
            key: Any = (s, (0, 0, 0), True)
            best[key], root[key] = 0.0, (at, a)
            heappush(heap, (0.0, next(seq), 0.0, 0.0, key))
        seen: dict[Any, bool] = {}
        left = [[abs(v - b[k]) for v in grid[k]] for k in range(3)]
        turns = [[BEND if v > 0.002 else 0.0 for v in a] for a in left]
        sides: list[tuple[int, int, Way]] = [(k, d, tuple(d if x == k else 0 for x in range(3))) for k in range(3) for d in (-1, 1)]      # type: ignore[misc]
        sizes = [len(a) for a in grid]
        steps = 0
        while heap:
            _, _, c, run, key = heappop(heap)
            s, w, turn = key
            if c > best.get(key, 1e9) + 1e-9:
                continue
            if s == goal and (turn or not (wall or j.arm)):
                pts = [tuple(grid[k][s[k]] for k in range(3))]
                while key in back:
                    key = back[key]
                    pts.append(tuple(grid[k][key[0][k]] for k in range(3)))
                at, a = root[key]
                line = tidy([a, *reversed(pts[:-1]), *([wall] if wall else [])])      # type: ignore[list-item]
                return (at, a, line, g) if self.good(line, r, m, j.root, (block[at, a], j.arm), wall, a) else None
            steps += 1
            if steps > self.cells:
                return None
            p: P3 = (grid[0][s[0]], grid[1][s[1]], grid[2][s[2]])
            first, no = w == (0, 0, 0), (-w[0], -w[1], -w[2])
            for k, d, v in sides:
                i = s[k] + d
                if not 0 <= i < sizes[k] or not turn and v != w or v == no:
                    continue
                if first and v in block[root[key]]:
                    continue
                n = (i, s[1], s[2]) if k == 0 else (s[0], i, s[2]) if k == 1 else (s[0], s[1], i)
                if n == goal and j.arm and j.arm == (-v[0], -v[1], -v[2]):
                    continue
                ln = abs(p[k] - grid[k][i])
                z = grid[2][n[2]]
                nc = c + ln * (3.0 if k < 2 and z < HEAD else 1.0 + 0.2 * (self.lanes[0] - z) if k < 2 and z < self.lanes[0] else 1.0) + (0.0 if first or v == w else BEND)
                long = (run if v == w else 0.0) + ln
                nk: Any = (n, v, long > 2 * r + 0.004)
                if nc >= best.get(nk, 1e9) - 1e-9:           # сначала дешёвое сравнение, потом проверка места
                    continue
                ek: Any = (s, n, first) if d > 0 else (n, s, first)
                ok = seen.get(ek)
                if ok is None:
                    ok = seen[ek] = self.clear(p, (grid[0][n[0]], grid[1][n[1]], grid[2][n[2]]), r, m, j.root, root[key][1] if first else None)
                if ok:
                    best[nk], back[nk] = nc, key
                    h = left[0][n[0]] + left[1][n[1]] + left[2][n[2]] + turns[0][n[0]] + turns[1][n[1]] + turns[2][n[2]] - BEND
                    heappush(heap, (nc + max(h, 0.0), next(seq), nc, long, nk))
        return None

    # ---------------------------------------------------------------- все линии
    def jobs(self, options: Callable[[Opening], list[tuple[str, float]]]) -> list[Job]:
        pl, out, order = self.pl, [], []
        for k, ln in enumerate(pl.links):
            turn = ln.b == "node.in"                         # вводы сходятся к узлу учёта: дерево растёт от него
            a, b = (ln.b, ln.a) if turn else (ln.a, ln.b)
            if self.end(a) is None or self.end(b) is None:
                continue
            tag = "ввод" if turn else ln.sysm
            if tag not in order:
                order.append(tag)
            r = self.rad(max(ln.dn, ln.trunk)) * FIT
            o = pl.opening(b)
            if o:
                p0 = self.end(a)
                assert p0 is not None
                deep = {"S": p0[1], "N": pl.w - p0[1], "W": p0[0], "E": pl.l - p0[0]}
                places = options(o) if o.out and not o.manual else [(o.wall, o.at)]
                goals = []
                for w, at in places:                         # перед стеной — прямой кусок; патрубок у самой стены — ведём от него
                    d = max(deep[w], r + 0.003) if deep[w] < 0.15 + 4 * r else 0.15 + r
                    p = {"S": (at, 0.0), "N": (at, pl.w), "W": (0.0, at), "E": (pl.l, at)}[w]
                    q = {"S": (at, d), "N": (at, pl.w - d), "W": (d, at), "E": (pl.l - d, at)}[w]
                    goals.append((rnd((*q, o.z)), rnd((*p, o.z)), 0.0 if o.out and not o.manual else None))
                out.append(Job(k, a, ln.sysm, r, goals, None, order.index(tag), places))
            else:
                p = self.end(b)
                assert p is not None
                out.append(Job(k, a, ln.sysm, r, [(rnd(p), None, None)], self.arm(b), order.index(tag)))
        return sorted(out, key=lambda j: pl.links[j.k].b.startswith("tank:"))          # тонкая труба к баку обойдёт и так: главные — раньше

    def open(self, p: P3, j: Job, m: float, wall: P3 | None = None) -> bool:
        """Из точки есть куда идти."""
        if wall and not self.clear(p, wall, j.r, m, j.root, None, True):
            return False
        return any(self.clear(p, (p[0] + d[0] * 0.1, p[1] + d[1] * 0.1, p[2] + d[2] * 0.1), j.r, m, j.root, p) for d in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1)))

    def reset(self) -> None:
        self.trees, self.laid = {}, []
        self.low = [min([p[k] for _, p in self.ports] or [1.0]) for k in range(3)]
        self.high = [min([s - p[k] for _, p in self.ports] or [1.0]) for k, s in enumerate((self.pl.l, self.pl.w, self.pl.h))]

    def put(self, j: Job, margin: bool = True) -> tuple[list[P3], int, bool]:
        """Прокладывает линию. Возвращает трассу, номер места вывода и прошла ли она чисто."""
        t = self.trees.get(j.root)
        if t is None:
            p = self.end(j.root)
            assert p is not None
            t = self.trees[j.root] = Tree(j.root, j.sysm, [Node(rnd(p), arm=self.arm(j.root))])
            o = self.pl.opening(j.root)
            if o:                                            # узел учёта в другом месте: труба входит через стену, ветвиться в самой стене ей негде
                own = [a for a in self.pl.links if a.a == j.root]
                deep = 0.15 + max(self.rad(max(a.dn, a.trunk)) for a in own) * FIT
                far = [{"S": q[1], "N": self.pl.w - q[1], "W": q[0], "E": self.pl.l - q[0]}[o.wall] for a in own if (q := self.end(a.b))]
                t.nodes.append(Node(rnd(self.pl.point(o, min((v for v in far if deep - 0.03 <= v <= deep + 0.2), default=deep))), 0))          # на одной оси с патрубком: без колена в пару сантиметров
        got = None
        for m in MARGINS:
            got = self.direct(t, j, m)
            if got is None and self.open(t.nodes[0].p, j, m):          # патрубок заставлен — искать обход незачем
                for g in [g for g, (b, wall, _) in enumerate(j.goals) if self.open(b, j, m, wall)][:2]:
                    got = got or self.around(t, j, m, g)
            if got:
                break
        ok = got is not None
        if got is None:                                      # места нет: короткая трасса, а пересечение покажет проверка
            _, at, a, pts = min(self.simple(t, j, 0), key=lambda v: v[0])
            got = at, a, pts, 0
        at, a, pts, g = got
        piping.lay(t, j.k, at, pts, j.arm)
        self.laid = [v for v in self.laid if v[0] != j.root]
        for n in t.nodes:
            if n.up >= 0:
                self.laid.append((j.root, Body(j.root, "", t.nodes[n.up].p, n.p, max(self.rad(max(self.pl.links[k].dn, self.pl.links[k].trunk if len(n.links) > 1 else 0.0)) for k in n.links) * FIT)))
        return pts, g, ok

    def run(self, options: Callable[[Opening], list[tuple[str, float]]], tries: int = TRIES) -> tuple[dict[str, Tree], dict[int, tuple[Job, list[P3], int]]]:
        jobs = self.jobs(options)
        best = None
        for _ in range(tries):
            self.reset()
            got: dict[int, tuple[Job, list[P3], int]] = {}
            taken: list[tuple[str, float]] = [(o.wall, o.at) for o in self.pl.openings if o.manual or not o.out]
            lost: list[Job] = []
            for j in jobs:
                every = j.goals, j.place
                keep = [i for i, (w, at) in enumerate(j.place) if j.goals[i][2] is None or all(w != v or abs(at - u) >= 0.3 - 1e-6 for v, u in taken)]
                if j.place and keep:
                    j.goals, j.place = [every[0][i] for i in keep[:8]], [every[1][i] for i in keep[:8]]
                pts, g, ok = self.put(j)
                if j.place:
                    taken.append(j.place[g])
                got[j.k] = (Job(j.k, j.root, j.sysm, j.r, j.goals, j.arm, j.lane, j.place), pts, g)
                j.goals, j.place = every
                if not ok:
                    lost.append(j)
            if best is None or len(lost) < best[0]:
                best = len(lost), self.trees, got
            if not lost:
                break
            jobs = [*lost, *(j for j in jobs if j not in lost)]
        assert best is not None
        return best[1], best[2]


def rnd(p: P3) -> P3:
    return round(p[0], 3), round(p[1], 3), round(p[2], 3)


def thin(vs: set[float], must: set[float], r: float, lim: float) -> list[float]:
    """Линии сетки: внутри помещения и не чаще чем через сантиметр."""
    keep = sorted({round(v, 3) for v in must})
    for v in sorted(vs):
        v = round(v, 3)
        if r <= v <= lim - r and all(abs(v - k) >= 0.01 for k in keep):
            keep.append(v)
    return sorted(set(keep))


def touches(p: P3, s: Body) -> bool:
    return all(s.lo[k] - 0.003 <= p[k] <= s.hi[k] + 0.003 for k in range(3))


def cost(pts: list[P3], r: float) -> float:
    """Длина с надбавкой за повороты и за куски короче двух фитингов: такой отвод не сварить."""
    ls = [sum(abs(x - y) for x, y in zip(a, b, strict=True)) for a, b in zip(pts, pts[1:], strict=False)]
    return sum(ls) + BEND * (len(pts) - 2) + sum(1.5 for v in ls[1:-1] if v < 2.2 * r)


__all__ = ["Router"]
