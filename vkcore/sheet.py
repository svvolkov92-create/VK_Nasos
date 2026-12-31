"""Лист: формат ГОСТ 2.301, рамка и основная надпись (форма 3, ГОСТ Р 21.101), примечания, таблица показателей, спецификация.

Геометрия надписи и боковых граф — как в ИТП-Конструкторе, сверена там с образцом мастерской.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from math import ceil

from . import font
from .gaps import BLANK
from .project import Project, today
from .result import Result
from .schema import FLOOR_PRV
from .scheme import Line, Mov, Scheme, SpecRow, Txt
from .ugo import SYMS
from .units import LS, M3H, M_PER_MPA, fmt, ranges

FORMATS = [("А3", 420, 297), ("А2", 594, 420), ("А3×3", 891, 420), ("А1", 841, 594), ("А3×4", 1189, 420), ("А3×5", 1486, 420), ("А2×3", 1261, 594), ("А3×6", 1783, 420), ("А0", 1189, 841), ("А3×7", 2080, 420),
           ("А2×4", 1682, 594), ("А2×5", 2102, 594), ("А1×3", 1783, 841), ("А1×4", 2378, 841), ("А0×2", 1682, 1189), ("А0×3", 2523, 1189)]          # схема вытянута вправо: полосовые форматы экономнее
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
    tab: str = ""                                      # короткое имя листа для вкладки
    syms: list[tuple[str, float, float, int, dict[str, str]]] = field(default_factory=list)      # обозначения вне схемы: блок, x, y, поворот, атрибуты
    pipes: list[tuple[list[tuple[float, float]], str]] = field(default_factory=list)             # образцы труб: точки, система
    dashes: list[Line] = field(default_factory=list)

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
           ("Гарантированный напор: " if d["tu"]["number"] == BLANK else f"Гарантированный напор по ТУ № {d['tu']['number']} от {d['tu']['date']}: ") + f"{fmt(d['tu']['h_gar'], 1)} м, при пожаре {fmt(d['tu']['h_gar_fire'], 1)} м.",
           "Число над манометром — расчётное давление в точке, МПа, при наибольшем расчётном расходе.",
           *([] if d["pref"]["legend"] else ["Обозначения: PG — манометр, PS — реле давления, PT — датчик давления, TE — датчик температуры."])]
    way = ("на линиях вводов мимо счётчика", "Затворы") if x["common_meter"] else ("на обводной линии счётчика", "Задвижка")
    if x["bypass_electro"]:
        out.append(f"{'Электрозатворы' if x['common_meter'] else 'Электрозатвор'} {way[0]} {'открываются' if x['common_meter'] else 'открывается'} одновременно с пуском пожарных насосов.")
    elif x["bypass"]:
        out.append("Задвижки на линиях вводов мимо счётчика опломбированы в закрытом положении." if x["common_meter"] else "Задвижка на обводной линии счётчика опломбирована в закрытом положении.")
    regs = [z for z in r.zones if z.regs]
    if regs:
        out.append(f"Регуляторы давления {FLOOR_PRV[d['ps']['prv_floor']]}, настройка {fmt(x['prv_floor_set'] / M_PER_MPA)} МПа: {'; '.join(z.reg_text for z in regs).rstrip('.')}.")
    if d["fire"]["on"] and any(a["over"] for a in x.get("pk_rows", [])):
        out.append(f"У пожарных кранов {'регуляторы давления' if d['fire']['cut'] == 'prv' else 'диафрагмы'}: " + "; ".join([f"{a.code} — эт. {ranges(a.floors)}, отверстие {fmt(a.d, 1)} мм" for a in x["disks"]] if x.get("disks") else [f"{c} — эт. {ranges([a['floor'] for a in x['pk_rows'] if a['over'] and a['code'] == c])}" for c in dict.fromkeys(a["code"] for a in x["pk_rows"] if a["over"])]) + ".")
    for z in r.zones:
        if z.group and z.night and z.night.bad and z.night.way == "tank":
            out.append(f"{z.group.sysm}: ночью насосы отключаются при {fmt(z.night.out / M_PER_MPA)} МПа и включаются при {fmt(z.night.on / M_PER_MPA)} МПа, воду держит бак.")
    if x.get("fire_heads"):
        out.append("Патрубки ГМ-80 вывести наружу на высоту 1,20±0,15 м от земли, не дальше 200 м от пожарного гидранта, со светоотражающим указателем.")
    if any(g.fire for g in r.groups):
        out.append("Положение затворов насосной В2 («открыто», «закрыто») вывести на пожарный пост.")
    if x["ps_bypass"] or x["fire_bypass"]:
        out.append("По обводным линиям насосов вода идёт в сеть под напором ввода, когда насосы отключены.")
    if r.groups:
        out.append("Насосные агрегаты установить на виброизолирующие основания.")
    if x["reservoir"]:
        out.append(f"Приёмный резервуар: {x['tank'].text}." if x.get("tank") else "Объём резервуара определить отдельным расчётом.")
    miss = [e.name for e in r.scheme.els if e.kind in ("pump", "drain", "meter") and not e.model and e.counted]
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
        for f in x["fire_zones"]:
            rows.append([f.code, fmt(f.h_req, 1), "—", "—", "—", fmt(x["q_pk"] / LS, 1), kw([f.key])])
    return rows


def table(pg: Page, x: float, y: float, cols: list[tuple[str, float]], rows: list[list[str]], title: str, head: float = 15, rh: float = 8, left: int = 0) -> float:
    """Таблица с левым верхним углом (x, y). left — столбец с выравниванием влево. Возвращает нижнюю границу."""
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
            pg.cell(row[k], cx, y - head - rh * (i + 1), cx + cw, y - head - rh * i, (2.5,), "L" if k == left else "C")
        cx += cw
    pg.line((cx, y), (cx, yb))
    return yb


IND = [("Система", 40.0), ("Требуемый напор, м", 22.0), ("Сутки, м3/сут", 20.0), ("Час, м3/ч", 18.0), ("Секунда, л/с", 20.0), ("При пожаре, л/с", 20.0), ("Мощность, кВт", 22.0)]


SYS_NAMES = {"В0": "Водопровод до насосных установок", "В1": "Хозяйственно-питьевой водопровод", "В2": "Противопожарный водопровод", "Т3": "Горячая вода, подающий трубопровод", "Т4": "Горячая вода, циркуляционный трубопровод",
             "К": "Напорная линия дренажного насоса"}
Item = tuple[str, str, str, float]              # вид (pipe, sym, frame), блок или система, название, высота строки
SPLIT = (1, 2, 3)                               # во сколько столбцов пробовать сложить таблицу обозначений
LEG = (24.0, 76.0)
TAGS = {"PS": "реле давления", "PT": "датчик давления", "TE": "датчик температуры"}


def legend(p: Project, s: Scheme) -> list[Item]:
    """Только то, что есть на схеме: системы, затем обозначения."""
    out: list[Item] = []
    codes = sorted({a.sysm for a in s.segs}, key=lambda c: (list(SYS_NAMES).index(c[:2].rstrip(".")) if c[:2].rstrip(".") in SYS_NAMES else 9, c))
    for c in codes:
        name = SYS_NAMES.get(c.split(".")[0], "Трубопровод")
        out.append(("pipe", c, name + (f", зона {c.split('.')[1]}" if "." in c else ""), 7.0))
    used = {e.block for e in s.els} | {m[0] for m in s.marks if m[0] == "VORONKA"}
    for b, sym in SYMS.items():
        hh = sym.box[3] - sym.box[1]
        if b in used and hh <= 18 and sym.box[2] - sym.box[0] < LEG[0] - 2 and b != "PRIYAMOK":               # крупное оборудование подписано на самой схеме
            tags = sorted({e.tag for e in s.els if e.block == b} & set(TAGS))
            name = "Прибор: " + ", ".join(f"{t} — {TAGS[t]}" for t in tags) if b == "DATCHIK" and tags else sym.title + (" (PG)" if b == "MANOMETR" else "")
            out.append(("sym", b, name, max(7.0, hh + 2.4)))
    if any(ln.layer == "GRANITSA" for ln in s.lines):
        out.append(("frame", "", "Граница комплектной насосной установки", 9.0))
    return out


def columns(items: list[Item], n: int) -> list[list[Item]]:
    """Делит список на n столбцов примерно равной высоты."""
    total, out, acc = sum(a[3] for a in items), [[]], 0.0
    for a in items:
        if len(out) < n and acc >= total / n * len(out) - 1e-6:
            out.append([])
        out[-1].append(a)
        acc += a[3]
    return out


def draw_legend(pg: Page, x: float, y: float, cols: list[list[Item]]) -> None:
    pg.text("Условные обозначения", x + sum(LEG) * len(cols) / 2, y + 4, 3.5, "MC")
    for part in cols:
        yy = y
        pg.line((x, y), (x + sum(LEG), y))
        for i, (kind, ref, name, hh) in enumerate(part):
            ym = yy - hh / 2
            if kind == "pipe":
                pg.pipes.append(([(x + 2, ym - 1), (x + LEG[0] - 2, ym - 1)], ref))
                pg.text(ref, x + LEG[0] / 2, ym + 1.6, 2.5, "MC")
            elif kind == "frame":
                pg.dashes.append(Line([(x + 3, ym - 2.5), (x + LEG[0] - 3, ym - 2.5), (x + LEG[0] - 3, ym + 2.5), (x + 3, ym + 2.5), (x + 3, ym - 2.5)], "GRANITSA"))
            else:
                b = SYMS[ref].box
                pg.syms.append((ref, x + LEG[0] / 2 - (b[0] + b[2]) / 2, ym - (b[1] + b[3]) / 2, 0, {"TAG": {"MANOMETR": "PG"}.get(ref, "")}))
            pg.cell(name, x + LEG[0], yy - hh, x + sum(LEG), yy, (2.5,), "L")
            yy -= hh
            pg.line((x, yy), (x + sum(LEG), yy), i < len(part) - 1)
        for xx in (x, x + LEG[0], x + sum(LEG)):
            pg.line((xx, y), (xx, yy))
        x += sum(LEG)


def arrange(w: float, h: float, tw: float, ih: float, nh: float, free: Callable[[Box], bool], legs: list[tuple[float, float]]) -> tuple[tuple[float, float], tuple[float, float], tuple[int, float, float] | None] | None:
    """Места таблицы показателей, примечаний и условных обозначений: примечания над основной надписью, а если там схема — в свободном месте листа.
    legs — размеры таблицы обозначений при разном числе столбцов; ей места может и не найтись. None — формат мал."""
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
        t, n = spot(tw, ih), (right, 58 + nh)
    else:
        t, n = spot(tw, ih), spot(182, nh)
    if not t or not n:
        return None
    for i, (lw, lh) in enumerate(legs):
        g = spot(lw, lh)
        if g:
            return t, n, (i, *g)
    return t, n, None


def moved(pg: Page, p: Project, key: str, title: str, box: tuple[float, float, float, float]) -> tuple[float, float]:
    """Сдвиг таблицы мышью, но не дальше рамки листа."""
    a = p.shifts.get(key) or (0, 0)
    sx, sy = min(max(a[0], 22 - box[0]), pg.w - 7 - box[2]), min(max(a[1], 7 - box[1]), pg.h - 7 - box[3])
    pg.movs.append(Mov(key, title, (box[0] + sx, box[1] + sy, box[2] + sx, box[3] + sy)))
    return sx, sy


EDGE = 11.0                        # выноски и граница установки выступают за узел


def bare(pg: Page, gap: float = 8.0) -> Page:
    """Лист для экрана: только трубы и узлы, без рамки, таблиц и примечаний. Узлы, что стоят ниже магистралей, — на свободное место: полоса ниже, надписи крупнее.
    Работает с копией: чертёж, правки мышью и выпуск от этого вида не зависят."""
    s = pg.scheme
    if s is None:
        return pg
    mods = {m.key: m.rect for m in s.mods}
    home = [k for k in mods if not k.startswith(("circ", "drain"))]
    low = [(k, m) for k, m in mods.items() if k not in home]
    if not home:
        return pg

    def hull(bs: Iterable[Box]) -> Box:
        a = list(bs)
        return min(b[0] for b in a), min(b[1] for b in a), max(b[2] for b in a), max(b[3] for b in a)

    def owner(b: Box) -> str:
        return next((k for k, m in low if b[0] >= m[0] - EDGE and b[1] >= m[1] - EDGE and b[2] <= m[2] + EDGE and b[3] <= m[3] + EDGE), "")

    def of(pts: list[tuple[float, float]]) -> Box:
        return min(a[0] for a in pts), min(a[1] for a in pts), max(a[0] for a in pts), max(a[1] for a in pts)
    busy = [mods[k] for k in home] + [b for b in (of(a.pts) for a in s.segs) if not owner(b)]          # магистрали лежат вне узлов
    mine = {e.key: next((m.key for m in s.mods if m.key not in home and e.key in m.keys), "") for e in s.els}
    spots = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2, mine[e.key]) for e in s.els for b in [e.rect()]]
    # выноска идёт за своим элементом: её номер лежит у чужого узла не реже, чем у своего
    txt = [mine.get(t.id[2:], "") if t.id[:2] == "c:" else owner(t.rect()) for t in s.txts]
    line = [min(spots, key=lambda b, p=a.pts[0]: (b[0] - p[0]) ** 2 + (b[1] - p[1]) ** 2)[2] if a.layer == "VYNOSKA" and low else owner(of(a.pts)) for a in s.lines]
    real = {k: hull([m, *(t.rect() for t, w in zip(s.txts, txt, strict=True) if w == k), *(of(a.pts) for a, w in zip(s.lines, line, strict=True) if w == k)]) for k, m in low}          # с выносками и границей установки
    move: dict[str, tuple[float, float]] = {}
    for k in sorted(real, key=lambda k: real[k][1] - real[k][3]):
        x0, y0, x1, y1 = real[k]
        w, h, (a0, b0, a1, b1) = x1 - x0, y1 - y0, hull(busy)
        best: tuple[float, float, float, float] | None = None
        for i in range(int((a1 - a0) / 20) + 1):
            for j in range(int((b1 - b0 + h) / 4) + 5):
                x, y = a0 + 20 * i, b0 - h - gap + 4 * j
                for b in busy:
                    if b[0] < x + w + gap and b[2] > x - gap and b[1] < y + h + gap and b[3] > y - gap:
                        break
                else:
                    big = hull([*busy, (x, y, x + w, y + h)])
                    c = (big[3] - big[1] + (big[2] - big[0]) * 0.25, x, -y, y)
                    best = min(best, c) if best else c
        if best:
            move[k] = (best[1] - x0, best[3] - y0)
            busy.append((best[1], best[3], best[1] + w, best[3] + h))

    def d(b: Box) -> tuple[float, float]:
        return at(owner(b))

    def at(k: str) -> tuple[float, float]:
        return move.get(k, (0.0, 0.0))

    def go(pts: list[tuple[float, float]]) -> list[tuple[float, float]]:
        dx, dy = d(of(pts))
        return [(x + dx, y + dy) for x, y in pts]

    def shift(b: Box, by: tuple[float, float]) -> Box:
        return b[0] + by[0], b[1] + by[1], b[2] + by[0], b[3] + by[1]
    n = replace(s, els=[replace(e, x=e.x + a, y=e.y + b) for e in s.els for a, b in [at(mine[e.key])]], segs=[replace(a, pts=go(a.pts)) for a in s.segs], txts=[replace(t, x=t.x + a, y=t.y + b) for t, w in zip(s.txts, txt, strict=True) for a, b in [at(w)]],
                lines=[replace(a, pts=[(x + dx, y + dy) for x, y in a.pts]) for a, w in zip(s.lines, line, strict=True) for dx, dy in [at(w)]], marks=[(k, x + a, y + b, rot, att) for k, x, y, rot, att in s.marks for a, b in [d((x, y, x, y))]],
                movs=[replace(m, rect=shift(m.rect, d(m.rect))) for m in s.movs], mods=[replace(m, rect=shift(m.rect, at(m.key))) for m in s.mods], gaps=[(q[0], q[1]) for a in s.gaps for q in [go(list(a))]])
    x0, y0, x1, y1 = n.bounds()
    return Page(pg.title, pg.fmt, x1 - x0 + 12, y1 - y0 + 12, scheme=n, shift=(6 - x0, 6 - y0), tab=pg.tab)


def compose(p: Project, r: Result, wanted: str = "", rest: list[Page] | None = None) -> list[Page]:
    """Листы комплекта: схема и спецификация. Не помещается — берётся больший формат. rest — готовые остальные листы: при протяжке мышью меняется только первый."""
    p = p.on(r.data)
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
        x0, y0, x1, y1 = box[0] - dx, box[1] - dy, box[2] - dx, box[3] - dy
        for a in rects:                                # вызывается сотни раз за пересчёт
            if a[2] >= x0 and a[0] <= x1 and a[3] >= y0 and a[1] <= y1:
                return False
        return True
    items = legend(p, s) if p.data["pref"]["legend"] else []
    splits = [columns(items, n) for n in SPLIT] if items else []
    legs = [(sum(LEG) * len(c), max(sum(a[3] for a in t) for t in c)) for c in splits]
    placed = False
    best: Page | None = None
    roll = float(ceil((sx1 - sx0 + 300) / 50) * 50)          # больше любого формата ГОСТ 2.301: много насосов в четырёх зонах
    for name, w, h in [*FORMATS, (f"{roll:g}×1189", roll, 1189.0)]:
        if wanted != "auto" and name != wanted and best is None and (name, w, h) in FORMATS and FORMATS.index((name, w, h)) < [f[0] for f in FORMATS].index(wanted):
            continue
        title_h = 12
        if sx1 - sx0 > w - 35 or sy1 - sy0 > h - 20 - title_h:
            continue
        dx, dy = 25 - sx0, h - 10 - title_h - sy1
        tw = sum(c[1] for c in IND)
        spots = arrange(w, h, tw, ih, nh, lambda box, dx=dx, dy=dy: free(box, dx, dy), legs)
        if spots is None:
            continue
        (tx, top), (nx, ny), lg = spots
        pg = Page("Принципиальная схема водомерного узла и насосных установок", name, w, h, scheme=s, shift=(dx, dy), tab=f"Схема {name}")
        pg.text("Принципиальная схема водомерного узла и насосных установок", (20 + w - 5) / 2, h - 12, 5, "MC")
        sx, sy = moved(pg, p, "s:ind", "Основные показатели", (tx, top - ih + 10, tx + tw, top + 7))
        table(pg, tx + sx, top + sy, IND, ind, "Основные показатели")
        sx, sy = moved(pg, p, "s:notes", "Примечания", (nx, ny - 6 - 4.2 * len(ns), nx + 182, ny + 3))
        pg.text("Примечания", nx + 91.5 + sx, ny + sy, 3.5, "MC")
        for i, ln in enumerate(ns):
            pg.text(ln, nx + sx, ny - 6 - 4.2 * i + sy)
        if lg:
            i, lx, ly = lg
            sx, sy = moved(pg, p, "s:legend", "Условные обозначения", (lx, ly - legs[i][1], lx + legs[i][0], ly + 7))
            draw_legend(pg, lx + sx, ly + sy, splits[i])
            placed = True
        best = pg
        break
    if best is None:
        raise ValueError("схема не помещается ни на один формат — уменьшите число зон или насосов в группе")
    if rest is not None:
        frame(best, p, 1, len(rest) + 1)
        return [best, *rest]
    spec = spec_pages(s.spec, extras(p, r))
    pages = [best, *spec]
    if items and not placed:                          # на схеме места нет — отдельный лист, формат схемы не растёт
        pg = Page("Условные обозначения", "А3", 420, 297, tab="Обозначения")
        draw_legend(pg, 60, 270, splits[SPLIT.index(3)])
        pages.append(pg)
    if p.data["inlet"]["insert"]:
        from . import insert
        ins = insert.page(p, r)
        if ins:
            pages.append(ins)
    if r.x.get("room") and p.data["room"]["sheet"]:
        from . import room_sheet
        pages.append(room_sheet.page(r.x["room"]))
    for i, pg in enumerate(pages, 1):
        frame(pg, p, i, len(pages), small=pg in spec[1:])
    return pages


SPEC_COLS = [("Позиция", 20), ("Наименование и техническая характеристика", 130), ("Тип, марка, обозначение документа", 60), ("Код продукции", 35), ("Поставщик", 45), ("Ед. изм.", 20), ("Кол.", 20), ("Масса ед., кг", 25), ("Примечание", 40)]


def extras(p: Project, r: Result) -> list[dict]:
    """Материалы помимо схемы: трубы, фитинги, крепления и рамы по плану помещения, затем вписанное вручную."""
    from .room import approved  # room сам пользуется листами
    ro, pl = p.data["room"], r.x.get("room")
    rough = not approved(p, pl)                             # план не утверждён: трассу проложила программа, количества — предварительные
    rows = [{"name": a.name, "doc": a.doc, "len": a.qty, "unit": a.unit, "m1": a.mass, "note": "; ".join(t for t in ("предварительно" if rough else "", a.note) if t), "sec": ROUGH if rough else PLAN, "rough": rough} for a in pl.bom] if pl and ro["bom"] and ro["l"] and ro["w"] else []
    disks = [{"name": f"Диафрагма для пожарного крана DN {p.data['fire']['dn']}, отверстие {fmt(a.d, 1)} мм, {a.code}, эт. {ranges(a.floors)}", "len": a.n, "unit": "шт.", "note": r.x.get("disk_note", ""), "sec": "Пожарные краны"} for a in r.x.get("disks", [])]
    return disks + rows + p.pipes


PLAN = "Трубы, фитинги и крепления в помещении"
ROUGH = PLAN + ". Количества со знаком ≈ предварительные: посчитаны по автоматической трассе, уточнить после утверждения плана"


def spec_rows(rows: list[SpecRow], extra: list[dict]) -> list[list[str]]:
    out: list[list[str]] = []
    node = None
    for a in rows:
        if a.node != node:
            out.append(["", a.node, "", "", "", "", "", "", ""])
            node = a.node
        out.append([a.pos, a.name, a.model, a.code, a.maker, a.unit, fmt(a.qty, 0), fmt(a.mass, 2, True) if a.mass else "", a.note])
    if extra:
        n = len(rows)
        own = "Трубы, вписанные вручную" if any(t.get("sec") in (PLAN, ROUGH) for t in extra) else "Трубы обвязки"
        last = None
        for i, t in enumerate(extra, 1):
            sec = t.get("sec", own)
            if sec != last:
                out.append(["", sec, "", "", "", "", "", "", ""])
                last = sec
            out.append([str(n + i), t["name"], t.get("doc", ""), "", t.get("maker", ""), t.get("unit", "м"), ("≈ " if t.get("rough") else "") + fmt(t["len"], 1, True), fmt(t.get("m1"), 2, True) if t.get("m1") else "", t.get("note", "")])
    return out


def spec_pages(rows: list[SpecRow], extra: list[dict]) -> list[Page]:
    """Спецификация по форме 1 ГОСТ 21.110-2013 на листах А3."""
    data = spec_rows(rows, extra)
    pages: list[Page] = []
    title = "Спецификация оборудования, изделий и материалов"
    while data or not pages:
        pg = Page(title, "А3", 420, 297, tab=f"Спец. {len(pages) + 1}")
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
                pg.cell(c, cx, yy - rh, cx + w, yy, (3.5, 2.5) if sec else (2.5,), "L" if w in (130, 60) and not sec else "C")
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


__all__ = ["bare", "compose", "Page", "indicators", "notes", "spec_rows", "SPEC_COLS", "M_PER_MPA"]
