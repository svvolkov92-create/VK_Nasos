"""Единая модель схемы: элементы, участки труб и раскладка на листе (ТЗ, разделы 2 и 6).

Чертёж, спецификация, опросные листы и задания берут данные отсюда. Координаты — мм на листе, ось Y вверх.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import combinations, product
from typing import Any

from . import font
from .project import Project
from .result import PumpGroup, Result, ZoneRes
from .rules import Rules
from .ugo import SYMS
from .units import LS, M3H, M_PER_MPA, elev, fmt

Pt = tuple[float, float]
GAP, TAP = 2.6, 5.5                # поле вокруг элемента на трубе и вокруг прибора
STEP = 27.0                        # шаг ветвей насосов
UP = 30.0                          # высота обводной линии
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
    """Участок трубы: ребро графа."""
    pts: list[Pt]
    sysm: str
    dn: float | None = None
    q: float | None = None
    mod: str = ""                  # модуль схемы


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

    def bounds(self) -> tuple[float, float, float, float]:
        rs = [e.rect() for e in self.els] + [t.rect() for t in self.txts]
        for ln in [s.pts for s in self.segs] + [a.pts for a in self.lines]:
            xs, ys = [p[0] for p in ln], [p[1] for p in ln]
            rs.append((min(xs), min(ys), max(xs), max(ys)))
        return min(r[0] for r in rs), min(r[1] for r in rs), max(r[2] for r in rs), max(r[3] for r in rs)

    def el(self, key: str) -> El | None:
        return next((e for e in self.els if e.key == key), None)


Row = tuple[float, float, Callable[[float, float], float], str, str]


class Builder:
    def __init__(self, p: Project, r: Result, rules: Rules):
        self.p, self.d, self.r, self.rules = p, p.data, r, rules
        self.s = Scheme()
        self.pn = float(p.data["pref"]["pn"])
        self.mod = "inlet"
        self.ids: dict[str, int] = {}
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

    def pipe(self, pts: list[Pt], sysm: str, dn: float | None = None, q: float | None = None) -> None:
        self.s.segs.append(Seg(pts, sysm, dn, q, self.mod))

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

    def simple(self, key: str, block: str, node: str, name: str, sysm: str, dn: float, **k: Any) -> El:
        return El(key, block, node, f"{name} DN{dn:g} PN{self.pn:g}", sysm, dn, self.pn, **k)

    def gauge(self, key: str, node: str, sysm: str, h: float | None) -> El:
        top = (h or 0) / M_PER_MPA * 1.5                      # рабочее давление — до 2/3 шкалы
        rng = next((a for a in (0.6, 1.0, 1.6, 2.5) if a >= top), 2.5)
        return El(key, "MANOMETR", node, f"Манометр показывающий 0–{fmt(rng, 1)} МПа, кл. 1,5, с краном трёхходовым", sysm, kind="kip", tag="PG",
                  doc="ГОСТ 2405-88", params={"h": h, "range": rng})

    def sensor(self, key: str, node: str, sysm: str, tag: str, name: str) -> El:
        return El(key, "DATCHIK", node, name, sysm, kind="kip", tag=tag)

    # ------------------------------------------------------------ узлы
    def build(self) -> Scheme:
        d, x = self.d, self.r.x
        n_in = int(d["inlet"]["count"])
        pitch = 60.0
        ends = [self.module("inlet" + (f"{k + 1}" if k else ""), "Водомерный узел" + (f", ввод {k + 1}" if n_in > 1 else ""), self.inlet, k, -k * pitch, n_in, move=False) for k in range(n_in)]
        x1 = max(ends)
        pipe, q = x["inlet_pipe"], x["q_in"]
        mp = self.main_pipe()
        if n_in == 2:
            for k, e in enumerate(ends):
                self.pipe([(e, -k * pitch), (x1 + 6, -k * pitch)], "В1", pipe.dn, q)
            x1 += 6
            ym = -pitch / 2
            v = El("jumper", "ZADVIZHKA", "Водомерный узел", f"Задвижка DN{mp.dn:g} PN{self.pn:g}", "В1", mp.dn, self.pn, kind="valve", note="на перемычке", rot=-90)
            if x["jumper"] and not self.removed("jumper"):
                v.x, v.y = x1, ym + 3
                self.put(v)
                self.pipe([(x1, 0), (x1, ym + 3)], "В1", mp.dn, q)
                self.pipe([(x1, ym - 3), (x1, -pitch)], "В1", mp.dn, q)
            else:
                self.pipe([(x1, 0), (x1, -pitch)], "В1", mp.dn, q)
            self.dot(x1, 0)
        run = Run(self, x1, 0, "В1", mp.dn, q, "Водомерный узел", "main")
        run.label(f"В1 DN{mp.dn:g}", f"q={fmt(q / LS)} л/с", 21)
        node = "Насосная"
        if x["prv_main"]:
            run.node = "Водомерный узел"
            run.el(self.simple("prv_main", "REG_DAVL", "Водомерный узел", "Регулятор давления «после себя»", "В1", mp.dn, kind="prv", params={"p_out": 45.0}))
            run.tap(self.gauge("prv_main.pg", "Водомерный узел", "В1", x["h_in_max"]))
        if x["wt"]:
            self.module("wt", "Водоподготовка", self.wt, run, move=False)
        if x["reservoir"]:
            run.el(self.valve("res.v", node, "В1", mp.dn))
            run.el(El("res", "REZERVUAR", node, "Резервуар с разрывом струи, с поплавковым клапаном и переливом", "В1", kind="tank", note="объём по расчёту раздела НВ"))
        rows = self.rows()
        xc = run.x + 5
        run.go(5)
        n_col = len(self.collector_rows)
        y, ys, at = 0.0, [], []                        # ys — ряды на своих местах, at — с учётом сдвига мышью
        for k, (height, top, draw, key, title) in enumerate(rows[:n_col]):
            if k:
                y -= top
            dx, dy = self.shift("m:" + key)
            dx = max(dx, 0.0)                          # левее коллектора ряд не поставить
            ys.append(y)
            at.append(y + dy)
            if dx:
                self.pipe([(xc, at[-1]), (xc + dx, at[-1])], "В1", mp.dn, q)
            self.module(key, title, draw, xc + dx, at[-1])
            y -= height
        lo, hi = min(0.0, *at), max(0.0, *at)
        if hi > lo:
            self.pipe([(xc, hi), (xc, lo)], "В1", mp.dn, q)
            for yy in sorted({0.0, *at}):
                if (yy < hi) + (yy > lo) + (yy == 0) + (yy in at) > 2:
                    self.dot(xc, yy)
        # ряды без связи с коллектором: в свободный столбец под водомерным узлом, вровень с низом схемы; не помещаются — ниже всего
        left = -(n_in - 1) * pitch - 14
        free = rows[n_col:]
        fits = self.widths(free)
        col = [t for t in free if fits[t[3]] < xc - 4]
        base = y                                        # низ правого столбца
        for height, _, _, key, _ in reversed(col):
            at_y = base + height
            top = next(t[1] for t in col if t[3] == key)
            if at_y + top > left:                       # до узла учёта не хватает высоты
                col = []
                break
            base = at_y + top
        base = y
        for height, top, draw, key, title in reversed(col):
            dx, dy = self.shift("m:" + key)
            self.module(key, title, draw, -6 + dx, base + height + dy)
            base += height + top
        y = min(y, left)
        for height, top, draw, key, title in free:
            if any(key == t[3] for t in col):
                continue
            dx, dy = self.shift("m:" + key)
            y -= top
            self.module(key, title, draw, -6 + dx, y + dy)
            y -= height
        self.merge()
        self.apply_marks()
        self.number()
        return self.s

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
            if (a and len(a.pts) == len(g.pts) == 2 and (a.sysm, a.dn, a.q, a.mod) == (g.sysm, g.dn, g.q, g.mod) and abs(a.pts[1][0] - g.pts[0][0]) < 1e-6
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

    def inlet(self, k: int, y: float, n_in: int) -> float:
        d, x = self.d, self.r.x
        pipe, q, qf, node = x["inlet_pipe"], x["q_in"], x["q_fire"], "Водомерный узел"
        m = x["meter"]
        dm = m["dn"]
        pre = f"in{k + 1}"
        hz = d["tu"]["h_gar"] - (d["inlet"]["z"] - d["tu"]["z_ref"]) - x["dh_in"]
        self.s.marks.append(("OTMETKA", 3, y, 0, {"OTM": elev(d["inlet"]["z"])}))
        run = Run(self, 0, y, "В1", pipe.dn, q, node, pre)
        run.go(20)
        if k == 0:
            self.text(f"Водомерный узел, пол {elev(d['bld']['z_meter'])}. Счётчик {m['maker']} {m['model']}", 0, y + UP + (12 if x["bypass_electro"] else 7), HT)
        lab = f"Ввод{f' {k + 1}' if n_in > 1 else ''} В1 DN{pipe.dn:g}"
        self.text(lab, run.x, y + 6.4, HT)
        run.label(f"{pipe.d_out * 1e3:g}x{pipe.wall * 1e3:g}".replace(".", ","), f"q={fmt(q / LS)} л/с" + (f" (пожар {fmt((q + qf) / LS)})" if qf else ""), max(44, font.width(lab, HT) + 6))
        run.el(El(pre + ".v0", "ZADVIZHKA", node, f"Задвижка DN{pipe.dn:g} PN{self.pn:g}", "В1", pipe.dn, self.pn, kind="valve", note="на вводе"))
        a = run.tee() if x["bypass"] else None
        run.el(self.valve(pre + ".v1", node, "В1", max(dm, 15)))
        run.tap(self.gauge(pre + ".pg1", node, "В1", hz))
        run.el(self.simple(pre + ".f", "FILTR", node, "Фильтр сетчатый", "В1", dm, kind="filter"))
        run.tap(self.gauge(pre + ".pg2", node, "В1", hz - x["dh_node"] / 2))
        run.el(El(pre + ".m", "SCHETCHIK", node, f"{m.get('name') or 'Счётчик воды'} DN{dm:g}", "В1", dm, m.get("pn"), m["model"], m["maker"], m.get("doc") or "", mass=m.get("mass"), kind="meter", params={"position": "meter"}))
        dc = 15 if m["mtype"] == "vane" else 25
        run.tap(self.simple(pre + ".cock", "SPUSKNIK", node, "Кран шаровой контрольный с заглушкой", "В1", dc, kind="valve"), down=True)
        run.el(self.simple(pre + ".chk", "KLAPAN_OBR", node, "Клапан обратный", "В1", dm, kind="check"))
        run.el(self.valve(pre + ".v2", node, "В1", max(dm, 15)))
        run.tap(self.gauge(pre + ".pg3", node, "В1", hz - x["dh_node"] - x["dh_m"]))
        if a is not None:
            b = run.tee()
            self.dot(a, y)
            self.dot(b, y)
            by = Run(self, a, y + UP, "В1", pipe.dn, qf + q if qf else None, node, pre + ".by")
            self.pipe([(a, y), (a, y + UP)], "В1", pipe.dn, by.q)
            by.go(14)
            if x["bypass_electro"]:
                by.el(El(pre + ".ez", "ZATVOR_M", node, f"Затвор дисковый с электроприводом DN{pipe.dn:g} PN{self.pn:g}", "В1", pipe.dn, self.pn, kind="evalve", note="открытие от сигнала «Пожар»"))
                self.text("Открывается от сигнала «Пожар»", by.x + 3, y + UP + 1.6)
            else:
                by.el(El(pre + ".bv", "ZADVIZHKA", node, f"Задвижка DN{pipe.dn:g} PN{self.pn:g}", "В1", pipe.dn, self.pn, kind="valve", note="опломбировать закрытой"))
                self.text("Опломбировать закрытой", by.x + 3, y + UP + 1.6)
            by.to(b)
            self.pipe([(b, y + UP), (b, y)], "В1", pipe.dn, by.q)
        run.go(4)
        return run.x

    def wt(self, run: Run) -> None:
        w, node, dn = self.d["wt"], "Водоподготовка", run.dn
        y = run.y
        run.go(3)
        a = run.tee()
        run.el(self.valve("wt.v1", node, "В1", dn))
        box = run.el(El("wt", "VODOPODG", node, f"Блок водоподготовки, {fmt(w['q'] / M3H, 1)} м³/ч", "В1", kind="wt", params={"position": "wt"}))
        run.el(self.valve("wt.v2", node, "В1", dn))
        b = run.tee()
        if w["bypass"]:
            self.dot(a, y)
            self.dot(b, y)
            by = Run(self, a, y + UP, "В1", dn, None, node, "wt.by")
            self.pipe([(a, y), (a, y + UP)], "В1", dn)
            by.go(18)
            by.el(self.valve("wt.bv", node, "В1", dn, "нормально закрыт"))
            by.to(b)
            self.pipe([(b, y + UP), (b, y)], "В1", dn)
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
        for zr in [z for z in self.r.zones if not z.pumped]:
            out.append((STEP + 11 if self.gvs_closed else 14, 26, lambda a, b, z=zr: self.zone_net(z, a, b), f"zone{zr.idx}", f"Зона {zr.n}, от сети"))
        for zr in [z for z in self.r.zones if z.pumped]:
            g = zr.group
            assert g is not None
            k = max(g.n_work + g.n_res, 2)
            out.append(((k - 1) * STEP + 11, 31, lambda a, b, z=zr: self.zone_pumps(z, a, b), f"zone{zr.idx}", f"Зона {zr.n}, насосы {g.sysm}"))
        if d["fire"]["on"]:
            g = x.get("fire_group")
            k = max(g.n_work + g.n_res, 2) if g else 1
            out.append(((k - 1) * STEP + (11 if g else 12), 31 if g else 26, lambda a, b: self.fire(a, b), "fire", "Пожарная группа В2" if g else "Отвод В2"))
        if d["aupt"]["on"]:
            out.append((12, 26, self.aupt, "aupt", "Отвод АУПТ"))
        self.collector_rows = list(out)
        if d["gvs"]["scheme"] == "open" and self.rules.on("gvs_open", x["names"], "ГВС"):
            out.append((14, 28, lambda a, b: self.open_gvs(a, b, "Т3"), "t3", "Узел учёта Т3"))
            if x.get("circ"):
                out.append((14, 28, lambda a, b: self.open_gvs(a, b, "Т4"), "t4", "Узел учёта Т4"))
        elif x.get("circ_group"):
            out.append((STEP + 11, 31, self.circ, "circ", "Циркуляция Т4"))
        if self.rules.on("drain", x["names"], "насосная"):
            out.append((14, 24, self.drain, "drain", "Дренаж"))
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
        run.el(self.simple(k + ".m", "SCHETCHIK", node, "Счётчик холодной воды с импульсным выходом", code, pp.dn, kind="meter", note="на подпитке ГВС, марка по заданию ТМ"))
        run.el(self.simple(k + ".chk", "KLAPAN_OBR", node, "Клапан обратный", code, pp.dn, kind="check"))
        run.el(self.valve(k + ".v2", node, code, pp.dn))
        run.label(f"На приготовление ГВС ({self.d['gvs']['place'] or 'ИТП'})", f"{code} DN{pp.dn:g}, q={fmt(q / LS)} л/с, H={fmt(h, 1)} м", 38, arrow=True)
        self.r.x.setdefault("gvs_out", {})[zr.idx] = {"q": q, "h": h, "dn": pp.dn, "code": code}
        return run.x

    def tail(self, run: Run, code: str, dn: float, q: float, dest: str) -> float:
        run.label(dest, f"{code} DN{dn:g}, q={fmt(q / LS)} л/с", 24, arrow=True, h=HT)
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
        run.el(self.valve(f"zone{zr.idx}.v1", node, code, pp.dn))
        h = d["tu"]["h_gar"] - (d["bld"]["z_meter"] - d["tu"]["z_ref"]) - x["dh_in"] - x["dh_m"] - x["dh_node"] - x["dh_wt"]
        if zr.prv:
            run.el(self.simple(f"zone{zr.idx}.prv", "REG_DAVL", node, "Регулятор давления «после себя»", code, pp.dn, kind="prv"))
        run.tap(self.gauge(f"zone{zr.idx}.pg", node, code, h))
        run.go(6)
        rg = 0.0
        if self.gvs_closed and self.rules.on("gvs_branch", x["names"], f"зона {zr.n}"):
            xt = run.tee()
            rg = self.gvs_branch(zr, xt, y, code, node, h)
        self.text(f"Зона {zr.n}: насосы не нужны, Hтр={fmt(zr.h_req, 1)} м, Hгар={fmt(d['tu']['h_gar'], 1)} м", xc + 6, y + 21, HT)
        return max(rg, self.tail(run, code, pp.dn, zr.q, f"{code} к потребителям" + (f", эт. {zr.floors}" if zr.floors else "")))

    def group(self, g: PumpGroup, xc: float, y: float, key: str, h_in: float | None, dry: bool = True, src: bool = False) -> Run:
        """Насосная группа с коллекторами. Возвращает трубу после напорного коллектора."""
        x = self.r.x
        assert g.suction and g.pressure and g.branch
        node = g.title
        ch = self.r.positions[g.key].chosen if g.key in self.r.positions else None
        rec = ch.rec if ch else {}
        insys = "В1" if g.sysm.startswith("В") else g.sysm
        run = Run(self, xc, y, insys, g.suction.dn, g.q, node, key)
        run.go(6)
        if src:
            run.label(f"{g.sysm} DN{g.suction.dn:g}", f"q={fmt(g.q / LS)} л/с", 26, arrow=True)
        run.el(self.valve(key + ".sv", node, insys, g.suction.dn))
        if src:
            run.el(self.simple(key + ".f", "FILTR", node, "Фильтр сетчатый", insys, g.suction.dn, kind="filter"))
        if dry:
            run.tap(self.sensor(key + ".ps", node, insys, "PS", "Реле давления, защита от сухого хода"))
        run.tap(self.gauge(key + ".pgs", node, insys, h_in))
        run.go(3)
        xs, n = run.x, g.n_work + g.n_res
        q1 = g.q / g.n_work
        xd = xs
        for i in range(n):
            yb = y - i * STEP
            br = Run(self, xs, yb, insys, g.branch.dn, q1, node, f"{key}.{i + 1}")
            br.label(f"DN{g.branch.dn:g}", "рабочий" if i < g.n_work else "резервный", 19)
            br.el(self.valve(f"{key}.{i + 1}.v1", node, insys, g.branch.dn))
            br.el(self.simple(f"{key}.{i + 1}.vb1", "VSTAVKA", node, "Вставка гибкая", insys, g.branch.dn, kind="flex"))
            br.el(El(f"{key}.{i + 1}.p", "NASOS", node, f"{'Насос' if g.key != 'circ' else 'Насос циркуляционный'}, Q={fmt(q1 / M3H, 1)} м³/ч, H={fmt(g.h, 1)} м, N={fmt(g.p_motor, 2, True) if g.p_motor else '—'} кВт",
                     g.sysm, rec.get("dn") or g.branch.dn, rec.get("pn"), rec.get("model", ""), rec.get("maker", ""), rec.get("doc") or "", mass=rec.get("mass"), kind="pump",
                     note=f"{g.n_work} раб., {g.n_res} рез.", params={"position": g.key, "q": q1, "h": g.h, "n": g.p_motor}))
            br.sysm = g.sysm
            br.el(self.simple(f"{key}.{i + 1}.vb2", "VSTAVKA", node, "Вставка гибкая", g.sysm, g.branch.dn, kind="flex"))
            br.el(self.simple(f"{key}.{i + 1}.chk", "KLAPAN_OBR", node, "Клапан обратный", g.sysm, g.branch.dn, kind="check"))
            br.tap(self.gauge(f"{key}.{i + 1}.pg", node, g.sysm, None if h_in is None else h_in + g.h))
            br.el(self.valve(f"{key}.{i + 1}.v2", node, g.sysm, g.branch.dn))
            br.go(5)
            xd = br.x
        yl = y - (n - 1) * STEP
        if n > 1:
            self.pipe([(xs, y), (xs, yl)], insys, g.suction.dn, g.q)
            self.pipe([(xd, y), (xd, yl)], g.sysm, g.pressure.dn, g.q)
            for i in range(n - 1):
                self.dot(xs, y - i * STEP)
                self.dot(xd, y - i * STEP)
        m = f"{rec.get('maker', '')} {rec.get('model', '')}".strip() or "марка не подобрана"
        self.text(f"{g.title}: {g.n_work} раб. + {g.n_res} рез., {m}", xc + 6, y + 26, HT)
        self.text(f"Q={fmt(g.q / M3H, 1)} м³/ч, H={fmt(g.h, 1)} м, N={fmt(g.p_motor, 2, True)} кВт x {n}; пол {elev(self.d['bld']['z_pump'])}, ось насосов {elev(x['z_axis'])}", xc + 6, y + 21, H)
        return Run(self, xd, y, g.sysm, g.pressure.dn, g.q, node, key + ".out")

    def zone_pumps(self, zr: ZoneRes, xc: float, y: float) -> float:
        x, g = self.r.x, zr.group
        assert g is not None and g.pressure is not None
        key = f"zone{zr.idx}"
        h_in = (self.d["ps"]["tank_level"] or 0) if x["reservoir"] else x["h_in_min"]
        out = self.group(g, xc, y, key, h_in)
        node, code = g.title, g.sysm
        out.go(2)
        v = f"{fmt(g.tank_v * 1000, 0)} л" if g.tank_v else "объём по данным изготовителя установки"
        out.tap(El(key + ".tank", "BAK", node, f"Бак мембранный, {v}", code, kind="tank", params={"v": g.tank_v}))
        out.go(5)
        if g.vfd:
            out.tap(self.sensor(key + ".pt", node, code, "PT", "Датчик давления 4–20 мА для частотного регулирования"))
        else:
            out.tap(self.sensor(key + ".ps2", node, code, "PS", "Реле давления, включение насосов"))
        out.el(self.valve(key + ".ov", node, code, g.pressure.dn))
        if zr.prv:
            out.el(self.simple(key + ".prv", "REG_DAVL", node, "Регулятор давления «после себя»", code, g.pressure.dn, kind="prv"))
        out.tap(self.gauge(key + ".pgo", node, code, zr.h_out))
        rg = 0.0
        if self.gvs_closed and self.rules.on("gvs_branch", x["names"], f"зона {zr.n}"):
            xt = out.tee()
            rg = self.gvs_branch(zr, xt, y, code, node, zr.h_out)
        return max(rg, self.tail(out, code, g.pressure.dn, g.q, f"{code} к потребителям" + (f", эт. {zr.floors}" if zr.floors else "")))

    def fire(self, xc: float, y: float) -> float:
        d, x = self.d, self.r.x
        g = x.get("fire_group")
        joint = d["fire"]["system"] == "joint"
        dest = "В2 к пожарным кранам" if not joint else "В1 (В2) в объединённую сеть"
        if g is None:
            node = "Система В2"
            from .hydraulics import choose, pipe_from
            ps = [pipe_from(r) for r in self.db_pipes]
            pp = choose(ps, x["q_pk"], 3.0) or ps[-1]
            run = Run(self, xc, y, "В2", pp.dn, x["q_pk"], node, "fire")
            run.go(6)
            run.el(self.valve("fire.v1", node, "В2", pp.dn))
            run.el(self.simple("fire.chk", "KLAPAN_OBR", node, "Клапан обратный", "В2", pp.dn, kind="check"))
            run.tap(self.gauge("fire.pg", node, "В2", d["tu"]["h_gar_fire"] - (d["bld"]["z_meter"] - d["tu"]["z_ref"]) - x["dh_in_f"] - x["dh_m_f"] - x["dh_node"]))
            self.text(f"В2: насосы не нужны, Hтр={fmt(x['h_fire'], 1)} м, Hгар={fmt(d['tu']['h_gar_fire'], 1)} м", xc + 6, y + 21, HT)
            return self.tail(run, "В2", pp.dn, x["q_pk"], dest)
        h_in = (d["ps"]["tank_level"] or 0) if x["reservoir"] else d["tu"]["h_gar_fire"] - (x["z_axis"] - d["tu"]["z_ref"]) - x["dh_in_f"] - x["dh_m_f"] - x["dh_node"]
        out = self.group(g, xc, y, "fire", h_in, dry=False)
        node = g.title
        assert g.pressure is not None
        out.go(2)
        out.tap(self.sensor("fire.ps", node, "В2", "PS", "Реле давления, контроль выхода насоса на режим"))
        xt = out.tee()
        self.dot(xt, y)
        dt = min(g.pressure.dn, 65)
        self.pipe([(xt, y), (xt, y - 16)], "В2", dt)
        t = Run(self, xt, y - 16, "В2", dt, None, node, "fire.test")
        t.el(self.valve("fire.tv", node, "В2", dt, "линия испытания насосов"))
        t.go(4)
        self.pipe([(t.x, t.y), (t.x, t.y - 3)], "В2", dt)
        self.s.marks.append(("VORONKA", t.x, t.y - 3, 0, {}))
        self.text(f"Линия испытания DN{dt:g}, сброс в приямок", t.x + 4, t.y - 7)
        rt = t.x + 4 + font.width(f"Линия испытания DN{dt:g}, сброс в приямок", H)
        out.el(self.valve("fire.ov", node, "В2", g.pressure.dn))
        out.tap(self.gauge("fire.pgo", node, "В2", h_in + g.h))
        return max(rt, self.tail(out, "В2", g.pressure.dn, g.q, dest))

    def aupt(self, xc: float, y: float) -> float:
        d, x = self.d, self.r.x
        from .hydraulics import choose, pipe_from
        ps = [pipe_from(r) for r in self.db_pipes]
        pp = choose(ps, d["aupt"]["q"], 3.0) or ps[-1]
        node = "Ответвление АУПТ"
        run = Run(self, xc, y, "В2", pp.dn, d["aupt"]["q"], node, "aupt")
        run.go(6)
        run.el(El("aupt.v1", "ZADVIZHKA", node, f"Задвижка DN{pp.dn:g} PN{self.pn:g}", "В2", pp.dn, self.pn, kind="valve", note="опломбировать открытой"))
        run.el(self.simple("aupt.chk", "KLAPAN_OBR", node, "Клапан обратный", "В2", pp.dn, kind="check"))
        run.tap(self.gauge("aupt.pg", node, "В2", x.get("h_aupt")))
        self.text(f"АУПТ: требуется q={fmt(d['aupt']['q'] / LS, 1)} л/с, H={fmt(d['aupt']['h'], 1)} м. Место подключения подтверждает инженер", xc + 6, y + 21, HT)
        return self.tail(run, "В2", pp.dn, d["aupt"]["q"], "к узлу управления АУПТ")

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
        node = "Дренаж"
        run = Run(self, xc + 6, y, "К", 50, None, node, "drain")
        size = self.d["room"]["pit_size"]
        self.text("Приямок" + (f" {size}" if size else ""), xc + 6, y + 6, HT)
        run.el(El("drain.pit", "PRIYAMOK", node, "", "К", counted=False), pad=0)
        run.go(3)
        run.el(El("drain.p", "NASOS", node, "Насос дренажный погружной с поплавковым выключателем", "К", 50, None, kind="pump", note="подача и напор — по опросному листу", params={"position": "drain"}))
        run.el(self.simple("drain.chk", "KLAPAN_OBR", node, "Клапан обратный", "К", 50, kind="check"))
        run.el(self.valve("drain.v", node, "К", 50))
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
        kind = {"pump": 0, "meter": 0, "wt": 0, "tank": 1, "evalve": 2, "prv": 2, "valve": 3, "check": 4, "filter": 4, "": 5, "kip": 6}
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
        elif e.block == "BAK":
            a, b = (e.x, e.y + 5), (e.x + 4.6, e.y + 10)
        elif e.block == "PRIYAMOK":
            a, b = (x0 + 8, y0 + 3), (x0 + 11, y0 - 5)
        else:
            a, b = ((x0 + min(x1, x0 + 6 if e.block != "NASOS" else x1)) / 2, e.y - 1), (0, 0)
            if e.block in ("VODOPODG", "REZERVUAR"):
                a = (x1 - 6, y0 + 2)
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

    def __init__(self, b: Builder, x: float, y: float, sysm: str, dn: float | None, q: float | None, node: str, chain: str):
        self.b, self.x, self.y, self.sysm, self.dn, self.q, self.node, self.chain = b, x, y, sysm, dn, q, node, chain
        b.s.chains[chain] = node

    def go(self, dx: float) -> None:
        if dx > 0:
            self.b.pipe([(self.x, self.y), (self.x + dx, self.y)], self.sysm, self.dn, self.q)
            self.x += dx

    def to(self, x: float) -> None:
        self.go(x - self.x)

    def tee(self) -> float:
        self.go(3)
        x = self.x
        self.go(3)
        return x

    def el(self, e: El, pad: float = GAP) -> El | None:
        out: El | None = None
        if self.b.removed(e.key):
            self.go(2 * pad + SYMS[e.block].length)
        else:
            self.go(pad)
            e.x, e.y = self.x, self.y
            e.params.setdefault("q", self.q)
            out = self.b.put(e)
            self.x += SYMS[e.block].length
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
                       kind={"KRAN": "valve", "ZATVOR": "valve", "ZADVIZHKA": "valve", "KLAPAN_OBR": "check", "FILTR": "filter", "MANOMETR": "kip", "DATCHIK": "kip", "REG_DAVL": "prv", "SCHETCHIK": "meter", "VSTAVKA": "flex"}.get(a["block"], ""),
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
