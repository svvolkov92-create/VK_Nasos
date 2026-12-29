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
STEP, STEP_F = 20.0, 28.0          # шаг насосов на коллекторе: хозяйственных и пожарных — там между насосами затворы
MAIN = "В0"                        # водопровод до насосных установок и отводов зон
PITCH = 62.0                       # между линиями двух вводов
UP = 30.0                          # высота обводной линии счётчика
LOW = -26.0                        # нижняя магистраль В0; верхняя — на оси 0
LIFT = 22.0                        # всасывающий коллектор над верхней магистралью
CROSS = 1.6                        # разрыв трубы на пересечении без соединения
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
    line: str = ""                 # линия, на которой стоит; порядок элементов на ней — порядок в списке схемы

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


Row = tuple[Callable[[float, float], Any], str, str]                # рисование от левого края и оси всасывания, имя, заголовок


@dataclass
class Station:
    """Нарисованная насосная группа: насосы между двумя горизонтальными коллекторами."""
    x0: float                      # первая и последняя ветвь
    x1: float
    f0: float                      # граница установки
    f1: float
    y: float                       # коллекторы: всасывающий и напорный
    top: float
    out: Run                       # напорная труба вправо


class Builder:
    def __init__(self, p: Project, r: Result, rules: Rules):
        self.p, self.d, self.r, self.rules = p, p.data, r, rules
        self.s = Scheme()
        self.pn = float(p.data["pref"]["pn"])
        self.mod = "inlet"
        self.ids: dict[str, int] = {}
        self.taps: tuple[list[tuple[float, str]], list[tuple[float, str]]] = ([], [])      # отводы от верхней и нижней магистрали: x, модуль
        self.two = False               # магистралей две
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
        """Слева водомерный узел, вправо от него — магистрали В0, над ними рядом насосные группы. Остальное — под магистралями."""
        d, x = self.d, self.r.x
        n_in = int(d["inlet"]["count"])
        pipe, q = x["inlet_pipe"], x["q_in"]
        qf = self.with_fire(q)
        each = "каждый ввод рассчитан на полный расход" if n_in == 2 else ""
        mp = self.main_pipe()
        self.two = n_in == 2 or bool(x["reservoir"]) or x.get("fire_lines") == 2 and x["fire_pumped"]
        apart = n_in == 2 and not (x["reservoir"] or x["prv_main"] or x["wt"])          # нижняя магистраль — продолжение второго ввода
        x2 = 0.0
        if x["common_meter"]:
            x1, x2 = self.module("inlet", "Водомерный узел", self.common_node, apart, move=False)
        else:
            ends = [self.module("inlet" + (f"{k + 1}" if k else ""), "Водомерный узел" + (f", ввод {k + 1}" if n_in > 1 else ""), self.inlet, k, -k * PITCH, n_in, move=False) for k in range(n_in)]
            x1 = x2 = max(ends)
            if n_in == 2:
                for k, e in enumerate(ends):
                    self.pipe([(e, -k * PITCH), (x1 + 6, -k * PITCH)], MAIN, pipe.dn, q, qf, each)
                x1 += 6
                x2 = x1
                self.bridge("jumper", x1, 0.0, -PITCH, "Водомерный узел", (q, qf, each), bool(x["jumper"]))
                self.dot(x1, 0)
                if apart:
                    self.dot(x1, -PITCH)
        run = Run(self, x1, 0, MAIN, mp.dn, q, "Водомерный узел", "main", qf)
        run.label(f"{MAIN} DN{mp.dn:g}", f"q={fmt(q / LS)} л/с", 21)
        node = "Насосная"
        if x["prv_main"]:
            h = x["h_in_min"] + x["dh_wt"]                    # после регулятора при расчётном расходе
            run.el(self.prv("prv_main", "Водомерный узел", MAIN, mp.dn, x["prv_set"], q, h + x["dh_prv"] + x["cut"], x["dh_prv"] if x["prv_rec"] else None))
            run.tap(self.gauge("prv_main.pg", "Водомерный узел", MAIN, h))
            # запорную арматуру после регулятора (СП 30.13330.2020, п. 11.10) дают первые краны отводов: другой воды здесь нет
        run.node = node
        if x["wt"]:
            self.module("wt", "Водоподготовка", self.wt, run, move=False)
        rows, free = self.rows()
        at = x1 + 14
        spare = "вторая магистраль, рассчитана на полный расход"
        low: Run | None = None
        if x["reservoir"]:
            first = [t for t in rows if t[1] in self.direct]          # этим зонам хватает напора сети: их вода в резервуар не заходит
            if first:
                run.flow(*self.served({t[1] for t in rows}))
                run.go(4)
                for t in first:
                    at = self.place(t, max(at, run.x))
                left = {t[1] for t in rows}
                for xx, key in sorted(self.taps[0]):
                    run.to(max(xx, run.x))
                    self.dot(xx, 0)
                    left.discard(key)
                    run.flow(*self.served(left))
                self.taps[0].clear()
                run.go(4)
            run.el(self.valve("res.v", node, MAIN, mp.dn))
            tank = run.el(El("res", "REZERVUAR", node, "Резервуар с разрывом струи, с поплавковым клапаном и переливом", MAIN, kind="tank", note=x["tank"].text if x.get("tank") else ""))
            run.el(self.valve("res.v1", node, MAIN, mp.dn, "на всасывающей линии"))
            if tank:                                   # вторая всасывающая линия: СП 30.13330.2020, п. 13.24
                low = Run(self, tank.x + 22, LOW, MAIN, mp.dn, run.q, node, "res.2", run.qf, "вторая всасывающая линия, рассчитана на полный расход")
                self.pipe([(low.x, -10), (low.x, LOW)], MAIN, mp.dn, run.q, run.qf, low.note)
                low.el(self.valve("res.v2", node, MAIN, mp.dn, "на всасывающей линии"))
            rows = [t for t in rows if t[1] not in self.direct]
        keys = {t[1] for t in rows}
        if self.two and low is None:
            if apart:
                self.pipe([(x2, -PITCH), (x1 + 4, -PITCH), (x1 + 4, LOW)], MAIN, mp.dn, q, qf, each)
                low = Run(self, x1 + 4, LOW, MAIN, mp.dn, q, node, "main2", qf, each)
            else:
                xt = run.tee()
                self.dot(xt, 0)
                self.pipe([(xt, 0), (xt, LOW)], MAIN, mp.dn, q, qf, spare)
                low = Run(self, xt, LOW, MAIN, mp.dn, q, node, "main2", qf, spare)
        start = self.floor_x = run.x
        sep = 0.0
        fires = [k for k, t in enumerate(rows) if t[1].startswith("fire")]
        at = max(at, run.x + 2)
        for k, t in enumerate(rows):
            if self.two and k and fires and k == fires[0]:            # секционные затворы: пожарную часть можно отключить от хозяйственной
                sep, at = at + 2, at + 16
            at = self.place(t, at)
        end = max([run.x, *(a for a, _ in [*self.taps[0], *self.taps[1]])]) + 12
        run.flow(*self.served(keys))
        self.main_line(run, 0, start, sep, end)
        if low is not None:
            low.label(f"{MAIN} DN{mp.dn:g}", "вторая линия, рассчитана на полный расход", 40)
            self.main_line(low, 1, low.x, sep, end)
            self.bridge("ring", end, 0.0, LOW, node, (None, None, "перемычка магистралей, обычно закрыта"), True)
        elif not rows:
            run.label(f"{MAIN} в сеть", "", 24, arrow=True, h=HT)
        self.lower(free, 0.0 if n_in == 1 else x1 + 12, min(LOW if self.two else 0.0, -22.0 if x["wt"] and n_in == 1 else 0.0) - 14, max(end, x1 + 180))
        self.merge()
        self.apply_marks()
        self.number()
        return self.s

    def place(self, t: Row, at: float) -> float:
        """Рисует группу над магистралями и возвращает место для следующей. Сдвиг мышью соседей не двигает."""
        draw, key, title = t
        dx, dy = self.shift("m:" + key)
        dx = max(dx, self.floor_x - at)
        self.module(key, title, draw, at + dx, LIFT + max(dy, -6.0))
        return self.s.mods[-1].rect[2] - dx + 7

    floor_x = 0.0                          # левее группу не сдвинуть: там водомерный узел

    def main_line(self, run: Run, k: int, start: float, sep: float, end: float) -> None:
        """Магистраль: после каждого отвода расход меньше, перед пожарной частью — секционный затвор."""
        dn, node, note = run.dn or 0.0, "Насосная", run.note
        taps = sorted(self.taps[k])
        left = [key for _, key in taps]
        seen: set[str] = set()                                # второй отвод той же группы — её обводная линия
        done = not sep
        for xx, key in taps:
            if not done and xx > sep:
                run.to(max(sep, run.x))
                run.el(self.valve(f"main.s{k + 1}", node, MAIN, dn, "секционный на магистрали"))
                done = True
            run.to(xx)
            left.remove(key)
            seen.add(key)
            if left or self.two:
                self.dot(xx, run.y)
            more = set(left) - seen
            q, qf = self.served(more or set(left)) if left else (None, None)
            run.flow(q, qf, note if more else "к обводной линии, работает при отключённых насосах" if left else "перемычка магистралей, обычно закрыта")
        if self.two:
            run.to(end)

    def bridge(self, key: str, x: float, y0: float, y1: float, node: str, flow: tuple[Any, Any, str], valve: bool) -> None:
        """Вертикальная перемычка с затвором посередине."""
        dn, ym = self.main_pipe().dn, (y0 + y1) / 2
        if not valve or self.removed(key):
            self.pipe([(x, y0), (x, y1)], MAIN, dn, *flow)
            return
        v = El(key, "ZADVIZHKA", node, f"Задвижка DN{dn:g} PN{self.pn:g}", MAIN, dn, self.pn, kind="valve", note="на перемычке", rot=-90)
        if key == "ring":
            v = self.valve(key, node, MAIN, dn, "на перемычке магистралей")
            v.rot = -90
        v.x, v.y = x, ym + 3
        self.put(v)
        self.pipe([(x, y0), (x, ym + 3)], MAIN, dn, *flow)
        self.pipe([(x, ym - 3), (x, y1)], MAIN, dn, *flow)

    def lower(self, rows: list[Row], x0: float, top: float, right: float) -> None:
        """Узлы без связи с магистралью — полками под ней, слева направо."""
        x, y, low = x0, top, top
        for draw, key, title in rows:
            a = self.size(key)
            w = a[2] - a[0]
            if x > x0 and x + w > right:
                x, y = x0, low - 10
            dx, dy = self.shift("m:" + key)
            self.module(key, title, draw, x - a[0] + dx, y - a[3] + dy)
            x += w + 14
            low = min(low, y - (a[3] - a[1]))

    def size(self, key: str) -> tuple[float, float, float, float]:
        """Границы узла, нарисованного от нуля: рисуем на черновике."""
        b = Builder(self.p.on(self.p.data), self.r, self.rules)
        b.p.shifts = {}
        b.db_pipes = self.db_pipes
        next(t[0] for t in b.rows()[1] if t[1] == key)(0.0, 0.0)
        return b.s.bounds()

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

    def common_node(self, second: bool) -> tuple[float, float]:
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
            if k == 0 or second:                         # иначе вторую магистраль начинает общая труба — после регулятора или резервуара
                r.go(10)                                 # место для выноски затвора
        return runs[0].x, runs[1].x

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

    # ------------------------------------------------------------ группы над магистралями и узлы под ними
    def rows(self) -> tuple[list[Row], list[Row]]:
        """Что питается от магистралей (в порядке слева направо) и что от них не зависит."""
        out: list[Row] = []
        d, x = self.d, self.r.x
        self.direct = {f"zone{z.idx}" for z in self.r.zones if not z.pumped} | {f.key for f in x["fire_zones"] if not f.group} | {"aupt"}
        for zr in [z for z in self.r.zones if not z.pumped]:
            out.append((lambda a, b, z=zr: self.zone_net(z, a, b), f"zone{zr.idx}", f"Зона {zr.n}, от сети"))
        for zr in [z for z in self.r.zones if z.pumped]:
            assert zr.group is not None
            out.append((lambda a, b, z=zr: self.zone_pumps(z, a, b), f"zone{zr.idx}", f"Зона {zr.n}, насосы {zr.group.sysm}"))
        for f in x["fire_zones"]:
            if f.group:
                out.append((lambda a, b, f=f: self.fire(f, a, b), f.key, f"Пожарная группа {f.code}"))
            else:
                out.append((lambda a, b, f=f: self.fire_net(f, a, b), f.key, f"Отвод {f.code}"))
        if d["aupt"]["on"] and not (d["fire"]["on"] and d["fire"]["system"] == "aupt"):
            out.append((self.aupt, "aupt", "Отвод АУПТ"))
        self.direct &= {t[1] for t in out}
        free: list[Row] = []
        for zr in self.r.zones:
            if f"zone{zr.idx}.wm" in self.r.positions:
                free.append((lambda a, b, z=zr: self.zone_meter(z, a, b), f"wm{zr.idx}", f"Водомерный узел зоны {zr.n}"))
        if d["gvs"]["scheme"] == "open" and self.rules.on("gvs_open", x["names"], "ГВС"):
            free.append((lambda a, b: self.open_gvs(a, b, "Т3"), "t3", "Узел учёта Т3"))
            if x.get("circ"):
                free.append((lambda a, b: self.open_gvs(a, b, "Т4"), "t4", "Узел учёта Т4"))
        elif x.get("circ_group"):
            free.append((self.circ, "circ", "Циркуляция Т4"))
        if self.rules.on("drain", x["names"], "насосная"):
            free.append((self.drain, "drain", "Дренаж"))
        return out, free

    @property
    def gvs_closed(self) -> bool:
        return self.d["gvs"]["scheme"] == "closed"

    # ------------------------------------------------------------ подводы и стояки
    def feed(self, x: float, y: float, k: int, sysm: str, dn: float, flow: tuple[Any, ...], check: El | None = None) -> None:
        """Труба вверх от магистрали k (0 — верхняя, 1 — нижняя) до уровня y; мимо верхней — с разрывом. check — арматура перед уровнем y."""
        self.taps[k].append((x, self.mod))
        y0 = 0.0
        if k:
            self.pipe([(x, LOW), (x, -CROSS)], sysm, dn, *flow)
            self.s.gaps.append(((x, -CROSS), (x, CROSS)))
            y0 = CROSS
        run = Run(self, x, y0, sysm, dn, flow[0], self.mod, "", flow[1] if len(flow) > 1 else None, flow[2] if len(flow) > 2 else "", up=1)
        if check:
            run.to(y - GAP - SYMS[check.block].length - GAP)
            run.node = check.node
            run.el(check)
        run.to(y)

    def shelf(self, x: float, y: float, above: str, below: str = "", more: str = "", key: str = "dest") -> None:
        """Подпись стояка слева от него: полка, над ней назначение, под ней диаметр и расход."""
        key = f"t:{self.mod}:{key}"
        w = max(font.width(above, HT), font.width(below, H), font.width(more, H)) + 1
        dx, dy = self.shift(key)
        for t, yy, h, al in ((above, y + 1.2, HT, "BL"), (below, y - 1.2, H, "TL"), (more, y - 5.2, H, "TL")):
            if t:
                self.text(t, x - 2.5 - w, yy, h, al, key=key)
        self.s.lines.append(Line([(x, y), (x - 2.0 + dx, y + dy), (x - 2.0 - w + dx, y + dy)], "VYNOSKA"))

    def shelf_w(self, *ts: str) -> float:
        return max(font.width(ts[0], HT), *(font.width(t, H) for t in ts[1:])) + 5

    def riser(self, x: float, y: float, top: float, code: str, dn: float, flow: tuple[Any, ...]) -> None:
        """Стояк в сеть со стрелкой."""
        self.pipe([(x, y), (x, top)], code, dn, *flow)
        self.s.marks.append(("STRELKA", x, top, 90, {}))

    def header(self, x: float, y: float, right: float, *lines: str) -> float:
        """Название над группой: первая строка крупнее. Не шире места до стояка. Возвращает верх."""
        rows = [(a, HT if not i else H) for i, t in enumerate(lines) for a in font.wrap(t, HT if not i else H, max(right - x, 40.0))]
        for a, h in reversed(rows):
            self.text(a, x, y, h)
            y += h + 1.7
        return y

    def gvs_branch(self, zr: ZoneRes, xt: float, y: float, code: str, node: str, h: float, low: float) -> None:
        """Отвод на теплообменник ГВС после насосов зоны, со счётчиком на подпитке: стояк правее стояка зоны. low — ниже подпись не ставить."""
        from .hydraulics import choose, pipe_from
        q = zr.hot.q_s
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, q, 1.5) or ps[-1]
        k = f"zone{zr.idx}.gvs"
        run = Run(self, xt, y, code, pp.dn, q, node, k, up=1)
        run.go(3)
        run.el(self.valve(k + ".v1", node, code, pp.dn))
        run.el(self.simple(k + ".f", "FILTR", node, "Фильтр сетчатый", code, pp.dn, kind="filter"))
        gm = f"zone{zr.idx}.gm"
        if gm in self.r.positions:
            run.el(self.meter_el(k + ".m", gm, node, code))
        else:
            run.el(self.simple(k + ".m", "SCHETCHIK", node, "Счётчик холодной воды с импульсным выходом", code, pp.dn, kind="meter", note="на подпитке ГВС, марка по заданию ТМ"))
        run.el(self.simple(k + ".chk", "KLAPAN_OBR", node, "Клапан обратный", code, pp.dn, kind="check"))
        run.el(self.valve(k + ".v2", node, code, pp.dn))
        ys = max(run.y + 5, low)
        run.to(ys + 5)
        self.s.marks.append(("STRELKA", xt, run.y, 90, {}))
        self.shelf(xt, ys, f"На приготовление ГВС ({self.d['gvs']['place'] or 'ИТП'})", f"{code} DN{pp.dn:g}, q={fmt(q / LS)} л/с, H={fmt(h, 1)} м", key="gvs")
        self.r.x.setdefault("gvs_out", {})[zr.idx] = {"q": q, "h": h, "dn": pp.dn, "code": code}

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

    def outlet(self, zr: ZoneRes, out: Run, code: str, dn: float, h: float, x: float, top: float, *head: str) -> None:
        """Стояк зоны вверх, рядом с ним — отвод на ГВС. x — левый край группы: подписи за него не выходят."""
        texts = self.dest(zr, code), "", self.regs(zr)
        q = out.q or zr.q
        gvs = self.gvs_closed and self.rules.on("gvs_branch", self.r.x["names"], f"зона {zr.n}")
        q1 = (zr.cold.q_s or zr.q) if gvs else q
        below = f"{code} DN{dn:g}, q={fmt(q1 / LS)} л/с"
        out.to(max(out.x + 3, x + self.shelf_w(texts[0], below, texts[2])))
        xr, y = out.x, out.y
        yh = self.header(x, y + top, xr - 3, *head)
        ys = yh + (9 if texts[2] else 5)
        self.riser(xr, y, ys + 5, code, dn, (q1,))
        self.shelf(xr, ys, texts[0], below, texts[2])
        if gvs:
            self.dot(xr, y)
            self.pipe([(xr, y), (xr + 14, y)], code, dn, zr.hot.q_s)
            self.gvs_branch(zr, xr + 14, y, code, out.node, h, ys + 9)

    def zone_net(self, zr: ZoneRes, xc: float, y: float) -> None:
        d, x = self.d, self.r.x
        code = "В1" if len(d["zones"]) == 1 else f"В1.{zr.n}"
        node = f"Система {code}"
        from .hydraulics import choose, pipe_from
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, zr.q, 1.5) or ps[-1]
        self.feed(xc + 1, y, 0, code, pp.dn, (zr.q,))
        run = Run(self, xc + 1, y, code, pp.dn, zr.q, node, f"zone{zr.idx}")
        run.go(3)
        self.own_meter(zr, run)
        run.el(self.valve(f"zone{zr.idx}.v1", node, code, pp.dn))
        h = d["tu"]["h_gar"] - (d["bld"]["z_meter"] - d["tu"]["z_ref"]) - x["up"] - zr.dh_own
        if zr.prv:
            run.tap(self.gauge(f"zone{zr.idx}.pg0", node, code, h))
            run.el(self.prv(f"zone{zr.idx}.prv", node, code, pp.dn, zr.prv_set, zr.q, h, zr.prv_dh))
            run.el(self.valve(f"zone{zr.idx}.v2", node, code, pp.dn, "после регулятора"))
            h = min(h - (zr.prv_dh or 0), zr.prv_set)
        run.tap(self.gauge(f"zone{zr.idx}.pg", node, code, h))
        self.outlet(zr, run, code, pp.dn, h, xc + 2, 20.0, f"Зона {zr.n}: насосы не нужны", f"Hтр={fmt(zr.h_req, 1)} м, Hгар={fmt(d['tu']['h_gar'], 1)} м")

    def group(self, g: PumpGroup, run: Run, key: str, h_in: float | None, dry: bool = True, two: bool = False, jockey: PumpGroup | None = None) -> Station:
        """Насосы между двумя горизонтальными коллекторами: снизу всасывающий, сверху напорный. run — труба, подошедшая слева."""
        fire = g.fire
        valve = self.ctrl if fire else self.valve
        assert g.suction and g.pressure and g.branch
        node, y, unit = g.title, run.y, bool(self.d["ps"]["unit"])
        ch = self.r.positions[g.key].chosen if g.key in self.r.positions else None
        rec = ch.rec if ch else {}
        step = STEP_F if fire else STEP
        if unit:                                           # у комплектной установки гибкие вставки — на коллекторах, у насосов россыпью — в ветвях
            run.el(self.flex(key + ".vb1", node, run.sysm, g.suction.dn))
            run.go(3)
        f0 = run.x
        if dry:
            run.tap(self.sensor(key + ".ps", node, run.sysm, "PS", "Реле давления, защита от сухого хода", below=h_in))
        run.tap(self.gauge(key + ".pgs", node, run.sysm, h_in))
        run.go(4.5)
        x0, n = run.x, g.n_work + g.n_res
        q1 = g.q / g.n_work
        ends: list[Run] = []
        for i in range(n):
            back = "расход при включении резервного насоса" if i >= g.n_work else ""
            br = Run(self, x0 + i * step, y, run.sysm, g.branch.dn, None if fire else q1, node, f"{key}.{i + 1}", q1 if fire else None, back, up=1)
            br.el(valve(f"{key}.{i + 1}.v1", node, run.sysm, g.branch.dn))
            if not unit:
                br.el(self.flex(f"{key}.{i + 1}.vb1", node, run.sysm, g.branch.dn))
            self.text("раб." if i < g.n_work else "рез.", br.x + 5.2, br.y + GAP + 7.4, key=f"t:{key}.{i + 1}:role")
            br.el(El(f"{key}.{i + 1}.p", "NASOS", node, f"{'Насос' if g.key != 'circ' else 'Насос циркуляционный'}, Q={fmt(q1 / M3H, 1)} м³/ч, H={fmt(g.h, 1)} м, N={fmt(g.p_motor, 2, True) if g.p_motor else '—'} кВт",
                     g.sysm, rec.get("dn") or g.branch.dn, rec.get("pn"), rec.get("model", ""), rec.get("maker", ""), rec.get("doc") or "", mass=rec.get("mass"), kind="pump",
                     note=f"{g.n_work} раб., {g.n_res} рез.", params={"position": g.key, "q": q1, "h": g.h, "n": g.p_motor}), then=g.sysm)
            if not unit:
                br.el(self.flex(f"{key}.{i + 1}.vb2", node, g.sysm, g.branch.dn))
            br.el(self.simple(f"{key}.{i + 1}.chk", "KLAPAN_OBR", node, "Клапан обратный", g.sysm, g.branch.dn, kind="check"))
            br.tap(self.gauge(f"{key}.{i + 1}.pg", node, g.sysm, None if h_in is None else h_in + g.h))
            br.el(valve(f"{key}.{i + 1}.v2", node, g.sysm, g.branch.dn))
            br.go(2)
            ends.append(br)
        if jockey:
            ends.append(self.jockey_branch(jockey, key, node, run.sysm, x0 + n * step, y))
            n += 1
        top = max(a.y for a in ends)
        for br in ends:
            br.to(top)
        x1 = x0 + (n - 1) * step
        if n > 1:
            self.header_pipe(x0, y, step, [self.beyond(g, i, jockey, two) for i in range(n - 1)], run.sysm, g.suction.dn, node, f"{key}.sj" if fire else "")
            self.header_pipe(x0, top, step, [self.before(g, i, two) for i in range(n - 1)], g.sysm, g.pressure.dn, node, f"{key}.pj" if fire else "")
        for i in range(n):                                 # крайняя ветвь — тройник, только если коллектор идёт дальше
            if i < n - 1 or two:
                self.dot(x0 + i * step, y)
            if i or two:
                self.dot(x0 + i * step, top)
        self.slots = [x0 + i * step + (19.6 if fire else step / 2) for i in range(n - 1)]
        out = Run(self, x1, top, g.sysm, g.pressure.dn, None if fire else g.q, node, key + ".out", g.q if fire else None)
        return Station(x0, x1, f0, x1 + 16.5, y, top, out)

    def flex(self, key: str, node: str, sysm: str, dn: float) -> El:
        return self.simple(key, "VSTAVKA", node, "Вставка гибкая", sysm, dn, kind="flex")

    def hang(self, out: Run, e: El) -> None:
        """Прибор или бак — на напорный коллектор между насосами; мест нет — на трубу после него."""
        if not self.slots or self.removed(e.key):
            out.tap(e)
            return
        e.x, e.y = self.slots.pop(0), out.y
        self.put(e)
        out.extra(e.key)

    def close(self, g: PumpGroup, st: Station, key: str) -> None:
        """Граница установки, гибкая вставка и затвор на напорной трубе."""
        assert g.pressure
        node, out = g.title, st.out
        if self.d["ps"]["unit"]:
            out.to(max(st.f1, out.x + 2))
            st.f1 = out.x
            self.frame(st.f0, st.y - 4, st.f1, st.top + 15.5)
            out.el(self.flex(key + ".vb2", node, g.sysm, g.pressure.dn))
        else:
            out.to(max(st.x1 + 9, out.x))
        out.el((self.ctrl if g.fire else self.valve)(key + ".ov", node, g.sysm, g.pressure.dn))

    def right_feed(self, g: PumpGroup, st: Station, key: str, flow: tuple[Any, ...]) -> float:
        """Второй подвод: к правому концу всасывающего коллектора. Возвращает x стояка от нижней магистрали."""
        assert g.suction
        node, sysm = g.title, MAIN
        r = Run(self, st.x1, st.y, sysm, g.suction.dn, flow[0], node, key + ".in2", flow[1], flow[2])
        r.to(st.f1)
        if self.d["ps"]["unit"]:
            r.el(self.flex(key + ".vb3", node, sysm, g.suction.dn))
        r.el((self.ctrl if g.fire else self.valve)(key + ".sv2", node, sysm, g.suction.dn))
        return r.x

    def around(self, x: float, y0: float, top: float, key: str, node: str, code: str, dn: float, q: float, fire: bool) -> None:
        """Обводная линия мимо насосов: затвор и обратный клапан."""
        off = "обводная линия, работает при отключённых насосах"
        by = Run(self, x, y0, MAIN, dn, None if fire else q, node, key + ".by", q if fire else None, off, up=1)
        by.to(max(by.y, LIFT + 9))
        by.el((self.ctrl if fire else self.valve)(key + ".bv", node, MAIN, dn, "на обводной линии насосов"))
        by.el(self.simple(key + ".bchk", "KLAPAN_OBR", node, "Клапан обратный", MAIN, dn, kind="check", note="на обводной линии насосов"), then=code)
        self.text("Обводная линия", x + 3.9, max(by.y + 2, LIFT + 34), rot=90)
        by.to(top)
        self.dot(x, top)

    def pump_text(self, g: PumpGroup) -> tuple[str, str]:
        ch = self.r.positions[g.key].chosen if g.key in self.r.positions else None
        m = f"{ch.rec.get('maker', '')} {ch.rec.get('model', '')}".strip() if ch else ""
        return (f"{g.title}: {g.n_work} раб. + {g.n_res} рез., {m or 'марка не подобрана'}",
                f"Q={fmt(g.q / M3H, 1)} м³/ч, H={fmt(g.h, 1)} м, N={fmt(g.p_motor, 2, True)} кВт x {g.n_work + g.n_res}; пол {elev(self.d['bld']['z_pump'])}, ось насосов {elev(self.r.x['z_axis'])}")

    def beyond(self, g: PumpGroup, i: int, jockey: PumpGroup | None, two: bool) -> tuple[float | None, float | None, str]:
        """Расход всасывающего коллектора за ветвью i: на насосы, которые стоят дальше. Там остались одни резервные — расход включившихся."""
        n, q1 = g.n_work + g.n_res - i - 1, g.q / g.n_work
        work, note = g.n_work - i - 1, ""
        if two:                                                    # вода может войти с любого конца
            return (None, g.q, "расход, если вода входит с этой стороны") if g.fire else (g.q, None, "расход, если вода входит с этой стороны")
        if n <= 0:
            return (jockey.q if jockey else None), None, "ночной насос" if jockey and jockey.vfd else "жокей-насос"
        if work <= 0:
            work, note = min(n, g.n_work), "расход при включении резервного насоса"
        return (None, q1 * work, note) if g.fire else (q1 * work, None, note)

    def before(self, g: PumpGroup, i: int, two: bool) -> tuple[float | None, float | None, str]:
        """Расход напорного коллектора за ветвью i: от насосов, которые уже прошли."""
        q = g.q if two and g.fire else g.q / g.n_work * min(i + 1, g.n_work)
        note = "расход, если вода выходит с этой стороны" if two and g.fire else ""
        return (None, q, note) if g.fire else (q, None, note)

    def header_pipe(self, x: float, y: float, step: float, flows: list[tuple[float | None, float | None, str]], sysm: str, dn: float, node: str, key: str) -> None:
        """Коллектор между ветвями; key — ставить между насосами затворы, чтобы отключать их по одному."""
        for i, q in enumerate(flows):
            a, b = x + i * step, x + (i + 1) * step
            v = self.ctrl(f"{key}{i + 1}", node, sysm, dn, "между насосами") if key else None
            if v is None or self.removed(v.key):
                self.pipe([(a, y), (b, y)], sysm, dn, *q)
                continue
            v.x, v.y = a + 8, y
            self.put(v)
            self.pipe([(a, y), (v.x, y)], sysm, dn, *q)
            self.pipe([(v.x + 6, y), (b, y)], sysm, dn, *q)

    def jockey_branch(self, g: PumpGroup, key: str, node: str, insys: str, x: float, y: float) -> Run:
        assert g.branch
        ch = self.r.positions[g.key].chosen
        rec = ch.rec if ch else {}
        k, dn = key + ".j", g.branch.dn
        br = Run(self, x, y, insys, dn, g.q, node, k, None, "жокей-насос", up=1)
        br.el(self.valve(k + ".v1", node, insys, dn))
        self.text("ночной" if g.vfd else "жокей", br.x + 5.2, br.y + GAP + 6.2, key=f"t:{k}:role")
        br.el(El(k + ".p", "NASOS_J", node, f"{'Ночной насос' if g.vfd else 'Жокей-насос'}, Q={fmt(g.q / M3H, 1)} м³/ч, H={fmt(g.h, 1)} м, N={fmt(g.p_motor, 2, True) if g.p_motor else '—'} кВт", g.sysm, rec.get("dn") or dn, rec.get("pn"), rec.get("model", ""), rec.get("maker", ""),
                 rec.get("doc") or "", mass=rec.get("mass"), kind="pump", params={"position": g.key, "q": g.q, "h": g.h, "n": g.p_motor}), then=g.sysm)
        br.el(self.simple(k + ".chk", "KLAPAN_OBR", node, "Клапан обратный", g.sysm, dn, kind="check"))
        br.el(self.valve(k + ".v2", node, g.sysm, dn))
        return br

    def frame(self, x0: float, y0: float, x1: float, y1: float) -> None:
        self.s.lines.append(Line([(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)], "GRANITSA"))

    def zone_pumps(self, zr: ZoneRes, xc: float, y: float) -> None:
        x, g = self.r.x, zr.group
        assert g is not None and g.pressure is not None and g.suction is not None
        key = f"zone{zr.idx}"
        h_in = (self.d["ps"]["tank_level"] or 0) if x["reservoir"] else x["h_in_min"]
        node, code = g.title, g.sysm
        self.feed(xc + 1, y, 0, MAIN, g.suction.dn, (g.q,))
        run = Run(self, xc + 1, y, MAIN, g.suction.dn, g.q, node, key)
        self.own_meter(zr, run)
        run.el(self.valve(key + ".sv", node, MAIN, g.suction.dn))
        st = self.group(g, run, key, h_in, two=self.two, jockey=zr.small)
        out = st.out
        v = f"{fmt(g.tank_v * 1000, 0)} л" if g.tank_v else "объём по данным изготовителя установки"
        self.hang(out, El(key + ".tank", "BAK", node, f"Бак мембранный, {v}", code, kind="tank", params={"v": g.tank_v}))
        if g.vfd:
            self.hang(out, self.sensor(key + ".pt", node, code, "PT", "Датчик давления 4–20 мА для частотного регулирования", top=max(h_in + g.dead, zr.h_out)))
        else:
            self.hang(out, self.sensor(key + ".ps2", node, code, "PS", "Реле давления, включение насосов", at=zr.h_out))
        self.close(g, st, key)
        spare = (g.q, None, "второй подвод к насосам, рассчитан на полный расход")
        xb = out.x + 4
        if self.two:
            r2 = self.right_feed(g, st, key, spare)
            xb = max(xb, r2 + 5)
            self.pipe([(r2, y), (xb, y)], MAIN, g.suction.dn, *spare)
            self.feed(xb, y, 1, MAIN, g.suction.dn, spare)
        if x["ps_bypass"]:
            if self.two:
                self.dot(xb, y)
            else:
                self.taps[0].append((xb, key))
            self.around(xb, y if self.two else 0.0, st.top, key, node, code, g.pressure.dn, g.q, False)
            out.to(xb)
        h_out = zr.h_out
        if zr.prv:
            out.tap(self.gauge(key + ".pg0", node, code, zr.h_out))
            out.el(self.prv(key + ".prv", node, code, g.pressure.dn, zr.prv_set, g.q, zr.h_out, zr.prv_dh))
            out.el(self.valve(key + ".ov2", node, code, g.pressure.dn, "после регулятора"))
            h_out = min(zr.h_out - (zr.prv_dh or 0), zr.prv_set)
        out.tap(self.gauge(key + ".pgo", node, code, h_out))
        self.outlet(zr, out, code, g.pressure.dn, h_out, st.f0, 19.5, *self.pump_text(g))

    def fire_dest(self, f: FireZone) -> str:
        sysm = self.d["fire"]["system"]
        t = {"joint": "В1 (В2) в объединённую сеть", "aupt": f"{f.code} в сеть АПТ и ВПВ"}.get(sysm, f"{f.code} к пожарным кранам")
        return t + (f", {f.title}" if f.title else "")

    def fire_net(self, f: FireZone, xc: float, y: float) -> None:
        """Напора сети хватает: отвод без насосов."""
        from .hydraulics import choose, pipe_from
        d, x, k, code = self.d, self.r.x, f.key, f.code
        node = f"Система {code}"
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, x["q_pk"], 3.0) or ps[-1]
        flow = (None, x["q_pk"])
        n = x["fire_heads"]
        xa = xc + (66 if n else 1)
        self.feed(xa, y, 0, code, pp.dn, flow)
        run = Run(self, xa, y, code, pp.dn, None, node, k, x["q_pk"])
        run.el(self.valve(k + ".v1", node, code, pp.dn))
        run.el(self.simple(k + ".chk", "KLAPAN_OBR", node, "Клапан обратный", code, pp.dn, kind="check"))
        run.tap(self.gauge(k + ".pg", node, code, d["tu"]["h_gar_fire"] - (d["bld"]["z_meter"] - d["tu"]["z_ref"]) - x["up_f"]))
        dest, below = self.fire_dest(f), f"{code} DN{pp.dn:g}, q={fmt(x['q_pk'] / LS)} л/с"
        run.to(max(run.x + 3, xa + self.shelf_w(dest, below)))
        yh = self.header(xa + 1, y + 20, run.x - 3, f"{code}: насосы не нужны", f"Hтр={fmt(f.h_req, 1)} м, Hгар={fmt(d['tu']['h_gar_fire'], 1)} м")
        if n:
            yh = max(yh, y + 38 + 13 * n)
            self.heads(k, node, code, xc + 8, run.x, y + 36, pp.dn)
            for i in range(n):
                self.dot(run.x, y + 36 + 13 * i)
        self.riser(run.x, y, yh + 8, code, pp.dn, flow)
        self.shelf(run.x, yh + 3, dest, below)

    def fire(self, f: FireZone, xc: float, y: float) -> None:
        """Пожарная насосная: насосы и жокей, по два подвода и вывода, обводная линия, расходомер, патрубки ГМ-80."""
        d, x, g, k, code = self.d, self.r.x, f.group, f.key, f.code
        assert g is not None and g.pressure is not None and g.suction is not None
        h_in = (d["ps"]["tank_level"] or 0) if x["reservoir"] else x["h_in_fire"]
        node, dn, ds = g.title, g.pressure.dn, g.suction.dn
        two, n, flow = x["fire_lines"] == 2, x["fire_heads"], (None, g.q)
        unit = bool(d["ps"]["unit"])
        back = "отделяет В2 от В0"
        xa = xc + (88 if n else 1)
        self.feed(xa, y, 0, MAIN, ds, flow, self.simple(k + ".sc", "KLAPAN_OBR", node, "Клапан обратный", MAIN, ds, kind="check", note=back))
        run = Run(self, xa, y, MAIN, ds, None, node, k, g.q)
        run.go(5)                                            # место для выноски обратного клапана
        run.el(self.ctrl(k + ".sv", node, MAIN, ds))
        run.go(19 if two and unit else 3)                    # место для левого вывода над этой трубой
        st = self.group(g, run, k, h_in, dry=False, two=two, jockey=f.jockey)
        out = st.out
        if f.jockey:
            self.hang(out, El(k + ".j.tank", "BAK", node, f"Бак мембранный, {fmt((f.jockey.tank_v or 0) * 1000, 0)} л", code, kind="tank", params={"v": f.jockey.tank_v}))
            self.hang(out, self.sensor(k + ".j.ps", node, code, "PS", "Реле давления, включение насосов", at=(h_in or 0) + f.jockey.h))
        self.hang(out, self.sensor(k + ".ps", node, code, "PS", "Реле давления, контроль выхода насоса на режим", at=h_in + g.h))
        self.close(g, st, k)
        spare = (None, g.q, "второй подвод к пожарным насосам, рассчитан на полный расход")
        xb = out.x + 4
        if two:
            r2 = self.right_feed(g, st, k, spare)
            xb = max(xb, r2 + 5)
            self.pipe([(r2, y), (xb, y)], MAIN, ds, *spare)
            self.feed(xb, y, 1, MAIN, ds, spare, self.simple(k + ".sc2", "KLAPAN_OBR", node, "Клапан обратный", MAIN, ds, kind="check", note=back))
        if x["fire_bypass"]:
            if two:
                self.dot(xb, y)
            else:
                self.taps[0].append((xb, k))
            self.around(xb, y if two else 0.0, st.top, k, node, code, dn, g.q, True)
            out.to(xb)
        uu = d["fire"]["system"] == "aupt" and d["aupt"]["uu"]

        def control(r: Run, s: str) -> None:
            """Регулятор и узел управления на стояке; s — «2» у второго вывода."""
            r.go(4)
            r.tap(self.gauge(k + ".pgo" + s, node, code, h_in + g.h))
            if f.prv_set is not None:
                r.el(self.prv(k + ".prv" + s, node, code, dn, f.prv_set, g.q, h_in + g.h, f.prv_dh))
                r.tap(self.gauge(k + ".pgr" + s, node, code, min(h_in + g.h - (f.prv_dh or 0), f.prv_set)))
                if not uu:
                    r.el(self.ctrl(k + ".rv" + s, node, code, dn, "после регулятора"))
            if uu:
                r.el(self.simple(f"{k}.uu{s or 1}", "UZEL_UPR", node, "Узел управления спринклерный водозаполненный", code, dn, kind="fire", params={"ftype": "узел управления"}))
                r.el(self.ctrl(f"{k}.uu{s or 1}v", node, code, dn))
        out.go(4)
        xr, top = out.x, st.top
        a = Run(self, xr, top, code, dn, None, node, k + ".r1", g.q, "весь расход идёт по любой из двух линий" if two else "", up=1)
        control(a, "")
        left = st.f0 - 4 if unit else st.x0 - 6
        risers = [a]
        pipe_l = Run(self, st.x0, top, code, dn, None, node, "", g.q, a.note)          # от левого конца коллектора — влево
        if two:
            if unit:
                left -= 2 * (6 + 2 * GAP) + 3
                vx = st.f0 - GAP - 9
                for e, xx in ((self.flex(k + ".vb4", node, code, dn), vx), (self.ctrl(k + ".ov2", node, code, dn), vx - 6 - 2 * GAP)):
                    if not self.removed(e.key):
                        e.x, e.y = xx, top
                        self.put(e)
                        pipe_l.back(xx + 6)
                        pipe_l.skip(-6)
            pipe_l.back(left)
            b = Run(self, left, top, code, dn, None, node, k + ".r2", g.q, a.note, up=1)
            if not unit:
                b.el(self.ctrl(k + ".ov2", node, code, dn))
            control(b, "2")
            risers.append(b)
        dest = self.fire_dest(f)
        below = f"{code} DN{dn:g}, q={fmt(g.q / LS)} л/с" + (" — по любой из двух линий" if two else "")
        hx = left + 17 if two else st.f0
        yh = self.header(hx, top + 19.5, xr - 8, *self.pump_text(g))
        yt = max(yh + 4, *(r.y + 2 for r in risers))
        for r in risers:
            r.to(yt + 9)
            self.s.marks.append(("STRELKA", r.x, r.y, 90, {}))
        if two:
            w = self.shelf_w(dest, below)
            self.shelf(xr, yt + 3, dest, below)
            if xr - w > left + 1:
                self.s.lines.append(Line([(xr - w + 0.6, yt + 3), (left, yt + 3)], "VYNOSKA"))
        else:
            out_w = self.shelf_w(dest, below)
            self.shelf(xr, yt + 3, dest, below) if xr - out_w > xc else self.text(dest, xr + 2, yt + 3, HT)
        if x["fire_test"]:
            self.dot(xr, top)
            dt = min(dn, 80)
            probe = (None, None, "линия проверки расхода, обычно закрыта")
            xt = xr + 14
            self.pipe([(xr, top), (xt, top), (xt, top - 22)], code, dt, *probe)
            t = Run(self, xt, top - 22, code, dt, None, node, k + ".test", None, probe[2])
            t.el(self.valve(k + ".tv", node, code, dt, "линия проверки расхода"))
            t.el(self.simple(k + ".tm", "RASHOD", node, "Расходомер для проверки проектного расхода", code, dt, kind="kip", params={"itype": "расходомер", "q": g.q}))
            t.go(4)
            self.pipe([(t.x, t.y), (t.x, t.y - 3)], code, dt, *probe)
            self.s.marks.append(("VORONKA", t.x, t.y - 3, 0, {}))
            self.text(f"Проверка расхода DN{dt:g},", xt + 1, t.y - 14)
            self.text("сброс в приямок", xt + 1, t.y - 18)
        if n:                                                # вода от пожарных машин: к насосам и мимо них
            xh = xc + 64
            y1 = y + 28
            wet = "вода от пожарной машины"
            tie = Run(self, xh, top, code, 80, None, node, k + ".gd", None, wet)
            tie.el(self.ctrl(k + ".gdv", node, code, 80, "от патрубков ГМ-80 в напорный коллектор"))
            tie.el(self.simple(k + ".gdc", "KLAPAN_OBR", node, "Клапан обратный", code, 80, kind="check", note="от патрубков ГМ-80"))
            x_to = left if two else st.x0
            self.pipe([(tie.x, top), (x_to, top)], code, 80, None, None, wet)
            self.dot(x_to, top)
            down = Run(self, xh, y1, code, 80, None, node, k + ".gs", None, wet, up=-1)
            down.el(self.ctrl(k + ".gsv", node, code, 80, "от патрубков ГМ-80 к насосам"))
            down.el(self.simple(k + ".gsc", "KLAPAN_OBR", node, "Клапан обратный", code, 80, kind="check", note="от патрубков ГМ-80"), then=MAIN)
            down.to(y)
            self.pipe([(xh, y), (xa, y)], MAIN, 80, None, None, wet)
            self.dot(xa, y)
            self.heads(k, node, code, xc + 8, xh, y1, 80, top)

    def heads(self, k: str, node: str, code: str, x0: float, x1: float, y: float, dn: float, top: float | None = None) -> None:
        """Патрубки для пожарных машин: головка снаружи, за стеной задвижка и обратный клапан, дальше — в вертикаль x1. y — нижний ряд, top — куда вертикаль приходит ещё."""
        n = self.r.x["fire_heads"]
        rows = [y + 13 * i for i in range(n)]
        for i, yh in enumerate(reversed(rows)):
            p = Run(self, x0, yh, code, 80, None, node, f"{k}.gm{i + 1}", None, "вода от пожарной машины")
            p.el(self.simple(f"{k}.gm{i + 1}", "GOLOVKA", node, "Головка соединительная ГМ-80 с заглушкой", code, 80, kind="fire", params={"ftype": "головка"}), pad=0)
            p.el(El(f"{k}.gw{i + 1}", "STENA", node, "", code, counted=False), pad=0)
            p.label("DN80", "к машине", 16)
            p.el(self.valve(f"{k}.gv{i + 1}", node, code, 80, "опломбировать открытым"))
            p.el(self.simple(f"{k}.gc{i + 1}", "KLAPAN_OBR", node, "Клапан обратный", code, 80, kind="check"))
            p.to(max(x1, p.x))
        if top is None:
            return
        ys = sorted({*rows, top})
        self.pipe([(x1, ys[0]), (x1, ys[-1])], code, dn, None, None, "вода от пожарных машин")
        for yh in ys[1:-1]:
            self.dot(x1, yh)
        if ys[0] != top:
            self.dot(x1, ys[0])

    def aupt(self, xc: float, y: float) -> None:
        d, x = self.d, self.r.x
        from .hydraulics import choose, pipe_from
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, d["aupt"]["q"], 3.0) or ps[-1]
        node = "Ответвление АУПТ"
        flow = (None, d["aupt"]["q"])
        self.feed(xc + 1, y, 0, "В2", pp.dn, flow)
        run = Run(self, xc + 1, y, "В2", pp.dn, None, node, "aupt", d["aupt"]["q"])
        run.el(El("aupt.v1", "ZADVIZHKA", node, f"Задвижка DN{pp.dn:g} PN{self.pn:g}", "В2", pp.dn, self.pn, kind="valve", note="опломбировать открытой"))
        run.el(self.simple("aupt.chk", "KLAPAN_OBR", node, "Клапан обратный", "В2", pp.dn, kind="check"))
        if d["aupt"]["uu"]:
            run.el(self.simple("aupt.uu", "UZEL_UPR", node, "Узел управления спринклерный водозаполненный", "В2", pp.dn, kind="fire", params={"ftype": "узел управления"}))
            run.el(self.valve("aupt.v2", node, "В2", pp.dn))
        run.tap(self.gauge("aupt.pg", node, "В2", x.get("h_aupt")))
        dest, below = "в сеть АУПТ" if d["aupt"]["uu"] else "к узлу управления АУПТ", f"В2 DN{pp.dn:g}, q={fmt(d['aupt']['q'] / LS)} л/с"
        run.to(max(run.x + 3, xc + 2 + self.shelf_w(dest, below)))
        yh = self.header(xc + 2, y + 20, run.x - 3, f"АУПТ: q={fmt(d['aupt']['q'] / LS, 1)} л/с, H={fmt(d['aupt']['h'], 1)} м", "Место подключения подтверждает инженер")
        self.riser(run.x, y, yh + 8, "В2", pp.dn, flow)
        self.shelf(run.x, yh + 3, dest, below)

    def circ(self, xc: float, y: float) -> None:
        g = self.r.x["circ_group"]
        assert g.pressure is not None and g.suction is not None
        node = g.title
        run = Run(self, xc, y, g.sysm, g.suction.dn, g.q, node, "circ")
        run.label("Т4 из системы ГВС", f"{g.sysm} DN{g.suction.dn:g}, q={fmt(g.q / LS)} л/с", 26, arrow=True)
        run.el(self.valve("circ.sv", node, g.sysm, g.suction.dn))
        run.el(self.simple("circ.f", "FILTR", node, "Фильтр сетчатый", g.sysm, g.suction.dn, kind="filter"))
        st = self.group(g, run, "circ", None, dry=False)
        self.hang(st.out, self.sensor("circ.te", node, "Т4", "TE", "Датчик температуры воды"))
        self.close(g, st, "circ")
        self.header(st.f0, st.top + 19.5, st.out.x + 40, *self.pump_text(g))
        self.tail(st.out, "Т4", g.pressure.dn, g.q, f"Т4 в {self.d['gvs']['place'] or 'ИТП'}")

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
            xm = e.x + 2.0 if e.block in ("REG_DAVL", "ZATVOR_M") else x1          # справа от стояка, вровень с элементом: выше — место прибора
            a, b = (e.x, (y0 + y1) / 2), (xm + 2.6, (y0 + y1) / 2 - 2)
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
    """Курсор вдоль трубы: ставит элементы один за другим и рисует трубу между ними. up: 0 — вправо, 1 — вверх, −1 — вниз."""

    def __init__(self, b: Builder, x: float, y: float, sysm: str, dn: float | None, q: float | None, node: str, chain: str, qf: float | None = None, note: str = "", up: int = 0):
        self.b, self.x, self.y, self.sysm, self.dn, self.q, self.node, self.chain, self.qf, self.note, self.up = b, x, y, sysm, dn, q, node, chain, qf, note, up
        if chain:
            b.s.chains[chain] = node

    def skip(self, d: float) -> None:
        """Сдвинуться без трубы: место элемента."""
        self.x, self.y = (self.x, self.y + d * self.up) if self.up else (self.x + d, self.y)

    def go(self, dx: float) -> None:
        if dx > 0:
            a = self.x, self.y
            self.skip(dx)
            self.b.pipe([a, (self.x, self.y)], self.sysm, self.dn, self.q, self.qf, self.note)

    def to(self, v: float) -> None:
        """До координаты: x у горизонтальной трубы, y у вертикальной."""
        self.go((v - self.y) * self.up if self.up else v - self.x)

    def back(self, x: float) -> None:
        """Труба влево до x."""
        if x < self.x - 1e-9:
            self.b.pipe([(x, self.y), (self.x, self.y)], self.sysm, self.dn, self.q, self.qf, self.note)
            self.x = x

    def flow(self, q: float | None, qf: float | None = None, note: str = "") -> None:
        self.q, self.qf, self.note = q, qf, note

    def tee(self, *after: Any) -> float:
        """Тройник; after — расход за ним: обычный, при пожаре, пояснение."""
        self.go(3)
        x = self.x if not self.up else self.y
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
            e.x, e.y, e.rot, e.line = self.x, self.y, 90 * self.up, self.chain
            e.params.setdefault("q", self.q or self.qf)
            out = self.b.put(e)
            self.skip(SYMS[e.block].length)
            self.sysm = then or self.sysm
            self.go(pad)
        self.extra(e.key)
        return out

    def tap(self, e: El, down: bool = False) -> None:
        if self.b.removed(e.key):
            self.go(2 * TAP)
        else:
            self.go(TAP)
            e.x, e.y, e.line = self.x, self.y, self.chain
            e.rot = -90 if self.up else 0                      # на стояке прибор стоит сбоку
            self.b.put(e)
            h = e.params.get("h")
            if e.block == "MANOMETR" and h is not None:
                at = (self.x + 10, self.y + 5.6) if self.up else (self.x, self.y + 15.8)
                self.b.text(fmt(max(h, 0) / M_PER_MPA), *at, al="BC", key="p:" + e.key)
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
