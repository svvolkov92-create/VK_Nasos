"""Лист: формат ГОСТ 2.301, рамка и основная надпись (форма 3, ГОСТ Р 21.101), примечания, таблица показателей, спецификация.

Геометрия надписи и боковых граф — как в ИТП-Конструкторе, сверена там с образцом мастерской.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from . import font
from .project import Project, today
from .result import Result
from .scheme import Line, Mov, Scheme, SpecRow, Txt
from .units import LS, M3H, M_PER_MPA, fmt

FORMATS = [("А3", 420, 297), ("А2", 594, 420), ("А1", 841, 594), ("А2×3", 1261, 594), ("А0", 1189, 841), ("А1×3", 1783, 841), ("А0×2", 1682, 1189)]
STAMP = (185.0, 55.0)
M, T = "RAMKA", "RAMKA_TONK"
Box = tuple[float, float, float, float]
ROLES = ("Разраб.", "Пров.", "", "Н.контр.", "ГИП", "")


@dataclass
class Page:
    title: str
    fmt: str
    w: float
    h: float
    lines: list[Line] = field(default_factory=list)
    txts: list[Txt] = field(default_factory=list)
    shift: tuple[float, float] = (0.0, 0.0)            # сдвиг схемы на листе
    scheme: Scheme | None = None
    movs: list[Mov] = field(default_factory=list)      # таблицы листа, которые можно сдвинуть мышью (координаты листа)

    def line(self, a: tuple[float, float], b: tuple[float, float], thin: bool = False) -> None:
        self.lines.append(Line([a, b], T if thin else M))

    def text(self, s: str, x: float, y: float, h: float = 2.5, al: str = "ML", rot: int = 0) -> None:
        if s:
            self.txts.append(Txt(s, x, y, h, al, rot))

    def cell(self, s: str, x0: float, y0: float, x1: float, y1: float, hs: tuple[float, ...] = (3.5, 2.5), al: str = "C") -> None:
        """Текст в ячейку: крупнее, при нехватке места — мельче и в несколько строк."""
        s = str(s or "")
        if not s:
            return
        for h in hs:
            ls = font.wrap(s, h, x1 - x0 - 2)
            if len(ls) * h * 1.45 <= y1 - y0 and all(font.width(a, h) <= x1 - x0 - 1 for a in ls):
                break
        else:
            h = hs[-1]
            ls = font.wrap(s, h, x1 - x0 - 2)
        step = h * 1.45
        yc = (y0 + y1) / 2 + (len(ls) - 1) * step / 2
        x = (x0 + x1) / 2 if al == "C" else x0 + 1
        for i, a in enumerate(ls):
            self.text(a, x, yc - i * step, h, "MC" if al == "C" else "ML")


def frame(pg: Page, p: Project, sheet: int, sheets: int, small: bool = False) -> None:
    W, HH = pg.w, pg.h
    for a, b in (((0, 0), (W, 0)), ((W, 0), (W, HH)), ((W, HH), (0, HH)), ((0, HH), (0, 0))):
        pg.line(a, b, True)
    x0, y0, x1, y1 = 20.0, 5.0, W - 5, HH - 5
    for a, b in (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0))):
        pg.line(a, b)
    pg.text(f"Формат {pg.fmt}", W - 5, 1.2, 2.5, "BR")
    for a, b in (((8, 5), (8, 90)), ((13, 5), (13, 90)), ((8, 5), (20, 5)), ((8, 30), (20, 30)), ((8, 65), (20, 65)), ((8, 90), (20, 90))):
        pg.line(a, b)
    for s, y in (("Инв. № подл.", 17.5), ("Подп. и дата", 47.5), ("Взам. инв. №", 77.5)):
        pg.text(s, 10.5, y, 2.5, "MC", 90)
    (stamp_small if small else stamp)(pg, p, sheet, sheets)


def stamp(pg: Page, p: Project, sheet: int, sheets: int) -> None:
    X, Y, o = pg.w - 5, 5.0, p.data["obj"]
    for ax, ay, bx, by in ((-185, 0, 0, 0), (-185, 55, 0, 55), (-185, 0, -185, 55), (-185, 30, 0, 30), (-185, 35, -120, 35), (-120, 45, 0, 45), (-120, 15, 0, 15), (-50, 25, 0, 25), (-165, 0, -165, 55),
                           (-145, 0, -145, 55), (-130, 0, -130, 55), (-120, 0, -120, 55), (-175, 30, -175, 55), (-155, 30, -155, 55), (-50, 0, -50, 30), (-35, 15, -35, 30), (-20, 15, -20, 30)):
        pg.line((X + ax, Y + ay), (X + bx, Y + by))
    for y in (5, 10, 15, 20, 25, 40, 45, 50):
        pg.line((X - 185, Y + y), (X - 120, Y + y), True)
    heads(pg, X, Y + 32.5)
    names = {"Разраб.": o["author"], "Пров.": o["checker"], "ГИП": o["gip"]}
    for k, role in enumerate(ROLES):
        y = Y + 27.5 - 5 * k
        pg.text(role, X - 184, y)
        if names.get(role):
            who = str(names[role])
            pg.text(who, X - 164, y, 2.5 if font.width(who, 2.5) <= 18 else 1.8)
            pg.text(today()[:6] + today()[8:], X - 129.5, y, 2.5 if font.width("00.00.00", 2.5) < 9.4 else 1.8)
    for xx, s in ((-42.5, "Стадия"), (-27.5, "Лист"), (-10, "Листов")):
        pg.text(s, X + xx, Y + 27.5, 2.5, "MC")
    for xx, s in ((-42.5, o["stage"]), (-27.5, str(sheet)), (-10, str(sheets))):
        pg.text(s or "", X + xx, Y + 20, 3.5, "MC")
    pg.cell(o["code"], X - 120, Y + 45, X, Y + 55, (5, 3.5, 2.5))
    pg.cell(", ".join(t for t in (o["name"], o["address"]) if t), X - 120, Y + 30, X, Y + 45)
    pg.cell("Внутренние системы водоснабжения и канализации", X - 120, Y + 15, X - 50, Y + 30)
    pg.cell(pg.title, X - 120, Y, X - 50, Y + 15)
    pg.cell(o["org"], X - 50, Y, X, Y + 15)


def stamp_small(pg: Page, p: Project, sheet: int, sheets: int) -> None:
    X, Y = pg.w - 5, 5.0
    for ax, ay, bx, by in ((-185, 15, 0, 15), (-185, 5, -120, 5), (-10, 7, 0, 7), (-185, 0, -185, 15), (-175, 0, -175, 15), (-165, 0, -165, 15), (-155, 0, -155, 15), (-145, 0, -145, 15), (-130, 0, -130, 15), (-120, 0, -120, 15), (-10, 0, -10, 15)):
        pg.line((X + ax, Y + ay), (X + bx, Y + by))
    pg.line((X - 185, Y + 10), (X - 120, Y + 10), True)
    heads(pg, X, Y + 2.5)
    pg.text("Лист", X - 5, Y + 11, 2.5, "MC")
    pg.text(str(sheet), X - 5, Y + 3.5, 3.5, "MC")
    pg.cell(p.data["obj"]["code"], X - 120, Y, X - 10, Y + 15, (5, 3.5, 2.5))


def heads(pg: Page, X: float, y: float) -> None:
    for x, s in ((-180, "Изм."), (-170, "Кол.уч."), (-160, "Лист"), (-150, "№ док."), (-137.5, "Подп."), (-125, "Дата")):
        pg.text(s, X + x, y, 2.5 if font.width(s, 2.5) <= 9.4 else 1.8, "MC")


def notes(p: Project, r: Result) -> list[str]:
    d, x = p.data, r.x
    out = ["За отметку 0,000 принят уровень чистого пола первого этажа.",
           f"Гарантированный напор по ТУ № {d['tu']['number']} от {d['tu']['date']}: {fmt(d['tu']['h_gar'], 1)} м, при пожаре {fmt(d['tu']['h_gar_fire'], 1)} м.",
           "Число над манометром — расчётное давление в точке, МПа, при наибольшем расчётном расходе.",
           "Обозначения: PG — манометр, PS — реле давления, PT — датчик давления, TE — датчик температуры."]
    if x["bypass_electro"]:
        out.append("Электрозатвор на обводной линии счётчика открывается одновременно с пуском пожарных насосов.")
    elif x["bypass"]:
        out.append("Задвижка на обводной линии счётчика опломбирована в закрытом положении.")
    if r.groups:
        out.append("Насосные агрегаты установить на виброизолирующие основания.")
    if x["reservoir"]:
        out.append("Объём резервуара определить отдельным расчётом.")
    miss = [e.name for e in r.scheme.els if e.kind in ("pump", "meter") and not e.model and e.counted]
    if miss:
        out.append("Марки, которых нет в спецификации, определяются по опросным листам.")
    out.append("Схема выполнена без масштаба. Условные обозначения — по ГОСТ 21.205-2016, 21.206-2012, 21.208-2013.")
    return out


def indicators(p: Project, r: Result) -> list[list[str]]:
    """Строки таблицы «Основные показатели»: система; напор; сут; ч; с; пожар; кВт."""
    x, fl = r.x, r.flows
    rows = []

    def kw(keys: list[str]) -> str:
        t = sum((g.p_motor or 0) * (g.n_work + g.n_res) for g in r.groups if g.key in keys)
        return fmt(t, 2, True) if t else "—"
    zk = [f"zone{z.idx}" for z in r.zones]
    hh = max(z.h_req for z in r.zones)
    rows.append(["В1 (общий с Т3)" if p.data["gvs"]["scheme"] == "closed" else "В1", fmt(hh, 1), *(fmt(v, 2) for v in ((fl["tot"] if p.data["gvs"]["scheme"] != "open" else fl["cold"]).q_day * 86400, x["q_in_hr"] / M3H, x["q_in"] / LS)), "—", kw(zk)])
    if fl["hot"].q_s:
        t = max((z.h_t for z in r.zones if z.h_t), default=None)
        rows.append(["в том числе Т3", fmt(t, 1), fmt(fl["hot"].q_day * 86400), fmt(fl["hot"].q_hr / M3H), fmt(fl["hot"].q_s / LS), "—", kw(["circ"])])
    if p.data["fire"]["on"]:
        rows.append(["В2", fmt(x["h_fire"], 1), "—", "—", "—", fmt(x["q_pk"] / LS, 1), kw(["fire"])])
    return rows


def table(pg: Page, x: float, y: float, cols: list[tuple[str, float]], rows: list[list[str]], title: str, head: float = 15, rh: float = 8) -> float:
    """Таблица с левым верхним углом (x, y). Возвращает нижнюю границу."""
    w = sum(c[1] for c in cols)
    pg.text(title, x + w / 2, y + 4, 3.5, "MC")
    yb = y - head - rh * len(rows)
    for yy in [y, y - head, yb]:
        pg.line((x, yy), (x + w, yy))
    for i in range(1, len(rows)):
        pg.line((x, y - head - rh * i), (x + w, y - head - rh * i), True)
    cx = x
    for k, (t, cw) in enumerate(cols):
        pg.line((cx, y), (cx, yb))
        pg.cell(t, cx, y - head, cx + cw, y, (2.5,))
        for i, row in enumerate(rows):
            pg.cell(row[k], cx, y - head - rh * (i + 1), cx + cw, y - head - rh * i, (2.5,), "L" if k == 0 else "C")
        cx += cw
    pg.line((cx, y), (cx, yb))
    return yb


IND = [("Система", 40.0), ("Требуемый напор, м", 22.0), ("Сутки, м3/сут", 20.0), ("Час, м3/ч", 18.0), ("Секунда, л/с", 20.0), ("При пожаре, л/с", 20.0), ("Мощность, кВт", 22.0)]


def arrange(w: float, h: float, tw: float, ih: float, nh: float, free: Callable[[Box], bool]) -> tuple[tuple[float, float], tuple[float, float]] | None:
    """Места таблицы показателей и примечаний: примечания над основной надписью, а если там схема — в свободном месте листа.
    None — формат мал."""
    right = w - 5 - 184
    busy: list[Box] = [(right - 5, 5.0, w - 5, 66.0)]

    def spot(bw: float, bh: float) -> tuple[float, float] | None:
        for x in (28.0, right, *range(60, int(w - bw - 10), 40)):
            top = h - 30
            while top - bh > 8:
                box = (x - 3, top - bh - 3, x + bw + 3, top + 9)
                if free(box) and all(box[2] < b[0] or box[0] > b[2] or box[3] < b[1] or box[1] > b[3] for b in busy):
                    busy.append(box)
                    return x, top
                top -= 6
        return None
    if not free(busy[0]):
        return None
    over = (right - 5, 5.0, w - 5, 66 + nh)
    if free(over):
        busy[0] = over
        t = spot(tw, ih)
        return (t, (right, 58 + nh)) if t else None
    t, n = spot(tw, ih), spot(182, nh)
    return (t, n) if t and n else None


def moved(pg: Page, p: Project, key: str, title: str, box: tuple[float, float, float, float]) -> tuple[float, float]:
    """Сдвиг таблицы мышью, но не дальше рамки листа."""
    a = p.shifts.get(key) or (0, 0)
    sx, sy = min(max(a[0], 22 - box[0]), pg.w - 7 - box[2]), min(max(a[1], 7 - box[1]), pg.h - 7 - box[3])
    pg.movs.append(Mov(key, title, (box[0] + sx, box[1] + sy, box[2] + sx, box[3] + sy)))
    return sx, sy


def compose(p: Project, r: Result, wanted: str = "") -> list[Page]:
    """Листы комплекта: схема и спецификация. Не помещается — берётся больший формат."""
    s: Scheme = r.scheme
    wanted = wanted or p.data["pref"].get("format") or "auto"
    sx0, sy0, sx1, sy1 = s.bounds()
    ns = [ln for i, n in enumerate(notes(p, r), 1) for ln in font.wrap(f"{i}. {n}", 2.5, 178)]
    nh = 8 + len(ns) * 4.2
    ind = indicators(p, r)
    ih = 15 + 8 * len(ind) + 10
    rects = [e.rect() for e in s.els] + [t.rect() for t in s.txts]
    for sg in s.segs:
        xs, ys = [a[0] for a in sg.pts], [a[1] for a in sg.pts]
        rects.append((min(xs), min(ys), max(xs), max(ys)))

    def free(box: tuple[float, float, float, float], dx: float, dy: float) -> bool:
        return all(a[2] + dx < box[0] or a[0] + dx > box[2] or a[3] + dy < box[1] or a[1] + dy > box[3] for a in rects)
    best: Page | None = None
    for name, w, h in FORMATS:
        if wanted != "auto" and name != wanted and best is None and FORMATS.index((name, w, h)) < [f[0] for f in FORMATS].index(wanted):
            continue
        title_h = 12
        if sx1 - sx0 > w - 35 or sy1 - sy0 > h - 20 - title_h:
            continue
        dx, dy = 25 - sx0, h - 10 - title_h - sy1
        tw = sum(c[1] for c in IND)
        spots = arrange(w, h, tw, ih, nh, lambda box, dx=dx, dy=dy: free(box, dx, dy))
        if spots is None:
            continue
        (tx, top), (nx, ny) = spots
        pg = Page("Принципиальная схема водомерного узла и насосных установок", name, w, h, scheme=s, shift=(dx, dy))
        pg.text("Принципиальная схема водомерного узла и насосных установок", (20 + w - 5) / 2, h - 12, 5, "MC")
        sx, sy = moved(pg, p, "s:ind", "Основные показатели", (tx, top - ih + 10, tx + tw, top + 7))
        table(pg, tx + sx, top + sy, IND, ind, "Основные показатели")
        sx, sy = moved(pg, p, "s:notes", "Примечания", (nx, ny - 6 - 4.2 * len(ns), nx + 182, ny + 3))
        pg.text("Примечания", nx + 91.5 + sx, ny + sy, 3.5, "MC")
        for i, ln in enumerate(ns):
            pg.text(ln, nx + sx, ny - 6 - 4.2 * i + sy)
        best = pg
        break
    if best is None:
        raise ValueError("схема не помещается ни на один формат — уменьшите число зон или насосов в группе")
    spec = spec_pages(p, s.spec)
    pages = [best, *spec]
    for i, pg in enumerate(pages, 1):
        frame(pg, p, i, len(pages), small=i > 2)
    return pages


SPEC_COLS = [("Позиция", 20), ("Наименование и техническая характеристика", 130), ("Тип, марка, обозначение документа", 60), ("Код продукции", 35), ("Поставщик", 45), ("Ед. изм.", 20), ("Кол.", 20), ("Масса ед., кг", 25), ("Примечание", 40)]


def spec_rows(rows: list[SpecRow], extra: list[dict]) -> list[list[str]]:
    out: list[list[str]] = []
    node = None
    for a in rows:
        if a.node != node:
            out.append(["", a.node, "", "", "", "", "", "", ""])
            node = a.node
        out.append([a.pos, a.name, a.model, a.code, a.maker, a.unit, fmt(a.qty, 0), fmt(a.mass, 2, True) if a.mass else "", a.note])
    if extra:
        out.append(["", "Трубы обвязки", "", "", "", "", "", "", ""])
        n = len(rows)
        for i, t in enumerate(extra, 1):
            out.append([str(n + i), t["name"], t.get("doc", ""), "", t.get("maker", ""), "м", fmt(t["len"], 1, True), fmt(t.get("m1"), 2, True) if t.get("m1") else "", t.get("note", "")])
    return out


def spec_pages(p: Project, rows: list[SpecRow]) -> list[Page]:
    """Спецификация по форме 1 ГОСТ 21.110-2013 на листах А3."""
    data = spec_rows(rows, p.pipes)
    pages: list[Page] = []
    title = "Спецификация оборудования, изделий и материалов"
    while data or not pages:
        pg = Page(title, "А3", 420, 297)
        bottom = 5 + (55 if not pages else 15)
        y = 292.0
        x = 20.0
        cx = x
        for t, w in SPEC_COLS:
            pg.cell(t, cx, y - 15, cx + w, y, (2.5,))
            cx += w
        pg.line((20, y - 15), (415, y - 15))
        yy = y - 15
        while data:
            row = data[0]
            sec = not row[0]
            n = max(len(font.wrap(c, 2.5, w - 2)) for c, (_, w) in zip(row, SPEC_COLS, strict=True))
            rh = max(8.0, n * 2.5 * 1.45 + 2)
            if yy - rh < bottom + (8 if sec and len(data) > 1 else 0):
                break
            cx = x
            for c, (_, w) in zip(row, SPEC_COLS, strict=True):
                pg.cell(c, cx, yy - rh, cx + w, yy, (3.5,) if sec else (2.5,), "L" if w in (130, 60) and not sec else "C")
                cx += w
            yy -= rh
            pg.line((20, yy), (415, yy), True)
            data.pop(0)
        cx = x
        for _, w in SPEC_COLS[:-1]:
            cx += w
            pg.line((cx, 292), (cx, yy))
        pg.line((20, yy), (415, yy))
        pages.append(pg)
    return pages


__all__ = ["compose", "Page", "indicators", "notes", "spec_rows", "SPEC_COLS", "M_PER_MPA"]
