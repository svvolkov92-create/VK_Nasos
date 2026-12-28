"""Две формы мастерской: «Расчёт расходов воды» (13 граф) и «Баланс водопотребления и водоотведения» (19 граф).

Строки собираются один раз; из них — DOCX, XLSX и просмотр на экране.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Any

from . import VERSION
from . import flows as FL
from .project import Project, today
from .units import LS, M3H, fmt
from .water import M3D, Line, Table, group

DOC = "СП 30.13330.2020 табл. А.2"
# Строки табл. А.2 по порядку: первая цифра — номер в таблице, вторая — порядок подстроки внутри него. Сверено по копии текста, не по официальному изданию.
CLAUSE = {
    "Жилой дом с ваннами длиной от 1500 мм и душем": "1.6", "Жилой дом с сидячими ваннами и душем": "1.5", "Жилой дом с умывальниками, мойками и душами": "1.4", "Жилой дом с ваннами и газовыми водонагревателями": "1.3",
    "Жилой дом с ваннами и водонагревателями на твёрдом топливе": "1.2", "Жилой дом без ванн, с водопроводом и канализацией": "1.1", "Общежитие с общими душевыми": "2.1", "Общежитие с душами при всех комнатах": "2.2",
    "Общежитие с общими кухнями и душевыми на этажах": "2.3", "Гостиница с общими ваннами и душами": "3.1", "Гостиница с душами во всех номерах": "3.2", "Гостиница с ваннами в номерах, до 25 %": "3.3", "Гостиница с ваннами в номерах, до 75 %": "3.4",
    "Гостиница с ваннами во всех номерах": "3.5", "Больница с общими ваннами и душами": "4.1", "Больница с санузлами при палатах": "4.2", "Больница инфекционная": "4.3", "Санаторий с общими душами": "5.1", "Санаторий с душами при всех комнатах": "5.2",
    "Санаторий с ваннами при всех комнатах": "5.3", "Поликлиника, амбулатория": "6", "Детский сад дневной, кухня на полуфабрикатах": "7.1", "Детский сад дневной, кухня на сырье, прачечная": "7.2", "Детский сад круглосуточный, кухня на полуфабрикатах": "7.3",
    "Детский сад круглосуточный, кухня на сырье, прачечная": "7.4", "Прачечная механизированная (секундный расход — по технологии)": "8.1", "Прачечная немеханизированная": "8.2", "Административное здание, офис": "9.1",
    "Колледж, вуз с душами при спортзале и буфетом": "10", "Лаборатория учебного заведения": "11", "Школа с душами при спортзале, столовая на полуфабрикатах": "12.1", "Школа с продлённым днём": "12.2", "Интернат, учебная часть с душами при спортзале": "13.1",
    "Интернат, спальная часть": "13.2", "Аптека, торговый зал": "14.1", "Аптека, лаборатория": "14.2", "Предприятие питания, блюда в зале": "15.1", "Предприятие питания, блюда на дом": "15.2", "Магазин продовольственный": "16.1", "Магазин промтоварный": "16.2",
    "Парикмахерская": "17", "Кинотеатр": "18", "Клуб": "19", "Театр, зрители": "20.1", "Театр, артисты": "20.2", "Стадион, спортзал, зрители": "21.1", "Спортзал с душем": "21.2", "Спортзал, спортсмены с душем": "21.3",
    "Бассейн, пополнение 10 % в сутки": "22.1", "Бассейн, зрители": "22.2", "Бассейн, спортсмены с душем": "22.3", "Баня, мыльная с тазами и душем": "23.1", "Баня с оздоровительными процедурами и душем": "23.2", "Баня, душевая кабина": "23.3",
    "Баня, ванная кабина": "23.4", "Душевая бытовых помещений": "24", "Цех с тепловыделениями больше 84 кДж на м³/ч": "25.1", "Цех прочий": "25.2", "Полив травяного покрова": "26.1", "Полив футбольного поля": "26.2", "Полив прочих спортсооружений": "26.3",
    "Полив тротуаров, площадей, проездов": "26.4", "Полив зелёных насаждений, газонов, цветников": "26.5", "Заливка катка": "27"}
NO = "-"
SECTION = {"cold": "Холодная вода", "hot": "Горячая вода", "tot": "Холодная и горячая вода"}
# шапка «Расчёта расходов»: верхняя и нижняя строка графы, затем обозначения
FLOW_COLS: list[tuple[str, str, str, str, float]] = [
    ("Водопотребитель", "", "", "", 52), ("Обоснование", "Измеритель", NO, NO, 50), ("Кол-во потребителей в сутки", "Кол-во потребителей в час", "U", "U hr", 17), ("Кол-во приборов", "Кол-во смен", "N, шт", "n", 14),
    ("Период потребления в сутки", "Повышаю-щий коэфф.", "T, ч", "k", 17), ("Норма расхода в сутки", "Норма расхода в час", "q u, л/сут", "q hr u, л/ч", 17), ("Секундный расход прибором", "Часовой расход прибором", "q₀, л/с", "q₀ hr, л/ч", 17), ("P", "P hr", NO, NO, 13),
    ("NP", "NP hr", NO, NO, 14), ("α", "α hr", NO, NO, 13), ("Суточный", "Средний часовой", "Qсут, м³/сут", "qT, м³/ч", 18), ("Макс. часовой", "Мин. часовой", "qhr, м³/ч", "qhrmin, м³/ч", 18), ("Макс. секундный", "Макс. секундный (в м³/ч)", "q, л/с", "q, м³/ч", 18)]
# графы баланса: название, ширина, группа верхнего уровня, группа второго уровня, писать ли снизу вверх
BAL_COLS: list[tuple[str, float, str, str, bool]] = [
    ("№ пот-реби-теля", 9, "", "", False), ("Наименование потребителя", 52, "", "", False), ("Технологический процесс", 19, "", "", True), ("Количество часов работы", 11, "", "", True), ("Количество единиц оборудования", 13, "", "", True),
    ("Обоснование", 24, "Норма водопотребления", "", True), ("Расход на ед. оборуд., м³/сут наибольшего водопотребления", 13, "Норма водопотребления", "", True), ("Требуемое качество воды", 14, "Норма водопотребления", "", True),
    ("Общее водопотребление, м³/сут", 13, "", "", True), ("Городской водопровод", 12, "Источники водоснабжения, м³/сут", "", True), ("Артезианские скважины", 11, "Источники водоснабжения, м³/сут", "", True), ("Технический водопровод", 11, "Источники водоснабжения, м³/сут", "", True),
    ("Оборотноповторные системы", 11, "Источники водоснабжения, м³/сут", "", True), ("Безвозвратные потери, м³/сут", 12, "", "", True), ("Хозяйственно-бытовые", 12, "Водоотведение, м³/сут", "Городская канализация", True),
    ("Нормативно чистые", 11, "Водоотведение, м³/сут", "Городская канализация", True), ("Загрязненные механич. минерал. примесями", 13, "Водоотведение, м³/сут", "Городская канализация", True),
    ("Загрязненные химич. органич. и проч. примесями", 13, "Водоотведение, м³/сут", "Городская канализация", True), ("Водосток", 9, "Водоотведение, м³/сут", "", True)]


@dataclass
class Row:
    """Строка расчёта расходов: у каждой графы верхнее и нижнее значение. title у раздела — заголовок на всю ширину."""
    title: str
    kind: str = "line"                     # head | line | sum
    cells: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Form:
    title: str
    left: list[str]
    right: list[str]
    flows: list[Row] = field(default_factory=list)
    balance: list[list[str]] = field(default_factory=list)          # последняя строка — итог
    tail: list[str] = field(default_factory=list)


def basis(a: Line, c: dict) -> str:
    """Обоснование нормы. Норма заменена в проекте — ссылки на таблицу нет."""
    if any(v is not None for v in (c.get("norm") or {}).values()):
        return "Норма задана в проекте"
    k = CLAUSE.get(c["type"], "")
    return DOC + (f" п.{k}" if k else "")


def n3(v: float, nd: int = 3) -> str:
    return fmt(v, nd) if v else NO


def many(v: float) -> str:
    """Целое с пробелом между тысячами."""
    return f"{v:,.0f}".replace(",", "\u00a0")


def count(v: float) -> str:
    return many(v) if v else NO


def cells(u: float, uh: float, n: float, hours: str, norm: tuple[float, float], f: FL.Flow, kmin: list[list[float]], why: tuple[str, str] = ("", ""), day: float | None = None) -> list[tuple[str, str]]:
    """Графы 2–13. day — сутки, если они не из f."""
    q_day = f.q_day if day is None else day
    q_min = FL.min_hour(f, kmin)[0]
    return [why, (count(u), count(uh)), (count(n), NO), (hours, "1"), (n3(norm[0]), n3(norm[1])), (n3(f.q0, 4), n3(f.q0hr)), (n3(f.p, 4), n3(f.p_hr, 4)), (n3(f.np_), n3(f.np_hr)), (n3(f.alpha), n3(f.alpha_hr)),
            (n3(q_day / M3D), n3(f.q_t / M3H)), (n3(f.q_hr / M3H), n3(q_min / M3H)), (n3(f.q_s / LS), n3(f.q_s / M3H))]


def flow_rows(t: Table, cons: list[dict]) -> list[Row]:
    out: list[Row] = []
    hot = bool(t.total["hot"].q_day)
    pairs = list(zip(t.lines, cons, strict=True))
    live, lost = [a for a in pairs if not a[0].loss], [a for a in pairs if a[0].loss]
    for w in ("cold", "hot", "tot") if hot else ("cold",):
        out.append(Row(SECTION[w], "head"))
        qs: list[tuple[Line, FL.Group]] = []
        for a, c in live:
            g = group(c, a.norm, w)
            if g.qu <= 0:
                continue
            qs.append((a, g))
            out.append(Row(a.title, "line", cells(a.u, a.u_hr, a.n, fmt(g.hours, 0), (g.qu, g.qhr), a.flow[w], t.kmin, (basis(a, c), "1 " + a.per))))
        u, uh = sum(a.u for a, _ in qs), sum(a.u_hr for a, _ in qs)
        f = t.total[w]
        hours = sorted({g.hours for _, g in qs})
        span = f"{fmt(hours[0], 0)}–{fmt(hours[-1], 0)}" if len(hours) > 1 else fmt(hours[0], 0) if hours else NO
        day = sum(g.qu * a.u for a, g in qs) / 1000 * M3D
        mean = (sum(g.qu * a.u for a, g in qs) / u if u else 0.0, sum(g.qhr * a.u_hr for a, g in qs) / uh if uh else 0.0)
        n = sum(a.n for a, _ in qs)
        out.append(Row("Хозяйственно-питьевые нужды", "sum", cells(u, uh, n, span, mean, f, t.kmin, day=day)))
        loss = 0.0
        if w != "hot" and lost:                               # полив — только сутки: в час наибольшего водопотребления его не ведут
            for a, c in lost:
                v = a.flow["tot"].q_day
                loss += v
                out.append(Row(a.title, "line", [(basis(a, c), "1 " + a.per), (count(a.u), NO), (NO, NO), ("1", "1"), (n3(a.norm["qu"]), NO), *[(NO, NO)] * 4, (n3(v / M3D), NO), (NO, NO), (NO, NO)]))
            ul = sum(a.u for a, _ in lost)
            out.append(Row("Безвозвратные потери", "sum", [("", ""), (count(ul), NO), (NO, NO), ("1", "1"), (n3(loss / M3D * 1000 / ul if ul else 0.0), NO), *[(NO, NO)] * 4, (n3(loss / M3D), NO), (NO, NO), (NO, NO)]))
            u += ul
        total = cells(u, uh, n, span, ((day + loss) / M3D * 1000 / u if u else 0.0, mean[1]), f, t.kmin, day=day + loss)
        out.append(Row("ИТОГО", "sum", total))
    return out


def balance_rows(t: Table, cons: list[dict]) -> list[list[str]]:
    out = []

    def m(v: float) -> str:
        return fmt(v / M3D, 3, True) if v > 1e-12 else ""
    for i, (a, c) in enumerate(zip(t.lines, cons, strict=True), 1):
        q = a.flow["tot"].q_day
        out.append([str(i), a.title, "1 " + a.per, "1" if a.loss else fmt(a.norm["T"], 0) if a.norm.get("T") else "", many(a.u), basis(a, c), fmt(a.norm["qu"] / 1000, 6, True), "Питьевая", m(q), m(q), "", "", "", m(q - a.drain), m(a.drain), "", "", "", ""])
    q, d = sum(a.flow["tot"].q_day for a in t.lines), t.drain
    hours = max((a.norm.get("T") or 0 for a in t.lines if not a.loss), default=0)
    return [*out, ["", "ИТОГО", "", fmt(hours, 0) if hours else "", many(sum(a.u for a in t.lines)), "", "", "", m(q), m(q), "", "", "", m(q - d), m(d), "", "", "", ""]]


def heat(t: Table, loss: float) -> list[str]:
    if not t.heat_hr:
        return []

    def row(name: str, w: float) -> str:
        return f"{name} {many(w)} Вт / {many(w / 1.16)} ккал/ч / {fmt(w / 1.16 / 1e6, 3)} Гкал/ч"          # 1,16 Вт = 1 ккал/ч — как в п. 5.12 СП 30
    return [row("Максимальный часовой расчётный расход теплоты (тепловой поток для приготовления горячей воды в час с максимальным водопотреблением)", t.heat_hr),
            row("Средний часовой расчётный расход теплоты (тепловой поток для приготовления горячей воды в час со средним водопотреблением)", t.heat_t), *([row("в т. ч. учтены тепловые потери", loss)] if loss else [])]


def make(p: Project, t: Table, what: str) -> Form:
    """what: flows — расчёт расходов, balance — баланс."""
    o = p.data["obj"]
    cons = p.data["consumers"]
    now = datetime.now().strftime("%d.%m.%Y %H:%M")
    f = Form("РАСЧЁТ РАСХОДОВ ВОДЫ" if what == "flows" else "БАЛАНС ВОДОПОТРЕБЛЕНИЯ И ВОДООТВЕДЕНИЯ", [f"Объект: {o['name'] or ''}", f"Адрес: {o['address'] or ''}", f"Примечание: {o['code'] or ''}"],
             [f"Документ: Расчёт расходов от {today()}", f"Отчёт сформирован: {now}", f"Автор: {o['author'] or ''}"])
    if what == "flows":
        f.flows, f.tail = flow_rows(t, cons), heat(t, p.data["gvs"]["q_ht"] or 0.0)
    else:
        f.balance = balance_rows(t, cons)
    f.tail.append(f"Расчёт выполнен в программе ВК-Конструктор {VERSION} по СП 30.13330.2020.")
    return f


# ------------------------------------------------------------------------------ экран
def html(f: Form) -> str:
    esc = lambda s: escape(s)                                 # noqa: E731
    top = "".join(f"<tr><td>{esc(a)}</td><td align='right'>{esc(b)}</td></tr>" for a, b in zip(f.left, ["", "", f.right[2]], strict=True))
    out = [f"<h3 align='center'>{esc(f.title)}</h3><table width='100%'>{top}</table>"]
    tab = "<table border='1' cellspacing='0' cellpadding='3' width='100%' style='border-color:#c4c0b8;font-size:11px'>"
    if f.flows:
        out.append(tab + "<tr><td colspan='10'></td><td colspan='3' align='center'>Расчётные расходы воды</td></tr>")
        for k in range(4):
            out.append("<tr>" + "".join((f"<td rowspan='4' width='22%'>{esc(c[0])}</td>" if not k else "") if not j else f"<td align='center'>{esc(c[k])}</td>" for j, c in enumerate(FLOW_COLS)) + "</tr>")
        out.append("<tr>" + "".join(f"<td align='center'>{i + 1}</td>" for i in range(len(FLOW_COLS))) + "</tr>")
        for r in f.flows:
            if r.kind == "head":
                out.append(f"<tr><td colspan='{len(FLOW_COLS)}' align='center'><b>{esc(r.title)}</b></td></tr>")
                continue
            b, e = ("<b>", "</b>") if r.kind == "sum" else ("", "")
            out.append(f"<tr><td align='{'right' if b else 'left'}'>{b}{esc(r.title)}{e}</td>" + "".join(f"<td align='center'>{b}{esc(x)}<br>{esc(y)}{e}</td>" for x, y in r.cells) + "</tr>")
    else:
        out.append(tab + "<tr>" + "".join(f"<td align='center'>{esc((c[2] + ': ' if c[2] else '') + c[0])}</td>" for c in BAL_COLS) + "</tr><tr>" + "".join(f"<td align='center'>{i + 1}</td>" for i in range(len(BAL_COLS))) + "</tr>")
        for i, row in enumerate(f.balance):
            b, e = ("<b>", "</b>") if i == len(f.balance) - 1 else ("", "")
            out.append("<tr>" + "".join(f"<td align='{'left' if j == 1 and not b else 'center'}'>{b}{esc(s)}{e}</td>" for j, s in enumerate(row)) + "</tr>")
    return "".join(out) + "</table>" + "".join(f"<p style='margin:3px 0'>{esc(s)}</p>" for s in f.tail)


# ------------------------------------------------------------------------------ Word
def docx(f: Form, out: Path) -> None:
    """А4 альбомный, шапка таблицы повторяется на каждом листе."""
    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT as VA
    from docx.enum.table import WD_ROW_HEIGHT_RULE, WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH as AL
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Mm, Pt
    d = Document()
    s = d.sections[0]
    s.orientation, s.page_width, s.page_height = WD_ORIENT.LANDSCAPE, Mm(297), Mm(210)
    s.left_margin = s.right_margin = Mm(10)
    s.top_margin = s.bottom_margin = Mm(10)
    st = d.styles["Normal"]
    st.font.name, st.font.size = "Arial", Pt(7)
    st.element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")
    st.paragraph_format.space_after = st.paragraph_format.space_before = Pt(0)

    def write(c: Any, text: str, bold: bool = False, al: Any = AL.CENTER, up: bool = False, size: float = 7) -> None:
        q = c.paragraphs[0]
        q.alignment = al
        r = q.add_run(text)
        r.bold, r.font.size = bold, Pt(size)
        c.vertical_alignment = VA.CENTER
        if up:
            e = OxmlElement("w:textDirection")
            e.set(qn("w:val"), "btLr")
            c._tc.get_or_add_tcPr().append(e)

    def tight(t: Any, widths: list[float]) -> None:
        t.alignment, t.autofit = WD_TABLE_ALIGNMENT.CENTER, False
        pr = t._tbl.tblPr
        m = OxmlElement("w:tblCellMar")
        for side in ("left", "right"):
            e = OxmlElement(f"w:{side}")
            e.set(qn("w:w"), "28")
            e.set(qn("w:type"), "dxa")
            m.append(e)
        pr.append(m)
        for g, w in zip(t.columns, widths, strict=True):
            g.width = Mm(w)
        for row in t.rows:
            for i, c in enumerate(row.cells):
                c.width = Mm(widths[i])

    def repeat(row: Any) -> None:
        e = OxmlElement("w:tblHeader")
        e.set(qn("w:val"), "true")
        row._tr.get_or_add_trPr().append(e)

    def whole(row: Any) -> None:
        row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
    q = d.add_paragraph()
    q.alignment = AL.CENTER
    r = q.add_run(f.title)
    r.bold, r.font.size = True, Pt(9)
    t = d.add_table(rows=3, cols=2)
    for i, (a, b) in enumerate(zip(f.left, f.right, strict=True)):
        write(t.cell(i, 0), a, al=AL.LEFT)
        write(t.cell(i, 1), b, al=AL.RIGHT)
    d.add_paragraph().paragraph_format.space_after = Pt(2)
    if f.flows:
        ws = [c[4] for c in FLOW_COLS]
        k = 277 / sum(ws)
        ws = [w * k for w in ws]
        n = len(ws)
        t = d.add_table(rows=6, cols=n)
        t.style = "Table Grid"
        t.cell(0, 0).merge(t.cell(0, 9))
        write(t.cell(0, 10).merge(t.cell(0, 12)), "Расчётные расходы воды")
        write(t.cell(1, 0).merge(t.cell(4, 0)), FLOW_COLS[0][0])
        for j, c in enumerate(FLOW_COLS):
            for i in range(4) if j else ():
                write(t.cell(1 + i, j), c[i])
            write(t.cell(5, j), str(j + 1))
        for row in f.flows:
            if row.kind == "head":
                x = t.add_row()
                write(x.cells[0].merge(x.cells[-1]), row.title, True, size=8)
                e = OxmlElement("w:keepNext")
                x.cells[0].paragraphs[0]._p.get_or_add_pPr().append(e)
                continue
            a, b = t.add_row(), t.add_row()
            whole(a)
            whole(b)
            bold = row.kind == "sum"
            write(a.cells[0].merge(b.cells[0]), row.title, bold, AL.RIGHT if bold else AL.LEFT)
            a.cells[0].paragraphs[0].paragraph_format.keep_with_next = True
            for j, (u, v) in enumerate(row.cells, 1):
                write(a.cells[j], u, bold)
                write(b.cells[j], v, bold)
        heads = t.rows[:6]
    else:
        ws = [c[1] for c in BAL_COLS]
        k = 277 / sum(ws)
        ws = [w * k for w in ws]
        t = d.add_table(rows=4, cols=len(ws))
        t.style = "Table Grid"
        for name, lvl in (("Норма водопотребления", 0), ("Источники водоснабжения, м³/сут", 0), ("Водоотведение, м³/сут", 0), ("Городская канализация", 1)):
            js = [j for j, c in enumerate(BAL_COLS) if name == c[2 + lvl]]
            write(t.cell(lvl, js[0]).merge(t.cell(lvl, js[-1])), name)
        for j, (name, _, g1, g2, up) in enumerate(BAL_COLS):
            top = 2 if g2 else 1 if g1 else 0
            write(t.cell(top, j).merge(t.cell(2, j)) if top < 2 else t.cell(2, j), name, up=up)
            write(t.cell(3, j), str(j + 1))
        t.rows[2].height, t.rows[2].height_rule = Mm(30), WD_ROW_HEIGHT_RULE.AT_LEAST
        for i, cells_ in enumerate(f.balance):
            x = t.add_row()
            whole(x)
            last = i == len(f.balance) - 1
            for j, v in enumerate(cells_):
                write(x.cells[j], v, last, AL.LEFT if j == 1 and not last else AL.RIGHT if j == 1 else AL.CENTER)
        heads = t.rows[:4]
    tight(t, ws)
    for h in heads:
        repeat(h)
    d.add_paragraph()
    for text in f.tail:
        d.add_paragraph(text)
    d.core_properties.title, d.core_properties.author = f.title.capitalize(), f.right[2].removeprefix("Автор: ")
    d.save(str(out))


# ------------------------------------------------------------------------------ Excel
def number(s: str) -> Any:
    v = s.replace("\u00a0", "").replace(" ", "").replace("\u202f", "").replace(",", ".")
    try:
        return float(v)
    except ValueError:
        return s or None


def xlsx(p: Project, t: Table, out: Path) -> None:
    """Книга из двух листов по тем же формам. Числа — числами."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    from openpyxl.utils import get_column_letter as col
    wb = Workbook()
    line = Border(*[Side(style="thin")] * 4)

    def put(ws: Any, r: int, c: int, v: Any, bold: bool = False, al: str = "center", turn: int = 0, r2: int = 0, c2: int = 0, nd: int | None = None) -> None:
        if r2 or c2:
            ws.merge_cells(start_row=r, start_column=c, end_row=r2 or r, end_column=c2 or c)
        x = ws.cell(r, c, v)
        x.font, x.alignment = Font(name="Arial", size=8, bold=bold), Alignment(horizontal=al, vertical="center", wrap_text=True, textRotation=turn)
        if isinstance(v, float):
            x.number_format = "# ##0" if nd == 0 else "0." + "0" * (nd or 3)
        for i in range(r, (r2 or r) + 1):
            for j in range(c, (c2 or c) + 1):
                ws.cell(i, j).border = line
    for k, what in enumerate(("flows", "balance")):
        f = make(p, t, what)
        ws = wb.active if not k else wb.create_sheet()
        ws.title = "Расчёт расходов" if not k else "Баланс"
        n = len(FLOW_COLS) if not k else len(BAL_COLS)
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=n)
        ws["A1"], ws["A1"].font, ws["A1"].alignment = f.title, Font(name="Arial", size=11, bold=True), Alignment(horizontal="center")
        for i, (a, b) in enumerate(zip(f.left, f.right, strict=True), 2):
            ws.cell(i, 1, a).font = Font(name="Arial", size=8)
            x = ws.cell(i, n, b)
            x.font, x.alignment = Font(name="Arial", size=8), Alignment(horizontal="right")
        r = 6
        if not k:
            put(ws, r, 11, "Расчётные расходы воды", c2=13)
            put(ws, r + 1, 1, FLOW_COLS[0][0], r2=r + 4)
            for j, c in enumerate(FLOW_COLS, 1):
                for i in range(4) if j > 1 else ():
                    put(ws, r + 1 + i, j, c[i])
                put(ws, r + 5, j, j)
                ws.column_dimensions[col(j)].width = c[4] * 0.62
            top, r = r + 5, r + 6
            for row in f.flows:
                if row.kind == "head":
                    put(ws, r, 1, row.title, True, c2=n)
                    r += 1
                    continue
                b = row.kind == "sum"
                put(ws, r, 1, row.title, b, "right" if b else "left", r2=r + 1)
                for j, pair in enumerate(row.cells, 2):
                    for i in (0, 1):
                        put(ws, r + i, j, pair[i] if j == 2 else number(pair[i]), b, nd=0 if j in (3, 4, 5) else 4 if j == 8 or j == 7 and not i else 3)
                r += 2
        else:
            for name, lvl in (("Норма водопотребления", 0), ("Источники водоснабжения, м³/сут", 0), ("Водоотведение, м³/сут", 0), ("Городская канализация", 1)):
                js = [j for j, c in enumerate(BAL_COLS, 1) if name == c[2 + lvl]]
                put(ws, r + lvl, js[0], name, c2=js[-1])
            for j, (name, w, g1, g2, up) in enumerate(BAL_COLS, 1):
                put(ws, r + (2 if g2 else 1 if g1 else 0), j, name, turn=90 if up else 0, r2=r + 2)
                put(ws, r + 3, j, j)
                ws.column_dimensions[col(j)].width = w * 0.62
            ws.row_dimensions[r + 2].height = 95
            top, r = r + 3, r + 4
            for i, cells_ in enumerate(f.balance):
                last = i == len(f.balance) - 1
                for j, v in enumerate(cells_, 1):
                    put(ws, r, j, v if j in (2, 3, 6, 8) else number(v), last, "left" if j == 2 and not last else "right" if j == 2 else "center", nd=0 if j in (1, 4, 5) else 3)
                r += 1
        for text in f.tail:
            r += 1
            ws.cell(r, 1, text).font = Font(name="Arial", size=8)
        ws.freeze_panes = f"B{top + 1}"
        ws.print_title_rows = f"6:{top}"
        ws.page_setup.orientation, ws.page_setup.paperSize, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 9, 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
    wb.save(out)


__all__ = ["make", "html", "docx", "xlsx", "Form"]
