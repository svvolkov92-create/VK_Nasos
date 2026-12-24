"""Лист «Водомерная вставка»: съёмный участок со счётчиком — размеры, спецификация до болтов и прокладок.

Фланцы — ГОСТ 12820-80 (табл. 3 и 4), сейчас ГОСТ 33259-2015, тип 01, ряд 2. Переходы — ГОСТ 17378-2001, исполнение 2.
Числа взяты из текстовых копий стандартов и справочных таблиц, инженером не сверены.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from math import ceil
from typing import Any

from . import font
from .hydraulics import Pipe, pipe_from
from .project import Project
from .result import Result
from .sheet import Page, table
from .units import fmt

# DN: наружный диаметр, толщина и масса при PN10, толщина и масса при PN16
FLANGE = {15: (95, 10, .51, 12, .61), 20: (105, 12, .74, 14, .86), 25: (115, 12, .89, 16, 1.17), 32: (135, 14, 1.40, 16, 1.58), 40: (145, 15, 1.71, 17, 1.96), 50: (160, 15, 2.06, 19, 2.58), 65: (180, 17, 2.80, 21, 3.42),
          80: (195, 17, 3.19, 21, 3.71), 100: (215, 19, 3.96, 23, 4.73), 125: (245, 21, 5.40, 25, 6.38), 150: (280, 21, 6.62, 25, 7.81), 200: (335, 21, 8.05, 27, 10.10)}
BOLTS = {15: (4, 12), 20: (4, 12), 25: (4, 12), 32: (4, 16), 40: (4, 16), 50: (4, 16), 65: (4, 16), 80: (4, 16), 100: (8, 16), 125: (8, 16), 150: (8, 20)}          # DN: число, резьба М
NUT = {12: 10, 16: 13, 20: 16}
REDUCER = {(40, 25): (30, .1), (50, 40): (60, .2), (50, 32): (45, .2), (50, 25): (45, .2), (50, 20): (45, .2), (65, 50): (70, .4), (65, 40): (70, .4), (65, 32): (55, .3), (80, 65): (75, .6), (80, 50): (75, .6), (80, 40): (75, .6),
           (100, 80): (80, 1.0), (100, 65): (80, .9), (100, 50): (80, .9), (125, 100): (100, 1.7), (125, 80): (100, 1.5), (125, 65): (100, 1.6), (125, 50): (100, 1.0), (150, 125): (130, 2.6), (150, 100): (130, 2.4), (150, 80): (130, 2.2),
           (150, 65): (75, 1.5), (150, 50): (75, 1.5), (200, 150): (140, 5.3), (200, 125): (140, 4.2), (200, 100): (95, 2.9), (200, 80): (95, 2.9), (200, 65): (95, 2.9), (200, 50): (95, 2.9)}          # DN × DN: длина, масса
GASKET = 3.0


@dataclass
class Part:
    kind: str                      # flange | pipe | reducer | meter | joint
    title: str
    doc: str
    len: float | None              # мм вдоль оси
    d0: float                      # высота слева и справа, мм
    d1: float
    mass: float | None = None


@dataclass
class Insert:
    parts: list[Part] = field(default_factory=list)          # слева направо по потоку
    extra: list[tuple[str, str, int, float | None]] = field(default_factory=list)      # крепёж и прокладки: название, документ, штук, масса
    notes: list[str] = field(default_factory=list)
    total: float | None = None

    def rows(self) -> list[tuple[str, str, float, str, float | None]]:
        """Одинаковые детали — одна строка: название, документ, количество, единица, масса единицы."""
        out: dict[tuple[str, str, float | None], int] = {}
        for a in self.parts:
            k = (a.title, a.doc, a.mass)
            out[k] = out.get(k, 0) + 1
        return [(t, d, n, "шт.", m) for (t, d, m), n in out.items()] + [(t, d, n, "шт.", m) for t, d, n, m in self.extra]

    @property
    def mass(self) -> float | None:
        ms = [a.mass for a in self.parts]
        return None if any(m is None for m in ms) else sum(m for m in ms if m is not None)


def steel(r: Result, dn: float) -> Pipe | None:
    """Вставку варят из стальной трубы: электросварная, а малых диаметров — водогазопроводная."""
    ps = [pipe_from(a) for a in r.x["db_pipes_all"] if a["dn"] == dn]
    return next((p for m in ("Сталь электросварная", "Сталь оцинкованная") for p in ps if p.mat == m), None)


def bolt_length(b: float, m: int) -> int:
    """Два фланца, прокладка, гайка и два витка резьбы — до ближайшей длины из ряда."""
    need = 2 * b + GASKET + NUT[m] + 6
    step = 5 if need <= 80 else 10
    return ceil(need / step) * step


def make(p: Project, r: Result) -> Insert | None:
    """None — счётчика нет или для его диаметра нет данных о фланцах."""
    pos = r.positions.get("meter")
    if not pos or not pos.chosen:
        return None
    m: dict[str, Any] = pos.chosen.rec
    d = p.data
    pn = 10 if int(d["pref"]["pn"]) <= 10 else 16
    dm, di = int(m["dn"]), int(r.x["inlet_pipe"].dn)
    pm, pi = steel(r, dm), steel(r, di)
    if pm is None or pi is None:
        return None
    ln = re.search(r"L\s*=\s*(\d+)", str(m.get("size") or ""))
    lm = float(ln[1]) if ln else None
    out = Insert()
    flanged = "фланц" in str(m.get("conn") or "фланц")
    if di not in FLANGE or di not in BOLTS or flanged and (dm not in FLANGE or dm not in BOLTS):
        return None

    def flange(dn: int) -> Part:
        f = FLANGE[dn]
        b, w = (f[1], f[2]) if pn == 10 else (f[3], f[4])
        return Part("flange", f"Фланец стальной плоский приварной DN{dn} PN{pn}, тип 01", "ГОСТ 33259-2015", b, f[0], f[0], w)

    def pipe(k: float) -> Part:
        assert pm is not None
        length = max(ceil(k * dm / 10) * 10, 50)
        return Part("pipe", f"Труба {pm.d_out * 1e3:g}×{pm.wall * 1e3:g}, L={length} мм".replace(".", ","), pm.doc, length, pm.d_out * 1e3, pm.d_out * 1e3, round(pm.m1 * length / 1e3, 2) if pm.m1 else None)

    def reducer(big: Pipe, small: Pipe, flip: bool) -> Part:
        t = REDUCER.get((int(big.dn), int(small.dn)))
        a, b = big.d_out * 1e3, small.d_out * 1e3
        name = f"Переход концентрический К {a:g}×{big.wall * 1e3:g}–{b:g}×{small.wall * 1e3:g}".replace(".", ",")
        return Part("reducer", name, "ГОСТ 17378-2001", t[0] if t else None, b if flip else a, a if flip else b, t[1] if t else None)
    meter = Part("meter", f"{m.get('name') or 'Счётчик воды'} {m['maker']} {m['model']}", str(m.get("doc") or ""), lm, pm.d_out * 1e3 * 1.5, pm.d_out * 1e3 * 1.5, m.get("mass"))
    joint = Part("joint", f"Присоединитель DN{dm}: штуцер, гайка накидная, прокладка", "в комплекте счётчика", None, pm.d_out * 1e3 * 1.25, pm.d_out * 1e3 * 1.25)
    link = flange(dm) if flanged else joint
    big, small = (pi, pm) if di >= dm else (pm, pi)
    pre = [reducer(big, small, di < dm)] if di != dm else []
    post = [reducer(big, small, di > dm)] if di != dm else []
    out.parts = [flange(di), *pre, pipe(d["inlet"]["l_before"] or 0), link, meter, link, pipe(d["inlet"]["l_after"] or 0), *post, flange(di)]
    bolts: dict[tuple[int, int], int] = {}
    gaskets: dict[int, int] = {}
    for dn in [di] + ([dm] if flanged else []):
        n, thread = BOLTS[dn]
        k = (thread, bolt_length(FLANGE[dn][1 if pn == 10 else 3], thread))
        bolts[k] = bolts.get(k, 0) + 2 * n
        gaskets[dn] = gaskets.get(dn, 0) + 2
    for (t, length), n in bolts.items():
        out.extra.append((f"Болт М{t}×{length}", "ГОСТ 7798-70", n, None))
    for t in sorted({k[0] for k in bolts}):
        n = sum(v for k, v in bolts.items() if k[0] == t)
        out.extra += [(f"Гайка М{t}", "ГОСТ 5915-70", n, None), (f"Шайба {t}", "ГОСТ 11371-78", n, None)]
    for dn, n in gaskets.items():
        out.extra.append((f"Прокладка А-{dn}-{pn}, паронит ПОН-Б", "ГОСТ 15180-86", n, None))
    if all(a.len is not None for a in out.parts):
        # фланцы надеты на трубу: их толщина в длину не входит, прокладки у счётчика — входят
        out.total = sum(a.len or 0 for a in out.parts if a.kind != "flange") + (2 * GASKET if flanged else 0)
    qty = int(d["inlet"]["count"]) if not r.x["common_meter"] else 1
    out.notes = [f"Изготовить {qty} шт. Перед счётчиком прямой участок {fmt(d['inlet']['l_before'], 0)} DN, после — {fmt(d['inlet']['l_after'], 0)} DN; сверить с паспортом счётчика.",
                 ("В общую длину входят две прокладки по 3 мм. " if flanged else "") + "Длины указаны без учёта зазоров под сварку. Общую длину проверить по месту до изготовления."]
    if not flanged:
        out.notes.append("* Длину присоединителей принять по факту: в базе её нет.")
    if any(a.kind == "reducer" and a.len is None for a in out.parts):
        out.notes.append("* Такого перехода в таблице нет: длину и исполнение уточнить по ГОСТ 17378-2001.")
    out.notes += ["Размеры фланцев — для ряда 2 ГОСТ 33259-2015; число отверстий сверить с фланцами счётчика и арматуры.", "Болты и прокладки торцевых фланцев учтены. Масса крепежа и прокладок не указана: её нет в базе."]
    if out.mass is not None:
        out.notes.append(f"Масса вставки без крепежа и прокладок {fmt(out.mass, 1)} кг.")
    return out


SCALES = (2, 2.5, 4, 5, 10)


def page(p: Project, r: Result) -> Page | None:
    ins = make(p, r)
    if ins is None:
        return None
    pg = Page("Водомерная вставка", "А3", 420, 297, tab="Вставка")
    known = [a.len for a in ins.parts if a.len is not None and a.kind != "flange"]
    guess = sum(known) / max(len(known), 1) / 3
    size = [(a.len if a.len is not None else guess) if a.kind != "flange" else 0.0 for a in ins.parts]
    top = max(max(a.d0, a.d1) for a in ins.parts)
    k = next((s for s in SCALES if sum(size) / s <= 330 and top / s <= 62), SCALES[-1])
    pg.text("Водомерная вставка", 217, 283, 5, "MC")
    pg.text(f"М 1:{k:g}".replace(".", ","), 217, 276, 3.5, "MC")
    x0 = x = 217 - sum(size) / k / 2
    y = 228.0
    marks: list[tuple[float, float, Part]] = []
    edges = [x]
    dims: list[tuple[float, float, float | None]] = []
    for i, (a, length) in enumerate(zip(ins.parts, size, strict=True)):
        w = length / k
        if a.kind == "flange":                                     # лицо фланца — наружу от трубы
            w = (a.len or 0) / k
            face_left = i == 0 or ins.parts[i - 1].kind == "meter"
            xa = x if face_left else x - w
            box(pg, xa, y, w, a.d0 / k, a.d1 / k)
            marks.append((xa + w / 2, y + a.d0 / k / 2, a))
            continue
        gap = GASKET / k if a.kind == "meter" and ins.parts[i - 1].kind == "flange" else 0.0
        x += gap
        box(pg, x, y, w, a.d0 / k, a.d1 / k)
        if a.kind == "meter":
            h = a.d0 / k / 2
            box(pg, x + w * .3, y + h + 5, w * .4, 10, 10)
            pg.syms.append(("STRELKA", x + w / 2 + 3, y, 0, {}))
            pg.line((x + w / 2 - 6, y), (x + w / 2, y), True)
        else:
            pg.line((x + w * .3, y), (x + w * .7, y), True)
        marks.append((x + w / 2, y + max(a.d0, a.d1) / k / 2 * (1 if a.kind != "reducer" else .7), a))
        dims.append((x, x + w, a.len))
        x += w + gap
        edges.append(x)
    chain(pg, dims, y - top / k / 2 - 9, y - top / k / 2)
    if ins.total is not None:
        chain(pg, [(x0, x, ins.total)], y - top / k / 2 - 18, y - top / k / 2)
    rows = ins.rows()
    num = {t: i for i, (t, *_ ) in enumerate(rows, 1)}
    for (mx, my, a), px in zip(marks, spread([t[0] for t in marks], 9.0), strict=True):
        ty = y + top / k / 2 + 12
        pg.line((mx, my), (px, ty), True)
        pg.line((px - 2.5, ty), (px + 2.5, ty), True)
        pg.text(str(num[a.title]), px, ty + 2.4, 3.5, "MC")
    cols = [("Поз.", 10.0), ("Наименование", 100.0), ("Обозначение документа", 40.0), ("Кол.", 12.0), ("Масса ед., кг", 18.0)]
    data = [[str(i), t, doc, fmt(n, 0), fmt(m, 2, True) if m else "—"] for i, (t, doc, n, _, m) in enumerate(rows, 1)]
    table(pg, 25, 160, cols, data, "Спецификация на одну вставку", head=10, rh=min(8.0, 138 / (len(data) + 1)), left=1)
    ty = 158.0
    pg.text("Примечания", 320, ty, 3.5, "MC")
    for i, s in enumerate(ins.notes, 1):
        for ln in font.wrap(f"{i}. {s}", 2.5, 178):
            ty -= 4.6
            pg.text(ln, 232, ty)
    return pg


def box(pg: Page, x: float, y: float, w: float, h0: float, h1: float) -> None:
    pts = [(x, y - h0 / 2), (x, y + h0 / 2), (x + w, y + h1 / 2), (x + w, y - h1 / 2), (x, y - h0 / 2)]
    for a, b in zip(pts, pts[1:], strict=False):
        pg.line(a, b)


def chain(pg: Page, dims: list[tuple[float, float, float | None]], y: float, y_part: float) -> None:
    """Размерная цепь с засечками."""
    for a, b, v in dims:
        for x in (a, b):
            pg.line((x, y_part + 2), (x, y - 2), True)
            pg.line((x - 1.2, y - 1.2), (x + 1.2, y + 1.2))
        pg.line((a - 1.5, y), (b + 1.5, y), True)
        s = fmt(v, 0) if v is not None else "*"
        h = 3.5 if font.width(s, 3.5) < b - a else 2.5
        pg.text(s, (a + b) / 2, y + 2.6, h, "MC")


def spread(xs: list[float], gap: float) -> list[float]:
    """Раздвигает номера позиций, чтобы они не наезжали друг на друга."""
    out: list[float] = []
    for x in xs:
        out.append(max(x, out[-1] + gap) if out else x)
    back = (out[-1] - xs[-1]) / 2
    return [x - back for x in out]


__all__ = ["Insert", "make", "page"]
