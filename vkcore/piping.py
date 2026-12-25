"""Обвязка помещения: сеть труб между агрегатами, фитинги, крепления, рамы, гильзы — и потери напора по этой же сети.

Сеть — деревья от патрубков: следующая линия врезается в ближайшее место уже проложенной. По дереву видно, где тройник, где отвод,
какой расход и диаметр у каждого куска, поэтому спецификация, модель и гидравлика берутся из одного места.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, field
from math import ceil
from typing import TYPE_CHECKING, Any

from . import hydraulics as HY
from .clash import Body, Obstacles
from .insert import BOLTS
from .norms import interp
from .units import M_PER_MPA, fmt

if TYPE_CHECKING:
    from .room import Plan, Unit

P3 = tuple[float, float, float]
Rect = tuple[float, float, float, float]
FLANGED = 65                               # с этого DN соединения фланцевые, меньше — резьбовые
LOW = 1.6                                  # ниже этой высоты трубу ведут у пола, выше — под потолком
CHANNEL, ANGLE = 7.05, 3.77                # масса 1 м: швеллер 8П (ГОСТ 8240-97), уголок 50×50×5 (ГОСТ 8509-93)
WALL = 0.25
ORDER = ("pipe", "elbow", "tee", "reducer", "flange", "kit", "union", "sleeve", "hanger", "bracket", "stand", "clip", "frame", "anchor", "insul")


@dataclass
class Node:
    p: P3
    up: int = -1                           # откуда приходит труба; −1 — начало дерева
    links: set[int] = field(default_factory=set)      # линии, которые идут через кусок up → этот узел
    arm: tuple[int, int, int] | None = None                # куда от узла смотрит патрубок агрегата


@dataclass
class Tree:
    root: str                              # патрубок, от которого расходятся линии
    sysm: str
    nodes: list[Node] = field(default_factory=list)
    ends: dict[int, int] = field(default_factory=dict)                    # линия → узел, где она кончается


@dataclass
class Item:
    """Строка материалов."""
    kind: str
    name: str
    doc: str = ""
    qty: float = 1.0
    unit: str = "шт."
    mass: float | None = None              # единицы, кг
    note: str = ""


@dataclass
class Part:
    """Деталь на своём месте: для модели и подсказки."""
    kind: str
    title: str
    solids: list[tuple[P3, P3, float, str]]


@dataclass
class Loss:
    """Потери одной линии: из чего сложились и сколько приходится на всасывающую сторону."""
    parts: list[tuple[str, float]] = field(default_factory=list)
    suction: float = 0.0

    @property
    def total(self) -> float:
        return sum(v for _, v in self.parts)

    @property
    def used(self) -> float:
        """То, что идёт в расчёт."""
        return up(self.total)


def up(v: float) -> float:
    """Потери в запас: вверх до 0,1 м. Заодно расчёт не дрожит от сантиметров на плане."""
    return ceil(v * 10 - 1e-6) / 10


# ------------------------------------------------------------------------------ прокладка
def tidy(pts: list[P3]) -> list[P3]:
    """Без нулевых кусков и лишних точек на прямой."""
    out: list[P3] = []
    for p in pts:
        p = (round(p[0], 3), round(p[1], 3), round(p[2], 3))
        if out and sum(abs(a - b) for a, b in zip(p, out[-1], strict=True)) < 0.004:
            continue
        if len(out) > 1 and way(out[-2], out[-1]) == way(out[-1], p):
            out.pop()
        out.append(p)
    return out


def way(a: P3, b: P3) -> tuple[int, int, int]:
    return tuple((d > 0.002) - (d < -0.002) for d in (b[0] - a[0], b[1] - a[1], b[2] - a[2]))      # type: ignore[return-value]


def lay(t: Tree, k: int, i: int, pts: list[P3], arm: tuple[int, int, int] | None = None) -> None:
    """Добавляет линию k трассой pts. i — кусок сети (узел, которым он кончается), на котором лежит начало трассы."""
    n, p = t.nodes[i], pts[0]
    if p == n.p:
        at = i
    elif n.up >= 0 and p == t.nodes[n.up].p:
        at = n.up
    else:                                                    # врезка посередине: кусок делится
        t.nodes.append(Node(p, n.up, set(n.links)))
        n.up = at = len(t.nodes) - 1
    for p in pts[1:]:
        t.nodes.append(Node(p, at))
        at = len(t.nodes) - 1
    t.nodes[at].arm = arm or t.nodes[at].arm
    t.ends[k] = at
    while at >= 0:
        t.nodes[at].links.add(k)
        at = t.nodes[at].up


# ------------------------------------------------------------------------------ диаметры и расходы
def dn_of(pl: Plan, n: Node) -> float:
    """Общий кусок нескольких линий — по диаметру магистрали, свой — по диаметру линии."""
    ls = [pl.links[k] for k in n.links]
    return max([a.dn for a in ls] + ([a.trunk for a in ls] if len(ls) > 1 else []))


def flow_of(pl: Plan, n: Node, fire: bool) -> float:
    return sum((pl.links[k].qf if fire else pl.links[k].q) for k in n.links)


# ------------------------------------------------------------------------------ названия
def names(mat: str, kind: str, dn: float, d2: float = 0.0) -> tuple[str, str]:
    """Наименование и документ фитинга для материала труб."""
    a, b = fmt(dn, 0), fmt(d2, 0)
    size = f"DN {a}" + (f"×{b}" if d2 and d2 != dn else "")
    thread = mat == "Сталь оцинкованная" and dn <= 50
    if thread:
        return {"elbow": (f"Угольник 90° {size}, оцинкованный", "ГОСТ 8946-75"), "tee": (f"Тройник {size}, оцинкованный", "ГОСТ 8949-75" if d2 and d2 != dn else "ГОСТ 8948-75"), "reducer": (f"Муфта переходная {size}, оцинкованная", "ГОСТ 8957-75")}[kind]
    if mat.startswith("Сталь") and mat != "Сталь нержавеющая":
        z = ", оцинкованный" if mat == "Сталь оцинкованная" else ""
        return {"elbow": (f"Отвод 90° {size}{z}", "ГОСТ 17375-2001"), "tee": (f"Тройник {size}{z}", "ГОСТ 17376-2001"), "reducer": (f"Переход {size}{z}", "ГОСТ 17378-2001")}[kind]
    more, doc = {"Сталь нержавеющая": ("пресс, нержавеющая сталь", ""), "Полипропилен PP-R SDR6": ("PP-R", "ГОСТ 32415-2013")}.get(mat, ("ПЭ100", ""))
    return {"elbow": f"Угольник 90° {size}, {more}", "tee": f"Тройник {size}, {more}", "reducer": f"Муфта переходная {size}, {more}"}[kind], doc


def rod(dn: float) -> str:
    return "М8" if dn <= 50 else "М10" if dn <= 100 else "М12"


def joints(row: list[tuple[str, float]]) -> list[Item]:
    """Соединения ряда арматуры: вид присоединения и DN подряд, «pipe» — труба. Между разными DN — кусок трубы."""
    seq: list[tuple[str, float]] = [("pipe", 0.0)]
    for t in [*row, ("pipe", 0.0)]:
        if t[0] != "pipe" != seq[-1][0] and t[1] != seq[-1][1]:
            seq.append(("pipe", 0.0))
        seq.append(t)
    out: list[Item] = []
    for (a, da), (b, db) in zip(seq, seq[1:], strict=False):
        if "pipe" == a == b:
            continue
        dn = da or db
        n, m = BOLTS[min(BOLTS, key=lambda a: abs(a - dn))]
        kit = Item("kit", f"Комплект крепежа фланцевого соединения DN {fmt(dn, 0)}: болты М{m}, {n} шт., гайки, шайбы, прокладка", "ГОСТ 33259-2015")
        fl = {a, b} & {"flange", "wafer"}
        if fl:
            if not {a, b} <= {"flange", "wafer"} or a == b == "wafer":      # к трубе или резьбе нужен ответный фланец
                out.append(Item("flange", f"Фланец DN {fmt(dn, 0)}", "ГОСТ 33259-2015"))
            if b != "wafer" or a not in ("pipe", "thread"):                   # межфланцевую арматуру стягивает один комплект
                out.append(kit)
        elif a == "thread" and b == "pipe":
            out.append(Item("union", f"Соединение резьбовое разъёмное DN {fmt(dn, 0)}"))
        elif a == b == "thread":
            out.append(Item("union", f"Ниппель DN {fmt(dn, 0)}"))
    return out


# ------------------------------------------------------------------------------ детали сети
class Fitter:
    """Обходит сеть и собирает детали: что стоит, где и сколько."""

    def __init__(self, pl: Plan, mat: str, pipes: list[HY.Pipe], titles: dict[float, str], norms: Any, insul: bool):
        self.pl, self.mat, self.insul = pl, mat, insul
        self.titles = titles
        self.by_dn: dict[float, HY.Pipe] = {}
        for a in pipes:
            self.by_dn.setdefault(a.dn, a)
        self.n = {k: a["value"] for k, a in norms.data.items() if k.startswith(("hang_", "zeta_"))}
        self.items: list[Item] = []
        self.parts: list[Part] = []
        self.length: Counter[float] = Counter()              # DN → метры трубы
        self.rods: Counter[str] = Counter()
        self.tubes: list[tuple[Any, ...]] = []               # все трубы помещения: крепления их обходят
        self.room: Obstacles | None = None

    def pipe(self, dn: float) -> HY.Pipe | None:
        return self.by_dn.get(dn) or (self.by_dn[min(self.by_dn, key=lambda a: abs(a - dn))] if self.by_dn else None)

    def rad(self, dn: float) -> float:
        p = self.pipe(dn)
        return p.d_out / 2 if p else dn / 2000 + 0.004

    def add(self, kind: str, name: str, doc: str = "", qty: float = 1.0, unit: str = "шт.", mass: float | None = None, note: str = "") -> None:
        self.items.append(Item(kind, name, doc, qty, unit, mass, note))

    def fit(self, kind: str, p: P3, arms: list[tuple[tuple[int, int, int], float]], dn: float, d2: float = 0.0) -> None:
        name, doc = names(self.mat, kind, dn, d2)
        self.add(kind, name, doc)
        solids = []
        for w, d in arms:
            r = self.rad(d)
            k = 1.6 * r + 0.015
            solids.append((p, (p[0] + w[0] * k, p[1] + w[1] * k, p[2] + w[2] * k), r * 1.22, "fitting"))
        self.parts.append(Part(kind, name, solids))

    # ---------------------------------------------------------------- сеть
    def tree(self, t: Tree) -> None:
        kids: dict[int, list[int]] = {}
        for i, n in enumerate(t.nodes):
            if n.up >= 0:
                kids.setdefault(n.up, []).append(i)
                self.length[dn_of(self.pl, n)] += sum(abs(a - b) for a, b in zip(n.p, t.nodes[n.up].p, strict=True))
        for i, n in enumerate(t.nodes):
            arms = [(way(n.p, t.nodes[k].p), dn_of(self.pl, t.nodes[k])) for k in kids.get(i, [])]
            if n.up >= 0:
                arms.insert(0, (way(n.p, t.nodes[n.up].p), dn_of(self.pl, n)))
            if n.arm and arms:
                arms.append((n.arm, max(d for _, d in arms)))
            self.joint(n.p, arms)
        for run in self.runs(t, kids):
            self.hang(*run)

    def joint(self, p: P3, arms: list[tuple[tuple[int, int, int], float]]) -> None:
        if len(arms) < 2:
            return
        dns = sorted((d for _, d in arms), reverse=True)
        if len(arms) == 2:
            (a, da), (b, db) = arms
            if a != (-b[0], -b[1], -b[2]):
                self.fit("elbow", p, arms, max(da, db))
            if da != db:
                self.fit("reducer", p, arms, max(da, db), min(da, db))
            return
        for k in range(len(arms) - 2):                       # крест — два тройника рядом
            self.fit("tee", p, arms, dns[0], dns[min(2 + k, len(dns) - 1)])
        if dns[1] < dns[0]:                                  # у тройника проход одного диаметра: дальше труба меньше
            self.fit("reducer", p, [], dns[0], dns[1])

    def runs(self, t: Tree, kids: dict[int, list[int]]) -> list[tuple[P3, P3, float]]:
        """Прямые участки целиком: тройник на них опору не добавляет."""
        out, seen = [], set()
        for i, n in enumerate(t.nodes):
            if n.up < 0 or i in seen:
                continue
            w = way(t.nodes[n.up].p, n.p)
            if t.nodes[n.up].up >= 0 and way(t.nodes[t.nodes[n.up].up].p, t.nodes[n.up].p) == w:
                continue                                     # продолжение: начало участка раньше
            end, dn = i, dn_of(self.pl, n)
            seen.add(i)
            while nxt := next((k for k in kids.get(end, []) if way(t.nodes[end].p, t.nodes[k].p) == w), None):
                end = nxt
                seen.add(end)
            out.append((t.nodes[n.up].p, t.nodes[end].p, dn))
        return out

    def step(self, dn: float) -> float:
        """Шаг опор."""
        p = self.pipe(dn)
        if p and p.method == "polymer":
            tb = self.n["hang_plastic"]
            return next((v for d, v in reversed(tb) if d <= p.d_out * 1000 + 0.1), tb[0][1])
        return next((b if self.insul else a for d, a, b in self.n["hang_steel"] if d >= dn), self.n["hang_steel"][-1][2 if self.insul else 1])

    def hang(self, a: P3, b: P3, dn: float) -> None:
        ln = sum(abs(x - y) for x, y in zip(a, b, strict=True))
        up = abs(a[2] - b[2]) > 0.01
        if ln < (self.n["hang_riser"] if up else 0.5):
            return
        n = ceil(ln / (self.n["hang_riser"] if up else self.step(dn)) - 1e-6)
        for i in range(n):
            tries = self.places(a, b, dn, (i + 0.5) / n, 0.45 / n)
            first = next(tries)
            self.support(*next((v for v in (first, *tries) if self.free(v[2])), first), dn)

    def places(self, a: P3, b: P3, dn: float, mid: float, half: float) -> Iterator[tuple[str, str, list[tuple[P3, P3, float, str]], float]]:
        """Крепление на своём месте, а если там занято — рядом, в пределах своего шага."""
        ln = sum(abs(x - y) for x, y in zip(a, b, strict=True))
        for spare in (False, True):                          # сначала обычное крепление по всему шагу, потом запасное
            for d in range(int(ln * half / 0.05) + 1):
                for k in dict.fromkeys((mid + d * 0.05 / ln, mid - d * 0.05 / ln)):
                    x, y, z = (a[j] + (b[j] - a[j]) * k for j in range(3))
                    every = self.ways((x, y, z), way(a, b), dn, abs(a[2] - b[2]) > 0.01)
                    yield from every[1:] if spare else every[:1]

    def free(self, solids: list[tuple[P3, P3, float, str]]) -> bool:
        return self.room is None or not any(self.room.hits(Body("", "", a, b, r)) for a, b, r, _ in solids[1:])

    def ways(self, p: P3, w: tuple[int, int, int], dn: float, up: bool) -> list[tuple[str, str, list[tuple[P3, P3, float, str]], float]]:
        """Чем можно закрепить трубу в этой точке, от обычного способа к запасному: вид, название, тела, длина шпильки."""
        pl, r, s, c = self.pl, self.rad(dn), fmt(dn, 0), 0.02
        x, y, z = p
        ring = ((x - w[0] * c, y - w[1] * c, z - w[2] * c), (x + w[0] * c, y + w[1] * c, z + w[2] * c), r + 0.008, "hanger")
        wall = min(((x, (-1, 0)), (pl.l - x, (1, 0)), (y, (0, -1)), (pl.w - y, (0, 1))), key=lambda t: t[0])
        arm = (p, (x + wall[1][0] * wall[0], y + wall[1][1] * wall[0], z), 0.012, "hanger")
        if up:
            near = [("clip", f"Хомут для стояка DN {s} на кронштейне к стене", [ring, arm], 0.0)] if wall[0] < 0.6 else []
            return [*near, ("clip", f"Хомут для стояка DN {s} на стойке", [ring], 0.0)]
        hang = ("hanger", f"Подвес DN {s}: хомут, шпилька {rod(dn)}", [ring, (p, (x, y, pl.h), 0.007, "hanger")], pl.h - z)
        hold = ("bracket", f"Кронштейн настенный с хомутом DN {s}", [ring, arm], 0.0)
        stand = ("stand", f"Опора напольная с хомутом DN {s}", [ring, ((x, y, 0.0), p, 0.018, "hanger")], z)
        side = [hold] if wall[0] < 0.4 else []
        past = []                                            # прямо над трубой идёт другая: шпильку выносят вбок на траверсе
        for d in (0.12 + r, -0.12 - r, 0.25 + r, -0.25 - r):
            q = (x, y + d, z) if w[0] else (x + d, y, z)
            if 0.02 < q[0] < pl.l - 0.02 and 0.02 < q[1] < pl.w - 0.02:
                past.append(("hanger", f"Подвес DN {s} на траверсе: хомут, шпилька {rod(dn)}", [ring, (p, q, 0.012, "hanger"), (q, (q[0], q[1], pl.h), 0.007, "hanger")], pl.h - z))
        return [hang, *side, *past, stand] if z >= LOW else [*side, stand, hang, *past]

    def support(self, kind: str, name: str, solids: list[tuple[P3, P3, float, str]], long: float, dn: float) -> None:
        self.add(kind, name, note="к перекрытию" if kind == "hanger" else "")
        self.parts.append(Part(kind, name + (f", {fmt(long * 1000, 0)} мм" if long else ""), solids))
        if kind == "hanger":
            self.add("anchor", f"Анкер {rod(dn)} в перекрытие")
            self.rods[rod(dn)] += long

    # ---------------------------------------------------------------- агрегаты и стены
    def unit(self, u: Unit) -> None:
        self.items += u.items
        for dn, v in u.tubes.items():
            self.length[dn] += v

    def openings(self) -> None:
        for o in self.pl.openings:
            sl = next((a for a in sorted(self.by_dn) if self.by_dn[a].d_out > self.rad(o.dn) * 2 + 0.03), None)
            self.add("sleeve", f"Гильза для трубы DN {fmt(o.dn, 0)}" + (f", из трубы DN {fmt(sl, 0)}" if sl else ""), note=f"длина по толщине стены, на плане {fmt(WALL * 1000, 0)} мм")

    def bom(self) -> list[Item]:
        """Строки спецификации: одинаковое сложено, трубы и шпильки — в метрах."""
        got: dict[tuple[str, str, str, str], Item] = {}
        for a in self.items:
            k = (a.kind, a.name, a.doc, a.note)
            if k in got:
                got[k].qty += a.qty
            else:
                got[k] = Item(a.kind, a.name, a.doc, a.qty, a.unit, a.mass, a.note)
        rows = list(got.values())
        for dn, v in self.length.items():
            if v <= 0.005:
                continue
            p = self.pipe(dn)
            rows.append(Item("pipe", self.titles.get(dn) or p.title if p else f"Труба DN {fmt(dn, 0)}", p.doc if p else "", ceil(v * 10 - 1e-6) / 10, "м", p.m1 if p else None, f"DN {fmt(dn, 0)}"))
            if self.insul:
                rows.append(Item("insul", f"Изоляция трубная для DN {fmt(dn, 0)}", "", ceil(v * 10 - 1e-6) / 10, "м", None, "толщина по расчёту"))
        rows += [Item("anchor", f"Шпилька резьбовая {k}", "", ceil(v * 10 - 1e-6) / 10, "м") for k, v in self.rods.items()]
        return sorted(rows, key=lambda a: (ORDER.index(a.kind), -num(a.name + a.note), a.name))


def num(s: str) -> float:
    """DN из названия — для порядка строк."""
    _, _, t = s.rpartition("DN ")
    d = "".join(c for c in t.split("×")[0] if c.isdigit())
    return float(d) if d else 0.0


# ------------------------------------------------------------------------------ для проверки пересечений
def tubes(pl: Plan, rad: Any, end: Any) -> list[tuple[Any, ...]]:
    """Куски труб в том виде, в каком их проверяет clash.find()."""
    out = []
    for ti, t in enumerate(pl.trees):
        for n in t.nodes:
            if n.up < 0:
                continue
            refs = list(dict.fromkeys(r for k in sorted(n.links) for r in (pl.links[k].a, pl.links[k].b)))
            keys = [r.rpartition(".")[0] or r for r in refs]
            ports = [(k, end(pl, r)) for k, r in zip(keys, refs, strict=True) if "." in r]
            out.append((ti, t.sysm, t.nodes[n.up].p, n.p, rad(dn_of(pl, n)), list(dict.fromkeys(keys)), [a for a in ports if a[1]]))
    return out


# ------------------------------------------------------------------------------ потери
def device(e: Any, q: float, d: float, rec: dict[str, Any], z: dict[str, Any]) -> float:
    """Потери в арматуре: по Kv марки, без него — по ζ."""
    if rec.get("kv"):
        return (q * 3600 / rec["kv"]) ** 2 * M_PER_MPA / 10
    k = "zeta_check" if e.kind == "check" else "zeta_flex" if e.kind == "flex" else "zeta_filter" if e.kind == "filter" else "zeta_ball" if e.block.startswith("KRAN") else "zeta_gate" if e.block.startswith("ZADV") else "zeta_disk"
    v = HY.velocity(q, d)
    return z[k] * v * v / 19.61


def line(f: Fitter, t: Tree, k: int, fire: bool) -> float:
    """Потери от начала дерева до конца линии k: трение и местные по дороге."""
    i = t.ends[k]
    leaf = t.nodes[i]
    out, last = 0.0, ((leaf.arm, dn_of(f.pl, leaf)) if leaf.arm and leaf.links else None)
    deg = Counter(n.up for n in t.nodes)
    while i >= 0 and t.nodes[i].up >= 0:
        n, m = t.nodes[i], t.nodes[t.nodes[i].up]
        dn = dn_of(f.pl, n)
        p, q = f.pipe(dn), max(flow_of(f.pl, n, fire), 0.0)
        if p and q > 0:
            w = way(m.p, n.p)
            zeta = 0.0
            if last is not None:                             # узел, которым этот кусок кончается: поворот, проход или ответвление
                w2, dn2 = last
                if deg[i] > 1:
                    zeta += f.n["zeta_pass"] if w2 == w else f.n["zeta_branch"]
                elif w2 != w:
                    zeta += interp(f.n["zeta_elbow"], dn)
                if dn2 != dn:
                    zeta += f.n["zeta_reducer"]
            out += HY.loss(p, q, sum(abs(a - b) for a, b in zip(n.p, m.p, strict=True)), zeta)
            last = w, dn
            if m.up < 0 and m.arm:                           # выход из патрубка: прямо, с поворотом или сразу с тройником
                v = HY.velocity(q, p.d)
                out += (f.n["zeta_pass" if m.arm == (-w[0], -w[1], -w[2]) else "zeta_branch"] if deg[n.up] > 1 else 0.0 if m.arm == (-w[0], -w[1], -w[2]) else interp(f.n["zeta_elbow"], dn)) * v * v / 19.61
        i = t.nodes[i].up
    return out


def losses(pl: Plan, f: Fitter) -> dict[str, Loss]:
    """Потери по каждой линии насосов и по каждой зоне на напоре сети."""
    at = {k: t for t in pl.trees for k in t.ends}
    out: dict[str, Loss] = {}

    def part(cond: Any, fire: bool) -> float:
        return sum(line(f, at[k], k, fire) for k, a in enumerate(pl.links) if k in at and cond(a))
    tank = pl.unit("res") is not None
    for u in pl.units:
        if u.kind != "pumps" or not u.placed or not u.drop:
            continue
        lo = Loss()
        inlet = 0.0 if tank else part(lambda a: a.a == "in1", u.fire)
        main = part(lambda a, u=u: a.b == u.key + ".in", u.fire)
        away = part(lambda a, u=u: a.a == u.key + ".out" and a.b.startswith("o:"), u.fire)
        lo.parts = [p for p in (("труба от ввода до водомерного узла", inlet), ("трубы до насосов", main), ("арматура и коллектор до насоса", u.drop[0]), ("арматура и коллектор после насоса", u.drop[1]), ("труба до вывода в сеть", away)) if p[1] > 0]
        lo.suction = inlet + main + u.drop[0]
        out[u.key] = lo
    for a in pl.links:
        if a.b.startswith("net"):
            lo = Loss([p for p in (("труба от ввода до водомерного узла", part(lambda x: x.a == "in1", False)), ("труба до вывода в сеть", part(lambda x, a=a: x is a, False))) if p[1] > 0])
            out["zone" + a.b[3:]] = lo
    return out


def text(lo: Loss) -> str:
    return " + ".join(fmt(v, 2, True) for _, v in lo.parts)


__all__ = ["Tree", "Node", "Item", "Part", "Loss", "Fitter", "joints", "lay", "losses", "text"]
