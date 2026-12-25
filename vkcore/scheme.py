"""Единая модель схемы: элементы, участки труб и раскладка на листе (ТЗ, разделы 2 и 6).

Чертёж, спецификация, опросные листы и задания берут данные отсюда. Координаты — мм на листе, ось Y вверх.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from itertools import combinations, product
from typing import Any

from . import font
from .net import Section, sections
from .project import Project
from .result import FireZone, PumpGroup, Result, ZoneRes
from .rules import Rules
from .ugo import SYMS
from .units import LS, M3H, M_PER_MPA, elev, fmt, ranges

Pt = tuple[float, float]
GAP, TAP = 2.6, 5.5                # поле вокруг элемента на трубе и вокруг прибора
STEP = 27.0                        # шаг ветвей насосов
MAIN = "В0"                        # водопровод до насосных установок и отводов зон
PITCH = 62.0                       # между линиями двух вводов
UP = 30.0                          # высота обводной линии
LOW = -18.0                        # вторая всасывающая линия от резервуара
DRAIN = 16.0                       # между двумя дренажными насосами
H, HT = 2.5, 3.5                   # высота текста: основной, заголовки
VALVE_BIG = 65                     # с этого DN — дисковый затвор, меньше — шаровой кран


@dataclass
class El:
    """Элемент схемы. counted=False — не идёт в спецификацию."""
    key: str
    block: str
    node: str                      # узел: раздел спецификации
    name: str
    sysm: str
    dn: float | None = None
    pn: float | None = None
    model: str = ""
    maker: str = ""
    doc: str = ""
    code: str = ""
    mass: float | None = None
    note: str = ""
    tag: str = ""
    counted: bool = True
    kind: str = ""                 # вид в базе оборудования
    params: dict[str, Any] = field(default_factory=dict)
    pos: str = ""
    x: float = 0.0
    y: float = 0.0
    rot: int = 0
    added: bool = False

    def rect(self) -> tuple[float, float, float, float]:
        x0, y0, x1, y1 = SYMS[self.block].box
        if self.rot == 90:
            x0, y0, x1, y1 = -y1, x0, -y0, x1
        elif self.rot == -90:
            x0, y0, x1, y1 = y0, -x1, y1, -x0
        return self.x + x0, self.y + y0, self.x + x1, self.y + y1


@dataclass
class Seg:
    """Кусок трубы. Участки от тройника до тройника собирает net.sections()."""
    pts: list[Pt]
    sysm: str
    dn: float | None = None
    q: float | None = None         # расход в обычном режиме; None — воды нет или расход не считается
    mod: str = ""                  # модуль схемы
    qf: float | None = None        # расход при пожаре, если он другой
    note: str = ""                 # когда этот расход идёт, если не всегда


@dataclass
class Mov:
    """Что можно двигать мышью: модуль, подпись, выноска. rect — где лежит сейчас."""
    id: str
    title: str
    rect: tuple[float, float, float, float]


@dataclass
class Mod:
    """Часть схемы: узел или насосная группа."""
    key: str
    title: str
    rect: tuple[float, float, float, float]
    keys: set[str]


@dataclass
class Txt:
    s: str
    x: float
    y: float
    h: float = H
    al: str = "BL"                 # B/M/T + L/C/R
    rot: int = 0
    layer: str = "TEXT"
    id: str = ""                   # к чему привязан сдвиг мышью

    def rect(self) -> tuple[float, float, float, float]:
        w, h = font.width(self.s, self.h), self.h
        dx = {"L": 0.0, "C": -w / 2, "R": -w}[self.al[1]]
        dy = {"B": 0.0, "M": -h / 2, "T": -h}[self.al[0]]
        if self.rot == 90:
            return self.x - dy - h, self.y + dx, self.x - dy, self.y + dx + w
        return self.x + dx, self.y + dy, self.x + dx + w, self.y + dy + h


@dataclass
class Line:
    pts: list[Pt]
    layer: str                     # VYNOSKA | GRANITSA | RAMKA | RAMKA_TONK


@dataclass
class SpecRow:
    pos: str
    node: str
    name: str
    model: str
    code: str
    maker: str
    unit: str
    qty: float
    mass: float | None
    note: str
    keys: list[str] = field(default_factory=list)


@dataclass
class Scheme:
    els: list[El] = field(default_factory=list)
    segs: list[Seg] = field(default_factory=list)
    txts: list[Txt] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)
    marks: list[tuple[str, float, float, int, dict]] = field(default_factory=list)      # служебные блоки: точки, стрелки, отметки
    spec: list[SpecRow] = field(default_factory=list)
    chains: dict[str, str] = field(default_factory=dict)
    movs: list[Mov] = field(default_factory=list)
    mods: list[Mod] = field(default_factory=list)
    gaps: list[tuple[Pt, Pt]] = field(default_factory=list)      # разрывы на пересечениях без соединения

    def bounds(self) -> tuple[float, float, float, float]:
        rs = [e.rect() for e in self.els] + [t.rect() for t in self.txts]
        for ln in [s.pts for s in self.segs] + [a.pts for a in self.lines]:
            xs, ys = [p[0] for p in ln], [p[1] for p in ln]
            rs.append((min(xs), min(ys), max(xs), max(ys)))
        return min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs)

    def el(self, key: str) -> El | None:
        return next((e for e in self.els if e.key == key), None)

    @cached_property
    def net(self) -> list[Section]:
        """Участки труб. Собираются при первом обращении: при перетаскивании мышью они не нужны."""
        return sections(self)


Row = tuple[float, float, Callable[[float, float], float], str, str]


class Builder:
    def __init__(self, p: Project, r: Result, rules: Rules):
        self.p, self.d, self.r, self.rules = p, p.data, r, rules
        self.s = Scheme()
        self.pn = float(p.data["pref"]["pn"])
        self.mod = "inlet"
        self.ids: dict[str, int] = {}
        self.second: list[tuple[float, float, float, float]] = []       # вторые трубопроводы к пожарным насосам: y, конец x, DN, расход
        self.marks: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.base: dict[tuple[str, str], dict[str, Any]] = r.x.get("base", {})

    # ------------------------------------------------------------ примитивы
    def shift(self, key: str) -> tuple[float, float]:
        a = self.p.shifts.get(key)
        return (float(a[0]), float(a[1])) if a else (0.0, 0.0)

    def text(self, s: str, x: float, y: float, h: float = H, al: str = "BL", rot: int = 0, key: str = "") -> None:
        """key — имя для сдвига мышью. По умолчанию модуль и слова подписи: числа меняются при каждом пересчёте."""
        if not key:
            words = re.sub(r"[^A-Za-zА-Яа-яЁё ]+", "", s).strip()[:24]
            key = f"t:{self.mod}:{words}"
            n = self.ids[key] = self.ids.get(key, 0) + 1
            key += f":{n}" if n > 1 else ""
        dx, dy = self.shift(key)
        t = Txt(s, x + dx, y + dy, h, al, rot, id=key)
        self.s.txts.append(t)
        self.s.movs.append(Mov(key, s, t.rect()))

    def pipe(self, pts: list[Pt], sysm: str, dn: float | None = None, q: float | None = None, qf: float | None = None, note: str = "") -> None:
        self.s.segs.append(Seg(pts, sysm, dn, q, self.mod, qf, note))

    def module(self, key: str, title: str, draw: Callable[..., Any], *args: Any, move: bool = True) -> Any:
        """Рисует часть схемы и запоминает её границы и состав."""
        s, was = self.s, self.mod
        n = len(s.els), len(s.segs), len(s.txts)
        self.mod = key
        out = draw(*args)
        self.mod = was
        part = Scheme(els=s.els[n[0]:], segs=s.segs[n[1]:], txts=s.txts[n[2]:])
        if part.els:
            s.mods.append(Mod(key, title, part.bounds(), {e.key for e in part.els}))
            if move:
                s.movs.append(Mov("m:" + key, title, s.mods[-1].rect))
        return out

    def dot(self, x: float, y: float) -> None:
        self.s.marks.append(("UZEL", x, y, 0, {}))

    def put(self, e: El) -> El:
        """Ставит элемент с учётом правок инженера: марка, изготовитель, масса, примечание."""
        ed = self.p.elements.get(e.key, {})
        if ed:
            self.marks.setdefault((e.node, e.name, e.note), self.same_size(e, ed))
        e.params["own"] = (e.node, e.name, e.note)
        self.s.els.append(e)
        return e

    def same_size(self, e: El, ed: dict[str, Any]) -> dict[str, Any]:
        """Диаметр изменился после подбора: если в базе есть та же серия нового размера, берём её."""
        was, model = ed.get("dn"), str(ed.get("model") or "")
        if was and e.dn and was != e.dn and model.endswith(f"DN{was:g}"):
            rec = self.base.get((ed.get("maker") or "", model.removesuffix(f"{was:g}") + f"{e.dn:g}"))
            if rec:
                return {**ed, **rec, "dn": e.dn}
        return ed

    def apply_marks(self) -> None:
        """Марка, изготовитель, масса и примечание — общие у всех одинаковых элементов узла, и у добавившихся позже тоже."""
        for e in self.s.els:
            ed = self.marks.get(e.params.pop("own"), {})
            for k in ("model", "maker", "mass", "note", "code"):
                if ed.get(k) not in (None, ""):
                    setattr(e, k, ed[k])
            if ed.get("dn"):
                e.params["picked_dn"] = ed["dn"]

    def removed(self, key: str) -> bool:
        return bool(self.p.elements.get(key, {}).get("removed"))

    # ------------------------------------------------------------ типовые элементы
    def valve(self, key: str, node: str, sysm: str, dn: float, note: str = "") -> El:
        big = dn >= VALVE_BIG
        name = f"{'Затвор дисковый поворотный' if big else 'Кран шаровой'} DN{dn:g} PN{self.pn:g}"
        return El(key, "ZATVOR" if big else "KRAN", node, name, sysm, dn, self.pn, kind="valve", note=note)

    def ctrl(self, key: str, node: str, sysm: str, dn: float, note: str = "") -> El:
        """Затвор с концевыми выключателями: у пожарных насосов положение видно на посту (СП 10.13130, п. 13.8)."""
        return El(key, "ZATVOR_K", node, f"Затвор дисковый поворотный с концевыми выключателями DN{dn:g} PN{self.pn:g}", sysm, dn, self.pn, kind="valve", note=note)

    def simple(self, key: str, block: str, node: str, name: str, sysm: str, dn: float, **k: Any) -> El:
        return El(key, block, node, f"{name} DN{dn:g} PN{self.pn:g}", sysm, dn, self.pn, **k)

    def prv(self, key: str, node: str, sysm: str, dn: float, top: float, q: float, h: float, dh: float | None) -> El:
        """Регулятор «после себя». h — напор перед ним, dh — потери при расчётном расходе."""
        return self.simple(key, "REG_DAVL", node, f"Регулятор давления «после себя», настройка {fmt(top / M_PER_MPA)} МПа", sysm, dn, kind="prv", params={"set": top, "q": q, "before": h, "dh": dh})

    def gauge(self, key: str, node: str, sysm: str, h: float | None) -> El:
        top = (h or 0) / M_PER_MPA * 1.5                      # рабочее давление — до 2/3 шкалы
        rng = next((a for a in (0.6, 1.0, 1.6, 2.5) if a >= top), 2.5)
        return El(key, "MANOMETR", node, f"Манометр показывающий 0–{fmt(rng, 1)} МПа, кл. 1,5, с краном трёхходовым", sysm, kind="kip", tag="PG",
                  doc="ГОСТ 2405-88", params={"h": h, "range": rng, "itype": "манометр"})

    def sensor(self, key: str, node: str, sysm: str, tag: str, name: str, **want: float | None) -> El:
        """want, напор в метрах: at — на что настроить реле, below — настройка ниже этого, top — наибольшее давление датчика."""
        itype = {"PS": "реле давления", "PT": "датчик давления", "TE": "датчик температуры"}[tag]
        return El(key, "DATCHIK", node, name, sysm, kind="kip", tag=tag, params={"itype": itype, **{k: v for k, v in want.items() if v is not None}})

    # ------------------------------------------------------------ узлы
    def build(self) -> Scheme:
        d, x = self.d, self.r.x
        n_in = int(d["inlet"]["count"])
        pitch = PITCH
        pipe, q = x["inlet_pipe"], x["q_in"]
        qf = self.with_fire(q)
        each = "каждый ввод рассчитан на полный расход" if n_in == 2 else ""
        mp = self.main_pipe()
        if x["common_meter"]:
            x1 = self.module("inlet", "Водомерный узел", self.common_node, move=False)
        else:
            ends = [self.module("inlet" + (f"{k + 1}" if k else ""), "Водомерный узел" + (f", ввод {k + 1}" if n_in > 1 else ""), self.inlet, k, -k * pitch, n_in, move=False) for k in range(n_in)]
            x1 = max(ends)
            if n_in == 2:
                for k, e in enumerate(ends):
                    self.pipe([(e, -k * pitch), (x1, -k * pitch)], MAIN, pipe.dn, q, qf, each)
        if n_in == 2 and not x["common_meter"]:
            for k in range(2):
                self.pipe([(x1, -k * pitch), (x1 + 6, -k * pitch)], MAIN, pipe.dn, q, qf, each)
            x1 += 6
            ym = -pitch / 2
            v = El("jumper", "ZADVIZHKA", "Водомерный узел", f"Задвижка DN{mp.dn:g} PN{self.pn:g}", MAIN, mp.dn, self.pn, kind="valve", note="на перемычке", rot=-90)
            if x["jumper"] and not self.removed("jumper"):
                v.x, v.y = x1, ym + 3
                self.put(v)
                self.pipe([(x1, 0), (x1, ym + 3)], MAIN, mp.dn, q, qf, each)
                self.pipe([(x1, ym - 3), (x1, -pitch)], MAIN, mp.dn, q, qf, each)
            else:
                self.pipe([(x1, 0), (x1, -pitch)], MAIN, mp.dn, q, qf, each)
            self.dot(x1, 0)
        run = Run(self, x1, 0, MAIN, mp.dn, q, "Водомерный узел", "main", qf)
        run.label(f"{MAIN} DN{mp.dn:g}", f"q={fmt(q / LS)} л/с", 21)
        node = "Насосная"
        if x["prv_main"]:
            run.node = "Водомерный узел"
            h = x["h_in_min"] + x["dh_wt"]                    # после регулятора при расчётном расходе
            run.el(self.prv("prv_main", "Водомерный узел", MAIN, mp.dn, x["prv_set"], q, h + x["dh_prv"] + x["cut"], x["dh_prv"] if x["prv_rec"] else None))
            run.tap(self.gauge("prv_main.pg", "Водомерный узел", MAIN, h))
            # запорную арматуру после регулятора (СП 30.13330.2020, п. 11.10) дают первые краны отводов: другой воды здесь нет
        if x["wt"]:
            self.module("wt", "Водоподготовка", self.wt, run, move=False)
        rows = self.rows()
        n_col, xr, low = len(self.collector_rows), None, None              # xr — отвод до резервуара, low — конец второй всасывающей линии
        if x["reservoir"]:
            if self.direct:                            # этим зонам хватает напора сети: их вода в резервуар не заходит
                xr = run.tee(*self.served({t[3] for t in rows[:n_col]} - self.direct))
                self.dot(xr, 0)
            run.el(self.valve("res.v", node, MAIN, mp.dn))
            tank = run.el(El("res", "REZERVUAR", node, "Резервуар с разрывом струи, с поплавковым клапаном и переливом", MAIN, kind="tank", note="объём по расчёту раздела НВ"))
            run.el(self.valve("res.v1", node, MAIN, mp.dn, "на всасывающей линии"))
            if tank:                                   # вторая всасывающая линия: СП 30.13330.2020, п. 13.24
                low = Run(self, tank.x + 22, LOW, MAIN, mp.dn, run.q, node, "res.2", run.qf, "вторая всасывающая линия, рассчитана на полный расход")
                self.pipe([(low.x, -10), (low.x, LOW)], MAIN, mp.dn, run.q, run.qf, low.note)
                low.el(self.valve("res.v2", node, MAIN, mp.dn, "на всасывающей линии"))
        two = x.get("fire_lines") == 2 and x["fire_pumped"]
        {t[3] for t in rows[:n_col]} - (self.direct if xr is not None else set())
        xf = run.x + 3
        if two:                                        # второй трубопровод к пожарным насосам спускается левее коллектора
            run.go(3)
        xc = run.x + (4 if two else 5)
        run.go(xc - run.x)
        y, at = 0.0, []                                # at — места рядов с учётом сдвига мышью
        where: list[tuple[float, str]] = []            # (место, ряд) на коллекторе
        net: list[tuple[float, str]] = []              # ряды, которые берут воду до резервуара
        for k, (height, top, draw, key, title) in enumerate(rows[:n_col]):
            if k:
                y -= top
            dx, dy = self.shift("m:" + key)
            dx = max(dx, 0.0)                          # левее коллектора ряд не поставить
            if xr is not None and key in self.direct:
                net.append((y + dy, key))
                self.pipe([(xr, y + dy), (xc + dx, y + dy)], MAIN, mp.dn, *self.served({key}))
                self.module(key, title, draw, xc + dx, y + dy)
                y -= height
                continue
            at.append(y + dy)
            where.append((at[-1], key))
            if dx:
                self.pipe([(xc, at[-1]), (xc + dx, at[-1])], MAIN, mp.dn, *self.served({key}))
            self.module(key, title, draw, xc + dx, at[-1])
            y -= height
        if xr is not None and net:
            self.column_to(xr, net, mp.dn)
            for yy, _ in net:
                if yy > min(net)[0]:
                    self.dot(xr, yy)
        if low is not None and not two:                # обе всасывающие линии сходятся в коллекторе
            low.to(xc)
            at.append(LOW)
        lo, hi = min(0.0, *at), max(0.0, *at)
        if hi > lo:
            self.column_to(xc, where, mp.dn)
            for yy in sorted({0.0, *at}):
                if (yy < hi) + (yy > lo) + (yy == 0) + (yy in at) > 2:
                    self.dot(xc, yy)
        if self.second:
            self.second_line(xf, xc, lo, n_in, low or x1)
        # ряды без связи с коллектором: в свободный столбец под водомерным узлом, вровень с низом схемы; не помещаются — ниже всего
        left = -(n_in - 1) * pitch - 14
        free = rows[n_col:]
        fits = self.widths(free)
        if low is not None:
            left = min(left, LOW - 12)
        side = [t for t in free if fits[t[3]] < (xr if xr is not None else xf if two else xc) - 2]
        base = y                                        # низ правого столбца
        for height, _, _, key, _ in reversed(side):
            at_y = base + height
            top = next(t[1] for t in side if t[3] == key)
            if at_y + top > left:                       # до узла учёта не хватает высоты
                side = []
                break
            base = at_y + top
        base = y
        for height, top, draw, key, title in reversed(side):
            dx, dy = self.shift("m:" + key)
            self.module(key, title, draw, -6 + dx, base + height + dy)
            base += height + top
        y = min(y, left)
        for height, top, draw, key, title in free:
            if any(key == t[3] for t in side):
                continue
            dx, dy = self.shift("m:" + key)
            y -= top
            self.module(key, title, draw, -6 + dx, y + dy)
            y -= height
        self.merge()
        self.apply_marks()
        self.number()
        return self.s

    # ------------------------------------------------------------ расход по участкам
    def with_fire(self, q: float | None, on: bool = True) -> float | None:
        """Расход при пожаре: к обычному прибавляется пожарный. None — такой же."""
        f = self.r.x["q_fire"]
        return (q or 0.0) + f if on and f else None

    def served(self, keys: set[str]) -> tuple[float | None, float | None]:
        """Расход трубы, от которой питаются эти ряды: обычный и при пожаре. Расходы зон не складываются: приборы работают не одновременно."""
        x = self.r.x
        zs = frozenset(int(k[4:]) for k in keys if k.startswith("zone"))
        q = x["q_set"].get(zs) if zs else None
        aupt, own = "aupt" in keys, any(k.startswith("fire") for k in keys)
        if not (aupt or own):
            return q, None
        if own and self.d["fire"]["system"] == "joint":           # при пожаре пожарные насосы подают и хозяйственный расход
            return q, x["q_in"] + x["q_pk"] + (self.d["aupt"]["q"] if aupt else 0.0)
        f = x["q_fire"] if own and (aupt or self.d["fire"]["system"] == "aupt") else x["q_pk"] if own else self.d["aupt"]["q"]
        return q, (q or 0.0) + f

    def column_to(self, x: float, rows: list[tuple[float, str]], dn: float) -> None:
        """Вертикальная труба от точки y = 0 к рядам: после каждого отвода расход меньше."""
        for sgn in (-1, 1):
            far = sorted({y for y, _ in rows if y * sgn > 1e-9}, key=lambda y: y * sgn)
            a = 0.0
            for b in far:
                self.pipe([(x, a), (x, b)], MAIN, dn, *self.served({k for y, k in rows if y * sgn >= b * sgn - 1e-9}))
                a = b

    def second_line(self, xf: float, xc: float, lo: float, n_in: int, x1: float | Run) -> None:
        """Второй трубопровод к пожарным насосам: от резервуара, от второго ввода, а если он один — от общей трубы."""
        x = self.r.x
        dn, q = max(t[2] for t in self.second), self.second[0][3]
        note = "второй трубопровод к пожарным насосам, рассчитан на полный расход"
        ys = [t[0] for t in self.second]
        y0 = 0.0
        if isinstance(x1, Run):
            x1.to(xf)
            y0 = LOW
        elif n_in == 2 and not (x["reservoir"] or x["prv_main"]):
            y0 = -PITCH
            self.pipe([(x1, y0), (xf, y0)], MAIN, dn, None, q, note)
            if not x["common_meter"]:
                self.dot(x1, y0)
        else:
            self.dot(xf, 0)
        self.pipe([(xf, y0), (xf, min(ys))], MAIN, dn, None, q, note)
        for y, x_end, dn_, q_ in self.second:
            gap = 1.4 if y > lo + 1e-6 else 0.0          # пересечение с коллектором без соединения — разрыв
            if y > min(ys) + 1e-6:
                self.dot(xf, y)
            if gap:
                self.s.gaps.append(((xc - gap, y), (xc + gap, y)))
            self.pipe([(xf, y), (xc - gap, y)], MAIN, dn_, None, q_, note)
            self.pipe([(xc + gap, y), (x_end, y)], MAIN, dn_, None, q_, note)

    def widths(self, rows: list[Row]) -> dict[str, float]:
        """Правый край каждого ряда, если начать его у левого края: рисуем на черновике."""
        out = {}
        for i, (*_, key, _) in enumerate(rows):
            b = Builder(self.p, self.r, self.rules)
            b.db_pipes = self.db_pipes
            b.rows()[len(self.collector_rows) + i][2](-6, 0.0)
            out[key] = b.s.bounds()[2]
        return out

    def merge(self) -> None:
        """Соседние куски одной прямой трубы — одна линия: так удобнее править чертёж в CAD."""
        out: list[Seg] = []
        for g in self.s.segs:
            a = out[-1] if out else None
            if (a and len(a.pts) == len(g.pts) == 2 and (a.sysm, a.dn, a.q, a.qf, a.note, a.mod) == (g.sysm, g.dn, g.q, g.qf, g.note, g.mod) and abs(a.pts[1][0] - g.pts[0][0]) < 1e-6
                    and a.pts[0][1] == a.pts[1][1] == g.pts[0][1] == g.pts[1][1]):
                a.pts[1] = g.pts[1]
            else:
                out.append(g)
        self.s.segs = out

    def main_pipe(self) -> Any:
        """Общая труба после водомерного узла — по расходу ввода и пожара."""
        x = self.r.x
        if "main_pipe" not in x:
            from .hydraulics import choose, pipe_from
            ps = [pipe_from(r) for r in self.db_pipes]
            a = choose(ps, x["q_in"], 1.5) or max(ps, key=lambda t: t.d)
            b = choose(ps, x["q_in"] + x["q_fire"], 3.0) or max(ps, key=lambda t: t.d)
            x["main_pipe"] = max(a, b, key=lambda t: t.d)
        return x["main_pipe"]

    db_pipes: list[dict]
    collector_rows: list[Any]

    def lead_in(self, k: int, y: float, n_in: int, head: bool) -> Run:
        """Ввод до первой задвижки."""
        d, x = self.d, self.r.x
        pipe, q, qf, m, pre = x["inlet_pipe"], x["q_in"], x["q_fire"], x["meter"], f"in{k + 1}"
        self.s.marks.append(("OTMETKA", 3, y, 0, {"OTM": elev(d["inlet"]["z"])}))
        run = Run(self, 0, y, MAIN, pipe.dn, q, "Водомерный узел", pre, self.with_fire(q), "каждый ввод рассчитан на полный расход" if n_in > 1 else "")
        run.go(18)
        if head:
            self.text(f"Водомерный узел, пол {elev(d['bld']['z_meter'])}. Счётчик {m['maker']} {m['model']}", 0, y + (18 if x["common_meter"] else UP + (11 if x["bypass_electro"] else 6)), HT)
        lab = f"Ввод{f' {k + 1}' if n_in > 1 else ''} {MAIN} DN{pipe.dn:g}"
        self.text(lab, run.x, y + 6.4, HT)
        run.label(f"{pipe.d_out * 1e3:g}x{pipe.wall * 1e3:g}".replace(".", ","), f"q={fmt(q / LS)} л/с" + (f" (пожар {fmt((q + qf) / LS)})" if qf else ""), max(44, font.width(lab, HT) + 6))
        run.el(El(pre + ".v0", "ZADVIZHKA", "Водомерный узел", f"Задвижка DN{pipe.dn:g} PN{self.pn:g}", MAIN, pipe.dn, self.pn, kind="valve", note="на вводе"))
        return run

    def meter_el(self, key: str, pos: str, node: str, sysm: str) -> El:
        q = self.r.positions.get(pos)
        m = q.chosen.rec if q and q.chosen else {}
        dn = m.get("dn")
        return El(key, "SCHETCHIK", node, f"{m.get('name') or 'Счётчик холодной воды с импульсным выходом'}" + (f" DN{dn:g}" if dn else ""), sysm, dn, m.get("pn"), m.get("model", ""), m.get("maker", ""), m.get("doc") or "", mass=m.get("mass"), kind="meter",
                  params={"position": pos})

    def meter_run(self, run: Run, pre: str, pos: str, dn: float, h: float | None, dh_m: float, valves: bool = True) -> None:
        """Фильтр, счётчик, контрольный кран, обратный клапан; давление до фильтра, перед счётчиком и после узла."""
        node, sysm, m = run.node, run.sysm, self.r.positions[pos].chosen
        rec = m.rec if m else {}
        lost = self.r.x["dh_node"] / 2 if pos == "meter" else 0.0
        if valves:
            run.el(self.valve(pre + ".v1", node, sysm, max(dn, 15)))
        run.tap(self.gauge(pre + ".pg1", node, sysm, h))
        run.el(self.simple(pre + ".f", "FILTR", node, "Фильтр сетчатый", sysm, dn, kind="filter"))
        run.tap(self.gauge(pre + ".pg2", node, sysm, None if h is None else h - lost))
        run.el(self.meter_el(pre + ".m", pos, node, sysm))
        run.tap(self.simple(pre + ".cock", "SPUSKNIK", node, "Кран шаровой контрольный с заглушкой", sysm, 25 if rec.get("mtype") == "turbine" else 15, kind="valve"), down=True)
        run.el(self.simple(pre + ".chk", "KLAPAN_OBR", node, "Клапан обратный", sysm, dn, kind="check"))
        if valves:
            run.el(self.valve(pre + ".v2", node, sysm, max(dn, 15)))
        run.tap(self.gauge(pre + ".pg3", node, sysm, None if h is None else h - 2 * lost - dh_m))

    def through(self, run: Run, pre: str) -> None:
        """Затвор на пути мимо счётчика: с приводом, если счётчик не пропускает пожарный расход, иначе опломбирован."""
        dn, y = run.dn or 0, run.y
        if self.r.x["bypass_electro"]:
            e = run.el(El(pre + ".ez", "ZATVOR_M", run.node, f"Затвор дисковый с электроприводом DN{dn:g} PN{self.pn:g}", MAIN, dn, self.pn, kind="evalve", note="открытие от сигнала «Пожар»"))
            s = "Открывается от сигнала «Пожар»"
        else:
            e = run.el(El(pre + ".bv", "ZADVIZHKA", run.node, f"Задвижка DN{dn:g} PN{self.pn:g}", MAIN, dn, self.pn, kind="valve", note="опломбировать закрытой"))
            s = "Опломбировать закрытой"
        if e:
            self.text(s, run.x + 3, y + 1.6)

    def common_node(self) -> float:
        """Два ввода и один счётчик на перемычке между ними. Мимо счётчика воду пускают сами линии вводов."""
        d, x = self.d, self.r.x
        pipe, q, _qf = x["inlet_pipe"], x["q_in"], x["q_fire"]
        dn, dm = pipe.dn, x["meter"]["dn"]
        hz = d["tu"]["h_gar"] - (d["inlet"]["z"] - d["tu"]["z_ref"]) - x["dh_in"]
        runs = [self.lead_in(k, -k * PITCH, 2, k == 0) for k in range(2)]
        a = [r.tee(*self.past_meter(q)) for r in runs][0]
        ym = -PITCH / 2
        mid = Run(self, a, ym, MAIN, dm, q, "Водомерный узел", "in1.mid", None if x["bypass_electro"] else self.with_fire(q), self.meter_note())
        mid.go(12)
        self.meter_run(mid, "in1", "meter", dm, hz, x["dh_m"], valves=False)
        mid.go(4)
        b = mid.x
        second = x.get("fire_lines") == 2 and x["fire_pumped"] and not (x["reservoir"] or x["prv_main"])
        for side, xx in (("a", a), ("b", b)):
            for k, sgn in ((1, 1), (2, -1)):             # от перемычки вверх к вводу 1 и вниз к вводу 2
                v = self.valve(f"in{k}.v{side}", "Водомерный узел", MAIN, dn, "на перемычке")
                v.rot = -90
                y0, y1 = (0.0, ym) if sgn > 0 else (ym, -PITCH)
                yc = (y0 + y1) / 2 + (6.0 if sgn > 0 else 0.0)
                one = "вода идёт с одного из вводов"
                if self.removed(v.key):
                    self.pipe([(xx, y0), (xx, y1)], MAIN, dn, q, None, one)
                else:
                    v.x, v.y = xx, yc + 3
                    self.put(v)
                    self.pipe([(xx, y0), (xx, yc + 3)], MAIN, dn, q, None, one)
                    self.pipe([(xx, yc - 3), (xx, y1)], MAIN, dn, q, None, one)
            self.dot(xx, 0)
            self.dot(xx, ym)
            if side == "a" or second:
                self.dot(xx, -PITCH)
        for k, r in enumerate(runs):
            r.go(8)
            self.through(r, f"in{k + 1}")
            r.go(font.width("Открывается от сигнала «Пожар»", H) + 2 if x["bypass_electro"] else font.width("Опломбировать закрытой", H) + 2)
            r.el(self.simple(f"in{k + 1}.tchk", "KLAPAN_OBR", "Водомерный узел", "Клапан обратный", MAIN, dn, kind="check", note="на линии мимо счётчика"))
            r.to(b)
            r.flow(q, self.with_fire(q))
            if k == 0 or second:                         # второй ввод дальше идёт только к пожарным насосам
                r.go(10)                                 # место для выноски затвора
        return runs[0].x

    def meter_note(self) -> str:
        return "при пожаре вода идёт мимо счётчика" if self.r.x["bypass_electro"] else ""

    def past_meter(self, q: float) -> tuple[float | None, float | None, str]:
        """Расход на пути мимо счётчика: с электрозатвором — только при пожаре, с опломбированной задвижкой — пока счётчик снят."""
        return (None, self.with_fire(q), "открывается при пожаре") if self.r.x["bypass_electro"] else (q, None, "закрыта; расход — пока счётчик снят")

    def inlet(self, k: int, y: float, n_in: int) -> float:
        d, x = self.d, self.r.x
        pipe, q, _qf, node = x["inlet_pipe"], x["q_in"], x["q_fire"], "Водомерный узел"
        pre = f"in{k + 1}"
        hz = d["tu"]["h_gar"] - (d["inlet"]["z"] - d["tu"]["z_ref"]) - x["dh_in"]
        run = self.lead_in(k, y, n_in, k == 0)
        head = run.q, run.qf, run.note
        a = run.tee(q, None if x["bypass_electro"] else run.qf, self.meter_note() or run.note) if x["bypass"] else None
        self.meter_run(run, pre, "meter", x["meter"]["dn"], hz, x["dh_m"])
        if a is not None:
            b = run.tee(*head)
            self.dot(a, y)
            self.dot(b, y)
            q_, qf_, why = self.past_meter(q)
            by = Run(self, a, y + UP, MAIN, pipe.dn, q_, node, pre + ".by", qf_, why)
            self.pipe([(a, y), (a, y + UP)], MAIN, pipe.dn, q_, qf_, why)
            by.go(14)
            self.through(by, pre)
            by.to(b)
            self.pipe([(b, y + UP), (b, y)], MAIN, pipe.dn, q_, qf_, why)
        run.go(4)
        return run.x

    def wt(self, run: Run) -> None:
        w, node, dn = self.d["wt"], "Водоподготовка", run.dn
        y = run.y
        run.go(3)
        head, by_fire = (run.q, run.qf, run.note), bool(w["bypass"] and run.qf)
        a = run.tee(run.q, None if by_fire else run.qf, "при пожаре вода идёт мимо водоподготовки" if by_fire else run.note)
        run.el(self.valve("wt.v1", node, MAIN, dn))
        box = run.el(El("wt", "VODOPODG", node, f"Блок водоподготовки, {fmt(w['q'] / M3H, 1)} м³/ч", MAIN, kind="wt", params={"position": "wt"}))
        run.el(self.valve("wt.v2", node, MAIN, dn))
        b = run.tee(*head)
        if w["bypass"]:
            self.dot(a, y)
            self.dot(b, y)
            by = Run(self, a, y + UP, MAIN, dn, None, node, "wt.by", head[1], "нормально закрыта" + ("; при пожаре вода идёт по ней" if by_fire else ""))
            self.pipe([(a, y), (a, y + UP)], MAIN, dn, None, by.qf, by.note)
            by.go(18)
            by.el(self.valve("wt.bv", node, MAIN, dn, "нормально закрыт"))
            by.to(b)
            self.pipe([(b, y + UP), (b, y)], MAIN, dn, None, by.qf, by.note)
        if box:
            xm = box.x + 15
            self.pipe([(xm, y - 8), (xm, y - 14)], "К")
            self.s.marks.append(("VORONKA", xm, y - 14, 0, {}))
            q = f", {fmt(w['q_wash'] / M3H, 1)} м³/ч" if w["q_wash"] else ""
            self.text("Сброс промывных вод" + q, xm - 4, y - 18, al="BR")
        run.go(3)

    # ------------------------------------------------------------ ряды справа от коллектора
    def rows(self) -> list[Row]:
        """[(высота вниз от оси, запас вверх, рисование, имя, заголовок)]; сначала ряды от общего коллектора."""
        out: list[Row] = []
        d, x = self.d, self.r.x
        self.direct = {f"zone{z.idx}" for z in self.r.zones if not z.pumped} | {f.key for f in x["fire_zones"] if not f.group} | {"aupt"}
        for zr in [z for z in self.r.zones if not z.pumped]:
            out.append((STEP + 11 if self.gvs_closed else 14, 26, lambda a, b, z=zr: self.zone_net(z, a, b), f"zone{zr.idx}", f"Зона {zr.n}, от сети"))
        for zr in [z for z in self.r.zones if z.pumped]:
            g = zr.group
            assert g is not None
            k = max(g.n_work + g.n_res, 2)
            out.append(((k - 1) * STEP + (32 if x["ps_bypass"] else 11.5), 29, lambda a, b, z=zr: self.zone_pumps(z, a, b), f"zone{zr.idx}", f"Зона {zr.n}, насосы {g.sysm}"))
        for f in x["fire_zones"]:
            if f.group:
                out.append((self.fire_height(f), 29, lambda a, b, f=f: self.fire(f, a, b), f.key, f"Пожарная группа {f.code}"))
            else:
                out.append((12 + 13 * x["fire_heads"], 26, lambda a, b, f=f: self.fire_net(f, a, b), f.key, f"Отвод {f.code}"))
        if d["aupt"]["on"] and not (d["fire"]["on"] and d["fire"]["system"] == "aupt"):
            out.append((12, 26, self.aupt, "aupt", "Отвод АУПТ"))
        self.direct &= {t[3] for t in out}
        if x["reservoir"]:                                 # ряды до резервуара — вниз: их труба обходит насосные слева
            out.sort(key=lambda t: t[3] in self.direct)
        self.collector_rows = list(out)
        if d["gvs"]["scheme"] == "open" and self.rules.on("gvs_open", x["names"], "ГВС"):
            out.append((14, 28, lambda a, b: self.open_gvs(a, b, "Т3"), "t3", "Узел учёта Т3"))
            if x.get("circ"):
                out.append((14, 28, lambda a, b: self.open_gvs(a, b, "Т4"), "t4", "Узел учёта Т4"))
        elif x.get("circ_group"):
            out.append((STEP + 11, 28, self.circ, "circ", "Циркуляция Т4"))
        for zr in self.r.zones:
            if f"zone{zr.idx}.wm" in self.r.positions:
                out.append((13, 26, lambda a, b, z=zr: self.zone_meter(z, a, b), f"wm{zr.idx}", f"Водомерный узел зоны {zr.n}"))
        if self.rules.on("drain", x["names"], "насосная"):
            out.append((14 + DRAIN, 24, self.drain, "drain", "Дренаж"))
        return out

    @property
    def gvs_closed(self) -> bool:
        return self.d["gvs"]["scheme"] == "closed"

    def gvs_branch(self, zr: ZoneRes, xt: float, y: float, code: str, node: str, h: float) -> float:
        """Отвод на теплообменник ГВС после насосов зоны, со счётчиком на подпитке."""
        from .hydraulics import choose, pipe_from
        q = zr.hot.q_s
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, q, 1.5) or ps[-1]
        yb = y - STEP
        self.dot(xt, y)
        self.pipe([(xt, y), (xt, yb)], code, pp.dn, q)
        k = f"zone{zr.idx}.gvs"
        run = Run(self, xt, yb, code, pp.dn, q, node, k)
        run.el(self.valve(k + ".v1", node, code, pp.dn))
        run.el(self.simple(k + ".f", "FILTR", node, "Фильтр сетчатый", code, pp.dn, kind="filter"))
        gm = f"zone{zr.idx}.gm"
        if gm in self.r.positions:
            run.el(self.meter_el(k + ".m", gm, node, code))
        else:
            run.el(self.simple(k + ".m", "SCHETCHIK", node, "Счётчик холодной воды с импульсным выходом", code, pp.dn, kind="meter", note="на подпитке ГВС, марка по заданию ТМ"))
        run.el(self.simple(k + ".chk", "KLAPAN_OBR", node, "Клапан обратный", code, pp.dn, kind="check"))
        run.el(self.valve(k + ".v2", node, code, pp.dn))
        run.label(f"На приготовление ГВС ({self.d['gvs']['place'] or 'ИТП'})", f"{code} DN{pp.dn:g}, q={fmt(q / LS)} л/с, H={fmt(h, 1)} м", 38, arrow=True)
        self.r.x.setdefault("gvs_out", {})[zr.idx] = {"q": q, "h": h, "dn": pp.dn, "code": code}
        return run.x

    def own_meter(self, zr: ZoneRes, run: Run) -> None:
        """Место узла учёта зоны на её трубе; сам узел раскрыт отдельным рядом."""
        pos = f"zone{zr.idx}.wm"
        if pos not in self.r.positions:
            return
        run.go(2)
        x = run.x
        run.el(El(f"zone{zr.idx}.wmbox", "UZEL_UCH", run.node, "", run.sysm, counted=False), pad=0)
        self.text("Узел учёта", x + 10, run.y + 6.2, al="BC")
        run.go(3)

    def zone_meter(self, zr: ZoneRes, xc: float, y: float) -> float:
        pos = f"zone{zr.idx}.wm"
        ch = self.r.positions[pos].chosen
        code = "В1" if len(self.d["zones"]) == 1 else f"В1.{zr.n}"
        dn = ch.rec["dn"] if ch else 32
        name = f"Водомерный узел {code}" + (", нежилые помещения" if zr.com else "")
        run = Run(self, xc + 6, y, MAIN, dn, zr.q, name, pos)
        self.text(name + (f". Счётчик {ch.rec['maker']} {ch.rec['model']}" if ch else ""), xc + 6, y + 21, HT)
        run.label(f"{MAIN} DN{dn:g}", f"q={fmt(zr.q / LS)} л/с", 24, arrow=True)
        self.meter_run(run, pos, pos, dn, self.r.x["h_in_min"] if not self.r.x["reservoir"] else None, zr.dh_own)
        return self.tail(run, code, dn, zr.q, f"К {'насосам' if zr.pumped else 'сети'} {code}")

    def dest(self, zr: ZoneRes, code: str) -> str:
        return f"{code} в нежилые помещения" if zr.com else f"{code} к потребителям" + (f", эт. {zr.floors}" if zr.floors else "")

    def regs(self, zr: ZoneRes) -> str:
        """Подпись у стрелки: на каких этажах стоят регуляторы."""
        return "рег. давления эт. " + ranges([a["floor"] for a in zr.regs]) if zr.regs else ""

    def tail(self, run: Run, code: str, dn: float, q: float, dest: str, more: str = "") -> float:
        if more:
            self.text(more, run.x + 4, run.y - 4.6, al="TL")
        run.label(dest, f"{code} DN{dn:g}, q={fmt(q / LS)} л/с", max(24, font.width(more, H) + 7 if more else 0), arrow=True, h=HT)
        return run.x

    def zone_net(self, zr: ZoneRes, xc: float, y: float) -> float:
        d, x = self.d, self.r.x
        code = "В1" if len(d["zones"]) == 1 else f"В1.{zr.n}"
        node = f"Система {code}"
        from .hydraulics import choose, pipe_from
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, zr.q, 1.5) or ps[-1]
        run = Run(self, xc, y, code, pp.dn, zr.q, node, f"zone{zr.idx}")
        run.go(6)
        self.own_meter(zr, run)
        run.el(self.valve(f"zone{zr.idx}.v1", node, code, pp.dn))
        h = d["tu"]["h_gar"] - (d["bld"]["z_meter"] - d["tu"]["z_ref"]) - x["up"] - zr.dh_own
        if zr.prv:
            run.tap(self.gauge(f"zone{zr.idx}.pg0", node, code, h))
            run.el(self.prv(f"zone{zr.idx}.prv", node, code, pp.dn, zr.prv_set, zr.q, h, zr.prv_dh))
            run.el(self.valve(f"zone{zr.idx}.v2", node, code, pp.dn, "после регулятора"))
            h = min(h - (zr.prv_dh or 0), zr.prv_set)
        run.tap(self.gauge(f"zone{zr.idx}.pg", node, code, h))
        run.go(6)
        rg = 0.0
        if self.gvs_closed and self.rules.on("gvs_branch", x["names"], f"зона {zr.n}"):
            xt = run.tee(zr.cold.q_s or zr.q)
            rg = self.gvs_branch(zr, xt, y, code, node, h)
        self.text(f"Зона {zr.n}: насосы не нужны, Hтр={fmt(zr.h_req, 1)} м, Hгар={fmt(d['tu']['h_gar'], 1)} м", xc + 6, y + 21, HT)
        return max(rg, self.tail(run, code, pp.dn, run.q or zr.q, self.dest(zr, code), self.regs(zr)))

    def group(self, g: PumpGroup, xc: float, y: float, key: str, h_in: float | None, dry: bool = True, src: bool = False, zr: ZoneRes | None = None, jockey: PumpGroup | None = None) -> Run:
        """Насосная группа с коллекторами. Возвращает трубу после напорного коллектора."""
        fire = g.fire
        valve = self.ctrl if fire else self.valve
        x = self.r.x
        assert g.suction and g.pressure and g.branch
        node = g.title
        ch = self.r.positions[g.key].chosen if g.key in self.r.positions else None
        rec = ch.rec if ch else {}
        insys = MAIN if g.sysm.startswith("В") else g.sysm
        qq = (None, g.q) if fire else (g.q, None)                 # пожарные насосы стоят: их расход — только при пожаре
        run = Run(self, xc, y, insys, g.suction.dn, qq[0], node, key, qq[1])
        run.go(6)
        if src:
            run.label(f"{g.sysm} DN{g.suction.dn:g}", f"q={fmt(g.q / LS)} л/с", 26, arrow=True)
        if zr:
            self.own_meter(zr, run)
        self.tee_in = run.tee() if zr and x["ps_bypass"] else None
        run.el(valve(key + ".sv", node, insys, g.suction.dn))
        if src:
            run.el(self.simple(key + ".f", "FILTR", node, "Фильтр сетчатый", insys, g.suction.dn, kind="filter"))
        if dry:
            run.tap(self.sensor(key + ".ps", node, insys, "PS", "Реле давления, защита от сухого хода", below=h_in))
        run.tap(self.gauge(key + ".pgs", node, insys, h_in))
        run.go(3)
        xs, n = run.x, g.n_work + g.n_res
        q1 = g.q / g.n_work
        ends: list[Run] = []
        for i in range(n):
            yb = y - i * STEP
            back = "расход при включении резервного насоса" if i >= g.n_work else ""
            br = Run(self, xs, yb, insys, g.branch.dn, None if fire else q1, node, f"{key}.{i + 1}", q1 if fire else None, back)
            br.label(f"DN{g.branch.dn:g}", "рабочий" if i < g.n_work else "резервный", 19)
            br.el(valve(f"{key}.{i + 1}.v1", node, insys, g.branch.dn))
            br.el(self.simple(f"{key}.{i + 1}.vb1", "VSTAVKA", node, "Вставка гибкая", insys, g.branch.dn, kind="flex"))
            br.el(El(f"{key}.{i + 1}.p", "NASOS", node, f"{'Насос' if g.key != 'circ' else 'Насос циркуляционный'}, Q={fmt(q1 / M3H, 1)} м³/ч, H={fmt(g.h, 1)} м, N={fmt(g.p_motor, 2, True) if g.p_motor else '—'} кВт",
                     g.sysm, rec.get("dn") or g.branch.dn, rec.get("pn"), rec.get("model", ""), rec.get("maker", ""), rec.get("doc") or "", mass=rec.get("mass"), kind="pump",
                     note=f"{g.n_work} раб., {g.n_res} рез.", params={"position": g.key, "q": q1, "h": g.h, "n": g.p_motor}), then=g.sysm)
            br.el(self.simple(f"{key}.{i + 1}.vb2", "VSTAVKA", node, "Вставка гибкая", g.sysm, g.branch.dn, kind="flex"))
            br.el(self.simple(f"{key}.{i + 1}.chk", "KLAPAN_OBR", node, "Клапан обратный", g.sysm, g.branch.dn, kind="check"))
            br.tap(self.gauge(f"{key}.{i + 1}.pg", node, g.sysm, None if h_in is None else h_in + g.h))
            br.el(valve(f"{key}.{i + 1}.v2", node, g.sysm, g.branch.dn))
            br.go(5)
            ends.append(br)
        if jockey:
            ends.append(self.jockey_branch(jockey, key, node, insys, xs, y - n * STEP, h_in))
            n += 1
        xd = max(a.x for a in ends)
        for br in ends:                                    # подписи ветвей разной ширины, а до коллектора дойти должны все
            br.to(xd)
        yl = y - (n - 1) * STEP
        if n > 1:
            flows = [self.beyond(g, i, jockey) for i in range(n - 1)]
            self.column(xs, y, flows, insys, g.suction.dn, node, f"{key}.sj" if fire else "")
            self.column(xd, y, flows, g.sysm, g.pressure.dn, node, f"{key}.pj" if fire else "")
            for i in range(n - 1):
                self.dot(xs, y - i * STEP)
                self.dot(xd, y - i * STEP)
        m = f"{rec.get('maker', '')} {rec.get('model', '')}".strip() or "марка не подобрана"
        self.text(f"{g.title}: {g.n_work} раб. + {g.n_res} рез., {m}", xc + 6, y + 25, HT)
        self.text(f"Q={fmt(g.q / M3H, 1)} м³/ч, H={fmt(g.h, 1)} м, N={fmt(g.p_motor, 2, True)} кВт x {g.n_work + g.n_res}; пол {elev(self.d['bld']['z_pump'])}, ось насосов {elev(x['z_axis'])}", xc + 6, y + 21, H)
        self.unit = (xs, yl)
        return Run(self, xd, y, g.sysm, g.pressure.dn, qq[0], node, key + ".out", qq[1])

    def beyond(self, g: PumpGroup, i: int, jockey: PumpGroup | None) -> tuple[float | None, float | None, str]:
        """Расход коллектора за ветвью i: на насосы, которые стоят дальше. Там остались одни резервные — расход включившихся."""
        n, q1 = g.n_work + g.n_res - i - 1, g.q / g.n_work
        work, note = g.n_work - i - 1, ""
        if self.r.x.get("fire_lines") == 2 and g.fire:             # вода может войти с любого конца
            return None, g.q, "расход, если вода входит с этой стороны"
        if n <= 0:
            return (jockey.q if jockey else None), None, "жокей-насос"
        if work <= 0:
            work, note = min(n, g.n_work), "расход при включении резервного насоса"
        return (None, q1 * work, note) if g.fire else (q1 * work, None, note)

    def column(self, x: float, y: float, flows: list[tuple[float | None, float | None, str]], sysm: str, dn: float, node: str, key: str) -> None:
        """Коллектор между ветвями; key — ставить между насосами затворы, чтобы отключать их по одному."""
        for i, q in enumerate(flows):
            a, b = y - i * STEP, y - (i + 1) * STEP
            v = self.ctrl(f"{key}{i + 1}", node, sysm, dn, "между насосами") if key else None
            if v is None or self.removed(v.key):
                self.pipe([(x, a), (x, b)], sysm, dn, *q)
                continue
            v.rot, v.x, v.y = -90, x, (a + b) / 2 + 3
            self.put(v)
            self.pipe([(x, a), (x, v.y)], sysm, dn, *q)
            self.pipe([(x, v.y - 6), (x, b)], sysm, dn, *q)

    def jockey_branch(self, g: PumpGroup, key: str, node: str, insys: str, xs: float, y: float, h_in: float | None) -> Run:
        assert g.branch
        ch = self.r.positions[g.key].chosen
        rec = ch.rec if ch else {}
        k, dn = key + ".j", g.branch.dn
        br = Run(self, xs, y, insys, dn, g.q, node, k, None, "жокей-насос")
        br.label(f"DN{dn:g}", "жокей-насос", 19)
        br.el(self.valve(k + ".v1", node, insys, dn))
        br.el(El(k + ".p", "NASOS_J", node, f"Жокей-насос, Q={fmt(g.q / M3H, 1)} м³/ч, H={fmt(g.h, 1)} м, N={fmt(g.p_motor, 2, True) if g.p_motor else '—'} кВт", g.sysm, rec.get("dn") or dn, rec.get("pn"), rec.get("model", ""), rec.get("maker", ""),
                 rec.get("doc") or "", mass=rec.get("mass"), kind="pump", params={"position": g.key, "q": g.q, "h": g.h, "n": g.p_motor}), then=g.sysm)
        br.el(self.simple(k + ".chk", "KLAPAN_OBR", node, "Клапан обратный", g.sysm, dn, kind="check"))
        br.tap(self.sensor(k + ".ps", node, g.sysm, "PS", "Реле давления, включение насосов", at=(h_in or 0) + g.h))
        br.tap(El(k + ".tank", "BAK", node, f"Бак мембранный, {fmt((g.tank_v or 0) * 1000, 0)} л", g.sysm, kind="tank", params={"v": g.tank_v}))
        br.el(self.valve(k + ".v2", node, g.sysm, dn))
        return br

    def frame(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.s.lines.append(Line([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], "GRANITSA"))

    def zone_pumps(self, zr: ZoneRes, xc: float, y: float) -> float:
        x, g = self.r.x, zr.group
        assert g is not None and g.pressure is not None
        key = f"zone{zr.idx}"
        h_in = (self.d["ps"]["tank_level"] or 0) if x["reservoir"] else x["h_in_min"]
        out = self.group(g, xc, y, key, h_in, zr=zr)
        node, code = g.title, g.sysm
        (xs, yl), tee_in = self.unit, self.tee_in
        out.go(2)
        v = f"{fmt(g.tank_v * 1000, 0)} л" if g.tank_v else "объём по данным изготовителя установки"
        out.tap(El(key + ".tank", "BAK", node, f"Бак мембранный, {v}", code, kind="tank", params={"v": g.tank_v}))
        out.go(5)
        if g.vfd:
            out.tap(self.sensor(key + ".pt", node, code, "PT", "Датчик давления 4–20 мА для частотного регулирования", top=max(h_in + g.dead, zr.h_out)))
        else:
            out.tap(self.sensor(key + ".ps2", node, code, "PS", "Реле давления, включение насосов", at=zr.h_out))
        if self.d["ps"]["unit"]:
            self.frame(xs - 2.4, yl - 10.9, out.x + 1, y + 19.6)
        out.el(self.valve(key + ".ov", node, code, g.pressure.dn))
        if tee_in is not None:
            tee_out, yb, dn = out.tee(), yl - 18, g.pressure.dn
            self.dot(tee_in, y)
            self.dot(tee_out, y)
            off = "работает при отключённых насосах"
            self.pipe([(tee_in, y), (tee_in, yb)], MAIN, dn, g.q, None, off)
            by = Run(self, tee_in, yb, MAIN, dn, g.q, node, key + ".by", None, off)
            by.go(18)
            by.el(self.valve(key + ".bv", node, MAIN, dn, "на обводной линии насосов"))
            by.el(self.simple(key + ".bchk", "KLAPAN_OBR", node, "Клапан обратный", MAIN, dn, kind="check"), then=code)
            self.text("Обводная линия, работает при отключённых насосах", by.x + 4, yb + 1.4)
            by.to(tee_out)
            self.pipe([(tee_out, yb), (tee_out, y)], code, dn, g.q, None, off)
        h_out = zr.h_out
        if zr.prv:
            out.tap(self.gauge(key + ".pg0", node, code, zr.h_out))
            out.el(self.prv(key + ".prv", node, code, g.pressure.dn, zr.prv_set, g.q, zr.h_out, zr.prv_dh))
            out.el(self.valve(key + ".ov2", node, code, g.pressure.dn, "после регулятора"))
            h_out = min(zr.h_out - (zr.prv_dh or 0), zr.prv_set)
        out.tap(self.gauge(key + ".pgo", node, code, h_out))
        rg = 0.0
        if self.gvs_closed and self.rules.on("gvs_branch", x["names"], f"зона {zr.n}"):
            xt = out.tee(zr.cold.q_s or g.q)
            rg = self.gvs_branch(zr, xt, y, code, node, h_out)
        return max(rg, self.tail(out, code, g.pressure.dn, out.q or g.q, self.dest(zr, code), self.regs(zr)))

    def fire_height(self, f: FireZone) -> float:
        """Сколько места нужно ряду пожарной насосной ниже его оси."""
        x, g = self.r.x, f.group
        assert g is not None
        h = (max(g.n_work + g.n_res, 2) - 1 + (1 if f.jockey else 0)) * STEP
        if x["fire_lines"] == 2 or x["fire_heads"]:
            h += 14
        if x["fire_heads"]:
            h += 13 * x["fire_heads"]
        return h + 12

    def fire_dest(self, f: FireZone) -> str:
        sysm = self.d["fire"]["system"]
        t = {"joint": "В1 (В2) в объединённую сеть", "aupt": f"{f.code} в сеть АПТ и ВПВ"}.get(sysm, f"{f.code} к пожарным кранам")
        return t + (f", {f.title}" if f.title else "")

    def fire_net(self, f: FireZone, xc: float, y: float) -> float:
        """Напора сети хватает: отвод без насосов."""
        from .hydraulics import choose, pipe_from
        d, x, k, code = self.d, self.r.x, f.key, f.code
        node = f"Система {code}"
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, x["q_pk"], 3.0) or ps[-1]
        run = Run(self, xc, y, code, pp.dn, None, node, k, x["q_pk"])
        run.go(6)
        run.el(self.valve(k + ".v1", node, code, pp.dn))
        run.el(self.simple(k + ".chk", "KLAPAN_OBR", node, "Клапан обратный", code, pp.dn, kind="check"))
        run.tap(self.gauge(k + ".pg", node, code, d["tu"]["h_gar_fire"] - (d["bld"]["z_meter"] - d["tu"]["z_ref"]) - x["up_f"]))
        if x["fire_heads"]:
            run.to(max(run.x, xc + 80))
            xt = run.tee()
            self.dot(xt, y)
            self.heads(k, node, code, xc + 8, xt, y, pp.dn)
        self.text(f"{code}: насосы не нужны, Hтр={fmt(f.h_req, 1)} м, Hгар={fmt(d['tu']['h_gar_fire'], 1)} м", xc + 6, y + 21, HT)
        return self.tail(run, code, pp.dn, x["q_pk"], self.fire_dest(f))

    def fire(self, f: FireZone, xc: float, y: float) -> float:
        """Пожарная насосная: насосы, жокей, два трубопровода к насосам и от них, расходомер, патрубки ГМ-80."""
        d, x, g, k, code = self.d, self.r.x, f.group, f.key, f.code
        assert g is not None and g.pressure is not None and g.suction is not None
        h_in = (d["ps"]["tank_level"] or 0) if x["reservoir"] else x["h_in_fire"]
        out = self.group(g, xc, y, k, h_in, dry=False, jockey=f.jockey)
        xs, yl = self.unit
        xd, node, dn = out.x, g.title, g.pressure.dn
        out.go(2)
        out.tap(self.sensor(k + ".ps", node, code, "PS", "Реле давления, контроль выхода насоса на режим", at=h_in + g.h))
        if d["ps"]["unit"]:
            self.frame(xs - 2.4, yl - 10.9, out.x + 1, y + 19.6)
        right = 0.0
        if x["fire_test"]:
            xt = out.tee()
            self.dot(xt, y)
            dt = min(dn, 80)
            probe = "линия проверки расхода, обычно закрыта"
            self.pipe([(xt, y), (xt, y - 16)], code, dt, None, None, probe)
            t = Run(self, xt, y - 16, code, dt, None, node, k + ".test", None, probe)
            t.el(self.valve(k + ".tv", node, code, dt, "линия проверки расхода"))
            t.el(self.simple(k + ".tm", "RASHOD", node, "Расходомер для проверки проектного расхода", code, dt, kind="kip", params={"itype": "расходомер", "q": g.q}))
            t.go(4)
            self.pipe([(t.x, t.y), (t.x, t.y - 3)], code, dt, None, None, probe)
            self.s.marks.append(("VORONKA", t.x, t.y - 3, 0, {}))
            s = f"Проверка расхода DN{dt:g}, сброс в приямок"
            self.text(s, t.x + 4, t.y - 5)
            right = t.x + 4 + font.width(s, H)
        out.el(self.ctrl(k + ".ov", node, code, dn))
        out.tap(self.gauge(k + ".pgo", node, code, h_in + g.h))
        uu = d["fire"]["system"] == "aupt" and d["aupt"]["uu"]

        def control(r: Run, key: str) -> None:
            if f.prv_set is not None:
                r.el(self.prv(k + ".prv" + ("2" if r.y < y else ""), node, code, dn, f.prv_set, g.q, h_in + g.h, f.prv_dh))
                gauge = self.gauge(k + ".pgr" + ("2" if r.y < y else ""), node, code, min(h_in + g.h - (f.prv_dh or 0), f.prv_set))
                if r.y == y:
                    r.tap(gauge)
                if not uu:
                    r.el(self.ctrl(k + ".rv" + ("2" if r.y < y else ""), node, code, dn, "после регулятора"))
                if r.y < y:                                  # на нижней линии прибор правее: над регулятором — линия проверки расхода
                    r.go(6)
                    r.tap(gauge)
            if uu:
                r.el(self.simple(key, "UZEL_UPR", node, "Узел управления спринклерный водозаполненный", code, dn, kind="fire", params={"ftype": "узел управления"}))
                r.el(self.ctrl(key + "v", node, code, dn))
        control(out, k + ".uu1")
        dest = self.fire_dest(f)
        two, heads = x["fire_lines"] == 2, x["fire_heads"]
        right = max(right, self.tail(out, code, dn, g.q, dest))
        if not two and not heads:
            return right
        # нижний ряд: второй трубопровод к насосам и второй напорный
        y2 = yl - 14
        if two:
            self.second.append((y2, xc + 1.4, g.suction.dn, g.q))
            two_ = "второй трубопровод, рассчитан на полный расход"
            r = Run(self, xc + 1.4, y2, MAIN, g.suction.dn, None, node, k + ".in2", g.q, "второй трубопровод к пожарным насосам, рассчитан на полный расход")
            r.go(4)
            r.el(self.ctrl(k + ".sv2", node, MAIN, g.suction.dn))
            r.to(xs)
            self.pipe([(xs, y2), (xs, yl)], MAIN, g.suction.dn, None, g.q, r.note)
            self.dot(xs, yl)
        self.pipe([(xd, yl), (xd, y2)], code, dn, None, g.q, two_ if two else "линия патрубков для пожарных машин")
        self.dot(xd, yl)
        if two:
            r = Run(self, xd, y2, code, dn, None, node, k + ".out2", g.q, two_)
            r.go(4)
            r.el(self.ctrl(k + ".ov2", node, code, dn))
            control(r, k + ".uu2")
            right = max(right, self.tail(r, code, dn, g.q, "То же, вторая линия"))
        if heads:
            if two:
                self.dot(xd, y2)
            self.heads(k, node, code, xs + 6, xd, y2, dn)
        return right

    def heads(self, k: str, node: str, code: str, x0: float, x1: float, y: float, dn: float) -> None:
        """Патрубки для пожарных машин: головка снаружи, за стеной задвижка и обратный клапан, дальше — в напорную сеть (x1)."""
        n = self.r.x["fire_heads"]
        for i in range(n):
            yh = y - 13 * (i + 1)
            p = Run(self, x0, yh, code, 80, None, node, f"{k}.gm{i + 1}", None, "вода от пожарной машины")
            p.el(self.simple(f"{k}.gm{i + 1}", "GOLOVKA", node, "Головка соединительная ГМ-80 с заглушкой", code, 80, kind="fire", params={"ftype": "головка"}), pad=0)
            p.el(El(f"{k}.gw{i + 1}", "STENA", node, "", code, counted=False), pad=0)
            p.label("DN80", "к пожарной машине", 28)
            p.el(self.valve(f"{k}.gv{i + 1}", node, code, 80, "опломбировать открытым"))
            p.el(self.simple(f"{k}.gc{i + 1}", "KLAPAN_OBR", node, "Клапан обратный", code, 80, kind="check"))
            p.to(max(x1, p.x))
            if i < n - 1:
                self.dot(x1, yh)
        self.pipe([(x1, y), (x1, y - 13 * n)], code, dn, None, None, "вода от пожарных машин")

    def aupt(self, xc: float, y: float) -> float:
        d, x = self.d, self.r.x
        from .hydraulics import choose, pipe_from
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, d["aupt"]["q"], 3.0) or ps[-1]
        node = "Ответвление АУПТ"
        run = Run(self, xc, y, "В2", pp.dn, None, node, "aupt", d["aupt"]["q"])
        run.go(6)
        run.el(El("aupt.v1", "ZADVIZHKA", node, f"Задвижка DN{pp.dn:g} PN{self.pn:g}", "В2", pp.dn, self.pn, kind="valve", note="опломбировать открытой"))
        run.el(self.simple("aupt.chk", "KLAPAN_OBR", node, "Клапан обратный", "В2", pp.dn, kind="check"))
        if d["aupt"]["uu"]:
            run.el(self.simple("aupt.uu", "UZEL_UPR", node, "Узел управления спринклерный водозаполненный", "В2", pp.dn, kind="fire", params={"ftype": "узел управления"}))
            run.el(self.valve("aupt.v2", node, "В2", pp.dn))
        run.tap(self.gauge("aupt.pg", node, "В2", x.get("h_aupt")))
        self.text(f"АУПТ: требуется q={fmt(d['aupt']['q'] / LS, 1)} л/с, H={fmt(d['aupt']['h'], 1)} м. Место подключения подтверждает инженер", xc + 6, y + 21, HT)
        return self.tail(run, "В2", pp.dn, d["aupt"]["q"], "в сеть АУПТ" if d["aupt"]["uu"] else "к узлу управления АУПТ")

    def circ(self, xc: float, y: float) -> float:
        g = self.r.x["circ_group"]
        assert g.pressure is not None
        self.text("Т4 из системы ГВС", xc + 12, y + 8, HT)
        out = self.group(g, xc + 6, y, "circ", None, dry=False, src=True)
        out.tap(self.sensor("circ.te", g.title, "Т4", "TE", "Датчик температуры воды"))
        out.el(self.valve("circ.ov", g.title, "Т4", g.pressure.dn))
        return self.tail(out, "Т4", g.pressure.dn, g.q, f"Т4 в {self.d['gvs']['place'] or 'ИТП'}")

    def open_gvs(self, xc: float, y: float, code: str) -> float:
        from .hydraulics import choose, pipe_from
        q = self.r.flows["hot"].q_s if code == "Т3" else self.r.x["circ"]["q"]
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, q, 1.5) or ps[-1]
        node = f"Узел учёта {code}"
        k = "t3" if code == "Т3" else "t4"
        run = Run(self, xc + 6, y, code, pp.dn, q, node, k)
        self.text(f"{code}: {'ввод из тепловой сети (ИТП)' if code == 'Т3' else 'циркуляция из системы ГВС'}", xc + 6, y + 21, HT)
        run.label(f"{code} DN{pp.dn:g}", f"q={fmt(q / LS)} л/с", 26, arrow=True)
        run.el(self.valve(k + ".v1", node, code, pp.dn))
        run.el(self.simple(k + ".f", "FILTR", node, "Фильтр сетчатый", code, pp.dn, kind="filter"))
        run.tap(self.gauge(k + ".pg", node, code, None))
        run.tap(self.sensor(k + ".te", node, code, "TE", "Датчик температуры воды"))
        run.el(self.simple(k + ".m", "SCHETCHIK", node, "Счётчик горячей воды с импульсным выходом", code, pp.dn, kind="meter", note="марку согласовать с РСО"))
        run.el(self.simple(k + ".chk", "KLAPAN_OBR", node, "Клапан обратный", code, pp.dn, kind="check"))
        run.el(self.valve(k + ".v2", node, code, pp.dn))
        return self.tail(run, code, pp.dn, q, "Т3 к потребителям" if code == "Т3" else "Т4 в тепловую сеть")

    def drain(self, xc: float, y: float) -> float:
        node, ro = "Дренаж", self.d["room"]
        run = Run(self, xc + 6, y, "К", 50, None, node, "drain")
        size = self.d["room"]["pit_size"]
        self.text("Приямок" + (f" {size}" if size else ""), xc + 6, y + 6, HT)
        run.el(El("drain.pit", "PRIYAMOK", node, "", "К", counted=False), pad=0)
        low = Run(self, run.x - 8, y - DRAIN, "К", 50, None, node, "drain2")
        self.pipe([(low.x, y - 8), (low.x, low.y)], "К", 50)
        low.to(run.x)
        for r, k in ((run, ""), (low, "2")):               # рабочий и резервный: СП 30.13330.2020, п. 20.14 в редакции изм. № 4
            r.go(3)
            r.el(El(f"drain.p{k}", "NASOS", node, "Насос дренажный погружной с поплавковым выключателем", "К", 50, None, kind="drain", note="1 раб. + 1 рез." + ("" if ro["drain_q"] and ro["drain_h"] else ", подача и напор — по опросному листу"),
                    params={"position": "drain", "q": ro["drain_q"], "h_need": ro["drain_h"]}))
            r.el(self.simple(f"drain.chk{k}", "KLAPAN_OBR", node, "Клапан обратный", "К", 50, kind="check"))
            r.el(self.valve(f"drain.v{k}", node, "К", 50))
        xt = max(run.x, low.x) + 5                          # место для выноски крана
        run.to(xt)
        low.to(xt)
        self.pipe([(xt, low.y), (xt, y)], "К", 50)
        self.dot(xt, y)
        run.label("В систему канализации", "К DN50", 20, arrow=True, h=HT)
        return run.x

    # ------------------------------------------------------------ позиции и выноски
    def number(self) -> None:
        """Номера позиций по узлам; одинаковые элементы узла — одна позиция. Выноски — под элементом."""
        rows: dict[tuple, SpecRow] = {}
        for e in self.s.els:
            if not e.counted:
                continue
            k = (e.node, e.name, e.model, e.maker, e.note)
            if k not in rows:
                rows[k] = SpecRow("", e.node, e.name, " ".join(t for t in (e.model, e.doc) if t), e.code, e.maker, "шт.", 0, e.mass, e.note)
            rows[k].qty += 1
            rows[k].keys.append(e.key)
        nodes: list[str] = []
        for e in self.s.els:
            if e.counted and e.node not in nodes:
                nodes.append(e.node)
        kind = {"pump": 0, "drain": 0, "meter": 0, "wt": 0, "tank": 1, "evalve": 2, "prv": 2, "valve": 3, "check": 4, "filter": 4, "fire": 5, "": 5, "kip": 6}
        by_key = {e.key: e for e in self.s.els}
        ordered = sorted(rows.values(), key=lambda t: (nodes.index(t.node), kind.get(by_key[t.keys[0]].kind, 5)))
        for i, row in enumerate(ordered, 1):
            row.pos = str(i)
            for key in row.keys:
                by_key[key].pos = row.pos
        self.s.spec = ordered
        for e in self.s.els:
            if e.counted and e.block not in ("MANOMETR", "DATCHIK"):
                self.leader(e)

    def leader(self, e: El) -> None:
        x0, y0, x1, y1 = e.rect()
        w = font.width(e.pos, HT) + 0.8
        if e.rot:
            a, b = ((x0 + x1) / 2, (y0 + y1) / 2), (x1 + 3, (y0 + y1) / 2 + 3)
        elif e.block == "SPUSKNIK":
            a, b = (e.x, e.y - 5), (e.x + 2.6, e.y - 8.8)
        elif e.block == "GOLOVKA":                          # справа стена — выноска влево
            a, b = (e.x + 1, e.y - 1), (e.x - 1 - w, y0 - 6.2)
        elif e.block == "BAK":
            a, b = (e.x, e.y + 5), (e.x + 4.6, e.y + 10)
        elif e.block == "PRIYAMOK":
            a, b = (x0 + 8, y0 + 3), (x0 + 11, y0 - 5)
        else:
            a, b = ((x0 + min(x1, x0 + 6 if e.block != "NASOS" else x1)) / 2, e.y - 1), (0, 0)
            if e.block == "VODOPODG":
                a = (x1 - 6, y0 + 2)
            elif e.block == "REZERVUAR":                    # справа под ним вторая всасывающая линия
                a = (x0 + 6, y0 + 2)
            b = (a[0] + 2, y0 - 6.2)
        key = "c:" + e.key
        dx, dy = self.shift(key)
        b = (b[0] + dx, b[1] + dy)
        near = b if b[0] + w / 2 >= a[0] else (b[0] + w, b[1])         # полка увела влево — линия подходит к её правому концу
        self.s.lines.append(Line([a, near, (b[0] + w, b[1]) if near is b else b], "VYNOSKA"))
        self.s.marks.append(("UZEL_M", a[0], a[1], 0, {}))
        t = Txt(e.pos, b[0] + w / 2, b[1] + 0.7, HT, "BC", layer="VYNOSKA", id=key)
        self.s.txts.append(t)
        x0, y0, x1, y1 = t.rect()
        self.s.movs.append(Mov(key, f"Выноска поз. {e.pos}", (min(x0, b[0]), y0 - 0.7, max(x1, b[0] + w), y1)))


class Run:
    """Курсор вдоль горизонтальной трубы: ставит элементы один за другим и рисует трубу между ними."""

    def __init__(self, b: Builder, x: float, y: float, sysm: str, dn: float | None, q: float | None, node: str, chain: str, qf: float | None = None, note: str = ""):
        self.b, self.x, self.y, self.sysm, self.dn, self.q, self.node, self.chain, self.qf, self.note = b, x, y, sysm, dn, q, node, chain, qf, note
        b.s.chains[chain] = node

    def go(self, dx: float) -> None:
        if dx > 0:
            self.b.pipe([(self.x, self.y), (self.x + dx, self.y)], self.sysm, self.dn, self.q, self.qf, self.note)
            self.x += dx

    def to(self, x: float) -> None:
        self.go(x - self.x)

    def flow(self, q: float | None, qf: float | None = None, note: str = "") -> None:
        self.q, self.qf, self.note = q, qf, note

    def tee(self, *after: Any) -> float:
        """Тройник; after — расход за ним: обычный, при пожаре, пояснение."""
        self.go(3)
        x = self.x
        if after:
            self.flow(*after)
        self.go(3)
        return x

    def el(self, e: El, pad: float = GAP, then: str = "") -> El | None:
        """then — система за элементом: после насоса это уже напорная труба."""
        out: El | None = None
        if self.b.removed(e.key):
            self.go(2 * pad + SYMS[e.block].length)
            self.sysm = then or self.sysm
        else:
            self.go(pad)
            e.x, e.y = self.x, self.y
            e.params.setdefault("q", self.q or self.qf)
            out = self.b.put(e)
            self.x += SYMS[e.block].length
            self.sysm = then or self.sysm
            self.go(pad)
        self.extra(e.key)
        return out

    def tap(self, e: El, down: bool = False) -> None:
        if self.b.removed(e.key):
            self.go(2 * TAP)
        else:
            self.go(TAP)
            e.x, e.y = self.x, self.y
            self.b.put(e)
            h = e.params.get("h")
            if e.block == "MANOMETR" and h is not None:
                self.b.text(fmt(max(h, 0) / M_PER_MPA), self.x, self.y + 15.8, al="BC", key="p:" + e.key)
            self.go(TAP)
        self.extra(e.key)

    def extra(self, key: str) -> None:
        """Элементы, которые инженер добавил после этого."""
        for a in self.b.p.added:
            if a["after"] == key:
                s = SYMS[a["block"]]
                name = a.get("name") or s.title
                dn = self.dn
                e = El(a["key"], a["block"], self.node, f"{name} DN{dn:g} PN{self.b.pn:g}" if s.length and dn else name, self.sysm, dn if s.length else None, self.b.pn if s.length else None, added=True,
                       kind={"KRAN": "valve", "ZATVOR": "valve", "ZADVIZHKA": "valve", "KLAPAN_OBR": "check", "FILTR": "filter", "MANOMETR": "kip", "DATCHIK": "kip", "REG_DAVL": "prv", "SCHETCHIK": "meter", "VSTAVKA": "flex", "ZATVOR_K": "valve"}.get(a["block"], ""),
                       tag={"MANOMETR": "PG", "DATCHIK": "TE"}.get(a["block"], ""))
                self.el(e) if s.length else self.tap(e)

    def label(self, above: str, below: str, w: float, arrow: bool = False, h: float = H) -> None:
        x = self.x + (4 if arrow else 2)                       # перед хвостом — место для полки выноски
        w = max(w, font.width(above, h) + (7 if arrow else 4), font.width(below, H) + (7 if arrow else 4))
        self.b.text(above, x, self.y + 1.2, h)
        if below:
            self.b.text(below, x, self.y - 1.2, al="TL")
        self.go(w)
        if arrow or w > 25:
            self.b.s.marks.append(("STRELKA", self.x, self.y, 0, {}))


def overlaps(s: Scheme) -> list[tuple[str, str]]:
    """Наложения подписей и элементов друг на друга: появляются, если неудачно сдвинуть мышью."""
    def hit(a: tuple[float, ...], b: tuple[float, ...]) -> bool:
        return a[0] < b[2] - 0.05 and b[0] < a[2] - 0.05 and a[1] < b[3] - 0.05 and b[1] < a[3] - 0.05
    el = [(e.name or e.key, e.rect()) for e in s.els]
    tx = [(t.s, t.rect()) for t in s.txts]
    return [(a[0], b[0]) for g in (combinations(el, 2), combinations(tx, 2), product(el, tx)) for a, b in g if hit(a[1], b[1])]


def build(p: Project, r: Result, rules: Rules) -> Scheme:
    b = Builder(p, r, rules)
    b.db_pipes = r.x["db_pipes"]
    return b.build()
