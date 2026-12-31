"""Выходные документы (ТЗ, разделы 7 и 8): отчёт, опросные листы, задания, текст ПЗ, спецификация, выпуск комплекта."""
from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import diff, dxf, papers, sheet, water, water_forms
from .charts import pump_chart
from .docx_kit import MISSING, ORANGE, YELLOW, Blank, HtmlKit, Kit, fields, render
from .engine import Calc
from .gaps import BLANK, page_of
from .motor import motor
from .norms import Norms, fire_height
from .project import ASSUMED, Project, today
from .result import ERROR, Option, Position, PumpGroup, Result
from .schema import CONS_NORM, FLOOR_PRV, GROUPS, active, get
from .select import STATUS, verdict
from .units import LS, M3H, M_PER_MPA, elev, fmt, ranges

Row = tuple[str, str, Any]              # ключ, показатель, значение (None — заполнить)
NEAR = "≈ — оценка по типовым данным двигателей той же мощности и класса: изготовитель этих чисел не публикует. Перед выбором автомата и кабеля сверьте их с табличкой двигателя."
SECTIONS = {"ЭОМ": "Электроснабжение", "АК": "Автоматизация, связь, пожарная сигнализация (АК, СС, АПС)", "АР": "Архитектурные решения", "КР": "Конструктивные решения", "ОВ": "Отопление и вентиляция",
            "ТМ": "Тепломеханические решения (ИТП)", "ПБ": "Пожарная безопасность", "НВ": "Наружные сети водоснабжения и канализации (НВ, НК)", "РСО": "Ресурсоснабжающая организация"}


GREEN = "E4F2E5"


class IssueError(RuntimeError):
    pass


def safe(name: str | None) -> str:
    return re.sub(r"[^\w .\-]", "_", name or "").strip() or "проект"


# ------------------------------------------------------------------------- отчёт
def report(p: Project, r: Result, norms: Norms, tpl: Path, out: Path | HtmlKit) -> None:
    c = Calc.show

    def build(k: Kit) -> None:
        holder = type("H", (), {"d": p.data, "disp": staticmethod(Calc.disp)})()
        k.h("1. Исходные данные")
        k.p("Статус: «задано» — подтверждено инженером, «допущение» — принято программой или условно (строки выделены), «не заполнено» — поле пусто, взято значение по соседним данным.", small=True)
        blank = {g.key for g in r.gaps}
        for g in GROUPS:
            rows, colors = [], {}
            for f in g.fields:
                if not active(f, p.data):
                    continue
                m = p.meta.get(f.key, {})
                if get(p.data, f.key) in (None, "") and not f.required:
                    continue
                if m.get("status") == ASSUMED or f.key in blank:
                    colors[(len(rows), -1)] = YELLOW
                rows.append([f.title, c(holder, f.key), "не заполнено" if f.key in blank else m.get("status", ""), m.get("source", "")])
            if rows:
                k.h(g.title, 2)
                k.table(["Показатель", "Значение", "Статус", "Источник"], rows, [75, 50, 22, 33], colors)
        k.h("Зоны", 2)
        k.table(["Зона", "Этажи", "Диктующий прибор", "Нижний прибор", "Hсв, м", "Потери В1, м", "Потери Т3, м", "Запас, м"],
                [[z["n"], z["floors"], elev(z["z"]), elev(z["z_low"]), fmt(z["h_free"], 1), "по участкам" if z["segments"] else "по схеме дома" if p.data["net"]["on"] else fmt(z["h_c"]), "по схеме дома" if p.data["net"]["on"] and not z["segments"] else fmt(z["h_h"]), fmt(z["reserve"], 1)] for z in p.data["zones"]], [14, 20, 28, 26, 20, 26, 26, 20])
        if p.data["cons"]["mode"] == "list":
            nn = {a["name"]: a for a in norms.data["consumers"]["value"]}
            k.h("Потребители", 2)
            k.table(["Потребитель", "Зона", "U", "N", *[t for _, t in CONS_NORM[:6]]],
                    [[a["type"], a["zone"], fmt(a["u"], 0), a["n"], *[fmt({**nn.get(a["type"], {}), **(a.get("norm") or {})}.get(q), 2, True) for q, _ in CONS_NORM[:6]]] for a in p.data["consumers"]], [48, 12, 14, 14, 16, 16, 16, 16, 14, 14], size=8)
        k.h("2. Расчёт")
        sec, n = "", 0
        for s in r.steps:
            if s.section != sec:
                sec, n = s.section, n + 1
                k.h(f"2.{n}. {sec}", 2)
            k.p(s.title, bold=True)
            k.p(f"{s.formula}\n{s.subst}\nРезультат: {s.result}" + (f"    [{s.ref}]" if s.ref else ""))
            if s.note:
                k.p(s.note, small=True)
        man = [v for v in r.vals if v.manual]
        if man:
            k.h("Значения, введённые вручную", 2)
            k.table(["Величина", "Принято", "По расчёту"], [[f"{v.section}: {v.title}", Calc.disp(v.fam, v.value, v.nd), Calc.disp(v.fam, v.computed, v.nd)] for v in man], [90, 45, 45], {(i, -1): ORANGE for i in range(len(man))})
        if p.data["net"]["on"]:
            k.h("Сеть дома: участки до диктующих приборов", 2)
            for net in r.x["house"].values():
                if net.sysm.startswith("В2") and not p.data["net"]["fire"]:
                    continue
                k.p(f"{net.sysm if net.sysm.startswith('В2') else f'Зона {p.data['zones'][net.zone]['n']}, {net.sysm}'}: {fmt(net.total)} м, эт. {net.f2}", bold=True)
                k.table(["Участок", "Квартир", "Расход, л/с", "DN", "Скорость, м/с", "Длина, м", "Потери, м"], [[s.name, fmt(s.units, 0) if s.units else "", fmt(s.q / LS), f"{s.pipe.dn:g}" if s.pipe else "", fmt(s.v) if s.pipe else "", fmt(s.length, 1) if s.pipe else "", fmt(s.h)] for s in net.segs], [66, 18, 20, 14, 22, 18, 20], size=8)
        k.h("3. Оборудование и графики насосов")
        k.table(["Позиция", "Принято", "Кто выбрал", "Запись базы"], [[q.title, f"{q.chosen.rec['maker']} {q.chosen.rec['model']}" if q.chosen else "не подобрано", "инженер" if q.by_user else "программа",
                "проверена" if q.chosen and q.chosen.rec.get("verified") else "не проверена"] for q in r.positions.values()], [70, 50, 30, 30])
        for g in r.groups:
            q = r.positions[g.key]
            if q.chosen:
                k.picture(pump_chart(g, q.chosen.rec), 165)
        regs = regulators(p, r)
        if regs:
            k.h("Регуляторы давления", 2)
            k.table(["Место", "DN", "До регулятора, м", "Настройка, МПа", "Расход, м³/ч", "Потери, м"], regs, [70, 14, 26, 24, 24, 22])
        for z in r.zones:
            if z.regs:
                k.p(f"Регуляторы на этажах. {z.reg_text}, настройка {fmt(r.x['prv_floor_set'] / M_PER_MPA)} МПа", bold=True)
                k.table(["Этаж", "Отметка прибора", "Напор без регулятора, м", "МПа"], [[a["floor"], elev(a["z"]), fmt(a["h"], 1), fmt(a["h"] / M_PER_MPA)] for a in z.regs], [25, 45, 55, 30])
        if r.x["fire_zones"] and len(r.x["fire_zones"]) > 1:
            k.h("Зоны В2", 2)
            k.table(["Система", "Отметка ПК", "Потери в сети, м", "Hтр, м", "Насосы, м"], [[f.code, elev(f.z_pk), fmt(f.h_net, 1), fmt(f.h_req, 1), fmt(f.group.h, 1) if f.group else "не нужны"] for f in r.x["fire_zones"]], [30, 35, 35, 35, 40])
        if r.x.get("pk_rows"):
            k.h("4. Напор у пожарных кранов по этажам")
            k.p("Гасимый напор — избыток над требуемым у ПК. Отверстие диафрагмы — по верхнему этажу группы, чтобы ему хватило напора; формула сверена с номограммой прил. Б СП 10.13130.2020.")
            pk = r.x["pk_rows"]
            k.table(["Система", "ПК", "Отметка", "Напор, м", "Давление, МПа", "Гасимый напор, м", "Диафрагма"], [[a["code"], a["floor"], elev(a["z"]), fmt(a["h"], 1), fmt(a["h"] / M_PER_MPA), fmt(a["excess"], 1), (f"{fmt(a['hole'], 1)} мм" if a.get("hole") else "регулятор") if a["over"] else "—"] for a in pk], [22, 13, 27, 27, 31, 34, 24], {(i, 6): YELLOW for i, a in enumerate(pk) if a["over"]})
        k.h("5. Правила состава схемы")
        k.table(["Условие", "Решение", "Где"], [[a["title"], a["result"], a["where"]] for a in r.rules] or [["—", "—", "—"]], [70, 75, 35])
        k.h("6. Журнал проверок")
        left = r.open_warnings(p.comments)
        if left:
            k.p(f"Выпущено без ответа на замечания: {len(left)}. Они отмечены «не рассмотрено».", small=True)
        k.table(["Уровень", "Проверка", "Факт", "Допустимо", "Норма", "Комментарий инженера"], [[a.level, a.title, a.actual, a.limit, a.ref, p.comments.get(a.code, "") or ("не рассмотрено" if a in left else "")] for a in r.journal if not a.code.startswith("as:")], [22, 50, 30, 28, 25, 25], size=8)
        k.h("7. Допущения")
        for g_ in r.gaps:
            k.li(f"{g_.title}: не заполнено, {g_.used}")
        for a in r.journal:
            if a.code.startswith("as:"):
                k.li(f"{a.title.removeprefix('Допущение: ')}: {a.actual}" + (f" ({p.meta[a.code[3:]].get('source')})" if p.meta.get(a.code[3:], {}).get("source") else ""))
        k.h("8. Использованные нормы")
        raw = norms.unverified()
        if raw:
            k.p(f"Не сверено с официальным текстом норм: {len(raw)} из {len(norms.used)}. В таблице у них стоит «нет».", small=True)
        k.table(["Величина", "Значение", "Документ", "Редакция", "Сверено"], [[a["title"], fmt(a["value"], 3, True) + " " + a["unit"].replace("—", "") if a["kind"] == "number" else "таблица", norms.ref(key), a["edition"], "да" if a["verified"] else "нет"]
                for key, a in ((q, norms.data[q]) for q in sorted(norms.used))], [60, 25, 50, 30, 15], size=8)
    render(tpl / "report.docx", out, {**fields(p), "title": "Расчёт водомерного узла и насосных установок"}, build)


# ------------------------------------------------------------------------- расчёт потребителей
def water_html(p: Project, r: Result, k: HtmlKit) -> None:
    """Оба расчёта для просмотра. Без даты и времени: по этому тексту видно, изменился ли документ."""
    k.title = "Расчёт расходов воды и баланс"
    t: water.Table = r.x["water"]
    k.out += [water_forms.html(water_forms.make(p, t, w)) for w in ("flows", "balance")]


WATER_FILES = {"flows": "Расчёт расходов воды", "balance": "Баланс водопотребления и водоотведения"}


def write_water(p: Project, r: Result, folder: Path, code: str) -> list[Path]:
    """Расчёт расходов и баланс — отдельными документами, как их прикладывают к проекту, и книга Excel с обоими."""
    t: water.Table = r.x["water"]
    out = []
    for w, name in WATER_FILES.items():
        out.append(folder / f"{code} {name}.docx")
        water_forms.docx(water_forms.make(p, t, w), out[-1])
    out.append(folder / f"{code} Расчёт расходов и баланс.xlsx")
    water_forms.xlsx(p, t, out[-1])
    return out


# ------------------------------------------------------------------------- протокол подбора
def protocol(p: Project, r: Result, tpl: Path, out: Path | HtmlKit) -> None:
    """Из чего выбирали и почему: насосы, счётчик, арматура."""
    def options(q: Position) -> list[Option]:
        ch = q.chosen
        rest = [o for o in q.options if ch is None or (o.rec.get("maker"), o.rec["model"]) != (ch.rec.get("maker"), ch.rec["model"])]
        ok, n = [], {}                                         # по два лучших от каждого изготовителя: видно, из чего выбирали
        for o in rest:
            m = o.rec.get("maker")
            if o.ok and n.get(m, 0) < 2:
                n[m] = n.get(m, 0) + 1
                ok.append(o)
        return ([ch] if ch else []) + ok[:8] + [o for o in rest if not o.ok][:3]

    def build(k: Kit) -> None:
        k.p("Первая строка каждой таблицы — принятый вариант. Ниже — другие подходящие и ближайшие отклонённые с причиной.", small=True)
        for q in [a for a in r.positions.values() if a.kind == "pump"]:
            g = next(a for a in r.groups if a.key == q.key)
            k.h(g.title)
            k.p(f"Требуется на группу {fmt(g.q / M3H, 1)} м³/ч ({fmt(g.q / LS)} л/с), напор {fmt(g.h, 1)} м. Насосов: {g.n_work} раб. + {g.n_res} рез. На один насос {fmt(g.q / g.n_work / M3H, 1)} м³/ч. Выбрал: {'инженер' if q.by_user else 'программа'}.")
            rows = []
            for o in options(q):
                m = o.metrics
                rows.append([o.rec["maker"], o.rec["model"], fmt(m["margin"] * 100, 0) + " %" if m.get("margin") is not None else "—", fmt(m["eta"] * 100, 0) + " %" if m.get("eta") else "—", fmt(o.rec.get("n"), 2, True), verdict(o, "pump")])
            k.table(["Изготовитель", "Марка", "Запас", "КПД", "кВт", "Вывод"], rows, [28, 34, 16, 15, 15, 72], {(0, -1): GREEN} if q.chosen else None, size=8)
            if q.chosen:
                k.p(f"Источник данных: {q.chosen.rec.get('source') or 'не указан'}{', ' + q.chosen.rec['url'] if q.chosen.rec.get('url') else ''}. Запись базы {'проверена' if q.chosen.rec.get('verified') else 'не проверена'}.", small=True)
                k.picture(pump_chart(g, q.chosen.rec), 150)
        for q in [a for a in r.positions.values() if a.kind == "meter"]:
            k.h(q.title)
            n = q.need
            k.p(f"Среднечасовой расход {fmt(n['q_avg'] / M3H)} м³/ч, секундный {fmt(n['q_max'] / LS)} л/с, " + (f"при пожаре {fmt(n['q_fire'] / LS)} л/с, " if q.key == "meter" else "") + f"минимальный {fmt(n['q_min'] / M3H, 3)} м³/ч.")
            k.table(["Изготовитель", "Марка", "Потери, м", "При пожаре, м", "Вывод"], [[o.rec["maker"], o.rec["model"], fmt(o.metrics["dh"]), fmt(o.metrics["dh_fire"]), verdict(o, "meter")] for o in options(q)], [28, 34, 20, 24, 74], {(0, -1): GREEN} if q.chosen else None, size=8)
        for a in p.variants:
            k.h("Рассмотренные варианты: " + a["title"][0].lower() + a["title"][1:])
            w = 130 / len(a["heads"])
            k.table(["Показатель", *a["heads"]], a["rows"], [50, *[w] * len(a["heads"])], {(i, a["chosen"] + 1): GREEN for i in range(len(a["rows"]))}, size=8)
            k.p(f"Выбран вариант «{a['heads'][a['chosen']]}», {a['date']}." + (f" Причина: {a['why']}." if a["why"] else ""), small=True)
        k.h("Арматура, баки, приборы")
        st = r.x["status"]
        k.table(["Поз.", "Наименование", "Марка", "Изготовитель", "Кол.", "Статус"], [[a.pos, a.name, a.model or MISSING, a.maker, fmt(a.qty, 0), STATUS[st[a.pos]]] for a in r.scheme.spec if r.scheme.el(a.keys[0]).kind not in ("pump", "meter") or st[a.pos] == "none"],
                [12, 66, 38, 26, 12, 26], size=8)
    render(tpl / "report.docx", out, {**fields(p), "title": "Протокол подбора оборудования"}, build)


# ------------------------------------------------------------------------- опросные листы
HEADS = "{n} шт., DN 80, наружу на высоте 1,20±0,15 м от земли, не дальше 200 м от гидранта, светоотражающий указатель (СП 10.13130.2020, п. 12.17, 12.18)"


def heads(r: Result) -> int:
    """Патрубков ГМ-80 на здание: у каждой зоны В2 свои."""
    return int(r.x["fire_heads"]) * len(r.x["fire_zones"])


def meters(p: Project, r: Result) -> int:
    """Сколько счётчиков на вводах."""
    return 1 if r.x["common_meter"] else int(p.data["inlet"]["count"])


def around(r: Result) -> str:
    return "на линии ввода мимо счётчика" if r.x["common_meter"] else "на обводной линии"


def pump_rows(p: Project, r: Result, g: PumpGroup, fire: bool) -> list[Row]:
    x, d = r.x, p.data
    hmin = x["h_in_min"] if not fire else x["h_in_fire"]
    if x["reservoir"]:
        hmin = d["ps"]["tank_level"] or 0
    hmax = x["h_in_max"] if not x["reservoir"] else d["ps"]["tank_level"] or 0
    q = r.positions[g.key].chosen
    ro = d["room"]
    rows: list[Row] = [
        ("q", "Подача установки, м³/ч (л/с)", f"{fmt(g.q / M3H, 1)} ({fmt(g.q / LS)})"), ("h", "Напор установки, м", fmt(g.h, 1)), ("hmin", "Напор на входе минимальный, м", fmt(hmin, 1)), ("hmax", "Напор на входе максимальный, м", fmt(hmax, 1)),
        ("n", "Насосов рабочих / резервных", f"{g.n_work} / {g.n_res}"), ("npsh", "Располагаемый NPSH, м", fmt(g.npsh_a, 1)), ("ctl", "Регулирование", "частотное, поддержание давления" if g.vfd else ("пуск по сигналу «Пожар»" if fire else "каскадное по давлению")),
        ("t", "Среда и температура", f"вода питьевая, {fmt(g.t, 0)} °C"), ("sig", "Сигналы в диспетчерскую", "питание, пуск, выход на режим, авария, давление на выходе" if fire else "работа, авария, сухой ход, давление на выходе"), ("dn", "DN коллекторов, всас / напор", f"{g.suction.dn:g} / {g.pressure.dn:g}" if g.suction and g.pressure else None),
        ("door", "Габарит проёма для заноса, м", f"{fmt(ro['door_w'])} × {fmt(ro['door_h'])}" if ro["door_w"] and ro["door_h"] else None), ("ref", "Предварительно подобрано", f"{q.rec['maker']} {q.rec['model']}, {fmt(q.rec.get('n'), 2, True)} кВт" if q else None)]
    z = next((z for z in r.zones if z.group is g), None)
    if z and z.night:
        n = z.night
        rows += [("qlo", "Наименьший расход ночью, м³/ч", fmt(n.q / M3H)), ("qmn", "Наименьшая допустимая подача насоса, м³/ч", fmt(n.q_low / M3H) + ("" if n.known else " — допущение, подтвердить"))]
        if n.bad:
            rows.append(("slp", "Работа ночью", {"tank": f"режим сна: включение при {fmt(n.on / M_PER_MPA)} МПа, отключение при {fmt(n.out / M_PER_MPA)} МПа, бак {fmt((g.tank_v or 0) * 1000, 0)} л", "small": "малый ночной насос в составе установки", "none": "без режима сна — подтвердить работу на малой подаче"}[n.way]))
    if fire:
        rows += [("alg", "Алгоритм пуска", "от кнопок у ПК и от сигнала АПС; при невыходе на режим — автоматическое включение резервного"), ("test", "Проверка расчётного расхода", "линия с расходомером, сброс в приямок (СП 10.13130.2020, п. 12.36)"), ("lines", "Всасывающих / напорных трубопроводов", f"{x['fire_lines']} / {x['fire_lines']}"),
                 ("sw", "Затворы", "с концевыми выключателями, сигналы «открыто» и «закрыто»"),
                 ("gm", "Патрубки ГМ-80 для пожарных машин", f"{x['fire_heads']} шт." if x["fire_heads"] else "нет"),
                 ("guard", "Защита резервного насоса", "без автоматического отключения по перегрузке, температуре и сухому ходу (СП 10.13130.2020, п. 12.3)"),
                 ("ez", "Электрозатворы", "на обводной линии счётчика, открыть одновременно с пуском" if x["bypass_electro"] else "нет"), ("pow", "Электроснабжение", "I категория надёжности")]
    else:
        rows += [("noise", "Ограничения по шуму", d["ps"]["noise"] or None)]
    return rows


def regulators(p: Project, r: Result) -> list[list[Any]]:
    """Регуляторы на схеме: место, DN, напор до, настройка, расход, потери."""
    return [[e.node, f"{e.dn:g}", fmt(e.params["before"], 1), fmt(e.params["set"] / M_PER_MPA), fmt(e.params["q"] / M3H, 1), fmt(e.params["dh"], 1) if e.params["dh"] is not None else "нет Kv"] for e in r.scheme.els if e.params.get("set")]


# пустое место документа, у которого есть поле в программе: {раздел: {строка: поле}}
CLICK = "Щёлкните выделенное место, чтобы заполнить его."
FIELD_OF = {"request": {"name": "obj.name", "addr": "obj.address", "use": "obj.purpose", "floors": "bld.floors", "height": "bld.height", "f_pk": "fire.n_pk", **dict.fromkeys(("cold_s", "cold_h", "cold_d", "k_h", "k_d", "hot_s", "hot_h", "hot_d"), "cons.mode"), "hot_g": "gvs.q_ht"}, "q": {"noise": "ps.noise", "door": "room.door_w", "rso": "tu.rso_meter", "data": "tu.rso_data", "pit": "room.pit_size", "wash": "wt.q_wash", "freq": "wt.wash"},
            "АР": {"l": "room.l", "w": "room.w", "h": "room.h", "d1": "room.door_w", "d2": "room.door_h", "snd": "ps.noise"}, "КР": {"pit": "room.pit_size"}, "РСО": {"data": "tu.rso_data"}, "ЭОМ": {"wt.p": "wt.power"}, "НВ": {"wash": "wt.q_wash"}, "ТМ": {"cir": "gvs.q_ht"}}


def filled(p: Project, sec: str, rows: list[Row]) -> list[Row]:
    """Пустые места, которые инженер заполнил в просмотре документов."""
    return [(k, a, p.fills.get(f"{sec}|{k}") if v is None else v) for k, a, v in rows]


def place(p: Project, sec: str, k: str, v: Any) -> Any:
    """Ячейка для просмотра: у пустой и у заполненной вручную — ссылка."""
    key = f"{sec}|{k}"
    if v is not None and key not in p.fills:
        return v
    f = FIELD_OF.get("q" if sec.startswith("q:") else sec, {}).get(k)
    return Blank(MISSING if v is None else str(v), f"go:{page_of(f)}#{f}" if f else f"fill:{key}")


def questionnaires(p: Project, r: Result) -> list[tuple[str, list[Row]]]:
    return [(t, filled(p, "q:" + t, rows)) for t, rows in _questionnaires(p, r)]


def _questionnaires(p: Project, r: Result) -> list[tuple[str, list[Row]]]:
    x, d = r.x, p.data
    out: list[tuple[str, list[Row]]] = []
    for g in r.groups:
        if g.key.startswith("jockey"):
            out.append((g.title, [("q", "Подача, м³/ч (л/с)", f"{fmt(g.q / M3H, 1)} ({fmt(g.q / LS)})"), ("h", "Напор, м", fmt(g.h, 1)), ("v", "Мембранный бак, л", fmt(g.tank_v * 1000, 0) if g.tank_v else None), ("ctl", "Управление", "по реле давления; отключение при пуске пожарных насосов"), ("t", "Среда и температура", f"вода питьевая, {fmt(g.t, 0)} °C")]))
        elif g.key.startswith("night"):
            out.append((g.title, [("q", "Подача, м³/ч (л/с)", f"{fmt(g.q / M3H, 1)} ({fmt(g.q / LS)})"), ("h", "Напор, м", fmt(g.h, 1)), ("ctl", "Управление", "частотное; работает, когда расход меньше допустимого для основных насосов"), ("t", "Среда и температура", f"вода питьевая, {fmt(g.t, 0)} °C")]))
        elif g.key == "circ":
            out.append((g.title, [("q", "Расход, м³/ч", fmt(g.q / M3H)), ("h", "Напор, м", fmt(g.h, 1)), ("t", "Температура, °C", fmt(g.t, 0)), ("mat", "Материал корпуса", "нержавеющая сталь или бронза"), ("n", "Насосов рабочих / резервных", "1 / 1")]))
        else:
            out.append((g.title, pump_rows(p, r, g, g.fire)))
    m, w, tu = x["meter"], d["wt"], d["tu"]
    out.append(("Счётчик воды на вводе", [("qmin", "Расход минимальный часовой, м³/ч", fmt(x["q_min"] / M3H, 3)), ("q", "Расход расчётный, л/с (м³/ч)", f"{fmt(x['q_in'] / LS)} ({fmt(x['q_in'] / M3H, 1)})"), ("qf", "Расход при пожаре, л/с", fmt((x["q_in"] + x["q_fire"]) / LS) if x["q_fire"] else "пожарного расхода нет"),
        ("dn", "DN и предварительная марка", f"{m['dn']:g}, {m['maker']} {m['model']}"), ("dh", "Потери при расчётном расходе, м", fmt(x["dh_m"])), ("n", "Количество", meters(p, r)), ("out", "Выходной сигнал", f"импульсный, {fmt(m['pulse'], 0)} л/имп" if m.get("pulse") else None),
        ("rso", "Требования РСО", tu["rso_meter"] or None), ("data", "Передача данных", tu["rso_data"] or None)]))
    for q in [a for a in r.positions.values() if a.kind == "meter" and a.key != "meter" and a.chosen]:
        rec, n = q.chosen.rec if q.chosen else {}, q.need
        out.append((q.title, [("qmin", "Расход минимальный часовой, м³/ч", fmt(n["q_min"] / M3H, 3)), ("q", "Расход расчётный, л/с (м³/ч)", f"{fmt(n['q_max'] / LS)} ({fmt(n['q_max'] / M3H, 1)})"), ("dn", "DN и предварительная марка", f"{rec['dn']:g}, {rec['maker']} {rec['model']}"),
            ("n", "Количество", 1), ("out", "Выходной сигнал", f"импульсный, {fmt(rec['pulse'], 0)} л/имп" if rec.get("pulse") else None)]))
    if d["wt"]["on"]:
        out.append(("Водоподготовка", [("q", "Производительность, м³/ч", fmt(w["q"] / M3H, 1)), ("p", "Давление на входе, МПа", fmt((x["h_in_min"] + x["dh_wt"]) / M_PER_MPA)), ("dh", "Допустимые потери, м", fmt(w["dh"], 1)), ("an", "Анализ воды", None), ("wash", "Расход промывки, м³/ч", fmt(w["q_wash"] / M3H, 1) if w["q_wash"] else None),
            ("freq", "Частота промывки", w["wash"] or None), ("place", "Место установки", "после счётчика, в водомерном узле")]))
    for z in r.zones:
        if z.group:
            g = z.group
            out.append((f"Мембранный бак {g.sysm}", [("v", "Объём, л", fmt(g.tank_v * 1000, 0) if g.tank_v else None), ("p", "Рабочее давление, МПа", fmt(z.h_out / M_PER_MPA)), ("p0", "Давление газа без воды, МПа", fmt(gas(z)) if g.tank_v else None), ("t", "Температура, °C", fmt(g.t, 0)), ("med", "Среда", "питьевая вода, мембрана с гигиеническим сертификатом")]))
    if x["bypass_electro"]:
        ip = x["inlet_pipe"]
        out.append((f"Затвор с электроприводом {around(r)}", [("dn", "DN / PN", f"{ip.dn:g} / {d['pref']['pn']}"), ("n", "Количество", d["inlet"]["count"]), ("u", "Напряжение", None), ("t", "Время открытия, с", None), ("fail", "Положение при отключении питания", None), ("sig", "Управление", "от сигнала «Пожар», сигналы «открыт» и «закрыт»")]))
    prv: list[Row] = []
    for i, (e, row) in enumerate(zip([e for e in r.scheme.els if e.params.get("set")], regulators(p, r), strict=True)):
        prv += [(f"p{i}", row[0], f"DN {row[1]}, до регулятора {row[2]} м, настройка {row[3]} МПа, расход {row[4]} м³/ч"), (f"k{i}", "Марка и Kv", e.model or None)]
    for z in r.zones:
        if z.regs:
            prv.append((f"z{z.idx}", f"На этажах, {FLOOR_PRV[d['ps']['prv_floor']]}", f"{z.reg_text}; до регулятора до {fmt(z.h_after, 1)} м, настройка {fmt(x['prv_floor_set'] / M_PER_MPA)} МПа"))
            if not d["ps"]["prv_n"]:
                prv.append((f"n{z.idx}", "Количество на этаж, шт.", None))
    if prv:
        out.append(("Регуляторы давления", prv))
    if d["room"]["pit"]:
        out.append(("Дренажный насос", [("n", "Насосов рабочих / резервных", "1 / 1 (СП 30.13330.2020, п. 20.14)"), ("q", "Подача, м³/ч", fmt(d["room"]["drain_q"] / M3H, 1) if d["room"]["drain_q"] else None), ("h", "Напор, м", fmt(d["room"]["drain_h"], 1) if d["room"]["drain_h"] else None), ("pit", "Размеры приямка, мм", d["room"]["pit_size"] or None), ("ctl", "Управление", "автоматическое, от поплавкового выключателя; сигнал о затоплении")]))
    return out


def gas(z: Any) -> float:
    """Давление газа в баке без воды, МПа: чуть ниже давления включения насоса, иначе бак отдаёт не всю воду."""
    n = z.night
    if n and n.bad and n.way == "tank":
        return max(n.on / M_PER_MPA - 0.02, 0.0)
    return max(z.h_out - (0 if z.group.vfd else 2), 0) * .9 / M_PER_MPA


def write_questionnaires(p: Project, r: Result, tpl: Path, folder: Path, only: set[str] | None = None) -> tuple[list[Path], list[str]]:
    files, missing = [], []
    for i, (title, rows) in enumerate(questionnaires(p, r), 1):
        if only is not None and title not in only:
            continue
        f = folder / f"{i:02d} {safe(title)}.docx"

        def build(k: Kit, rows: list[Row] = rows) -> None:
            k.table(["Показатель", "Значение"], [[a, MISSING if v is None else v] for _, a, v in rows], [90, 90], size=10)
            k.p("Выделенные поля заполняет исполнитель или поставщик.", small=True)
        render(tpl / "questionnaire.docx", f, {**fields(p), "title": "Опросный лист. " + title}, build)
        missing += [f"Опросный лист «{title}»: {a}" for _, a, v in rows if v is None]
        files.append(f)
    return files, missing


# ------------------------------------------------------------------------- задания смежникам
def power_class(p: Project, r: Result) -> str:
    """Категория электроснабжения хоз.-питьевых насосов: СП 30.13330.2020, п. 13.20."""
    if p.data["bld"]["fclass"] != "Ф1.3":
        return "II, если допустим короткий перерыв; иначе особая (СП 30.13330.2020, п. 13.20)"
    high = fire_height(p.data["bld"]) > 28 and r.x["q_in"] > 5 * LS
    return ("II" if high else "III") + " (СП 30.13330.2020, п. 13.20)"


def electro(g: PumpGroup, rec: dict[str, Any], cls: str) -> list[Row]:
    """Строки задания ЭОМ на одну насосную группу. Насос не выбран — пустые места."""
    m, t, out = motor(rec), g.title, []

    def row(k: str, title: str, v: Any) -> None:
        out.append((f"{g.key}.{k}", f"{t}: {title}", v))
    ia, work, all_ = m.start, g.n_work, g.n_work + g.n_res
    soft, near = g.vfd, "≈ " if m.est & {"i", "ik"} else ""
    row("m", "насос", f"{rec['maker']} {rec['model']}" if rec else None)
    row("n", "рабочих / резервных, шт.", f"{work} / {g.n_res}")
    row("p", "мощность одного двигателя, кВт", ("мокрый ротор" if m.wet else fmt(g.p_motor, 2, True)) if g.p_motor else None)
    row("p1", "мощность одного насоса из сети, кВт", m.text("p1", 3 if m.wet else 2))
    row("u", "питание", m.supply)
    row("i", "номинальный ток одного насоса, А", m.text("i", 2))
    row("cos", "cos φ", m.text("cos", 2) or ("изготовитель не даёт" if rec else None))
    if not m.wet:
        row("eff", "КПД двигателя, %", m.text("eff"))
        row("ik", "пусковой ток при прямом пуске, А", f"{near}{fmt(ia, 0)}" if ia else None)
        row("rpm", "обороты при 50 Гц, 1/мин", m.text("rpm", 0))
    row("reg", "пуск и регулирование", ("преобразователь частоты, пуск плавный" + (f"; рабочая частота около {fmt(g.ratio * m.f, 0)} Гц" if g.ratio else "")) if soft else "без регулирования" if m.wet else "без преобразователя частоты")
    row("ip", "исполнение", m.body or ("изготовитель не даёт" if rec else None))
    if m.starts:
        row("h", "пусков в час, не больше", fmt(m.starts, 0))
    row("s", "мощность группы: все / рабочие, кВт", f"{fmt(g.p_motor * all_, 3 if m.wet else 2, True)} / {fmt(g.p_motor * work, 3 if m.wet else 2, True)}" if g.p_motor else None)
    row("si", "ток рабочих насосов, А", ("≈ " if "i" in m.est else "") + fmt(m.i * work, 1) if m.i else None)
    row("c", "категория надёжности", "I (СП 10.13130.2020, п. 12.5)" if g.fire else cls)
    return out


def task_table(k: Any, rows: list[tuple[str, str, Any]], changed: set[str] | None = None, size: float = 9) -> None:
    """Задание таблицей. Насосные группы — столбцами: электрику нужна строка «ток» по всем насосам сразу."""
    keys, changed = [a[:-4] for a, _, _ in rows if a.endswith(".reg")], changed or set()
    for i in range(0, len(keys), 4):
        part = keys[i:i + 4]
        cells = {a: (t, v) for a, t, v in rows if a.rpartition(".")[0] in part}
        lines = dict.fromkeys(a.rpartition(".")[2] for a in cells)
        names = {a.rpartition(".")[2]: t.partition(": ")[2] for a, (t, _) in cells.items()}
        head = [cells[g + ".reg"][0].partition(": ")[0].removeprefix("Насосная установка ") for g in part]
        w = 128 / len(part)
        k.table(["Насосы", *(h[:1].upper() + h[1:] for h in head)], [[names[n][:1].upper() + names[n][1:], *(cells.get(f"{g}.{n}", ("", "—"))[1] for g in part)] for n in lines], [52, *[w] * len(part)],
                {(y, x): ORANGE for y, n in enumerate(lines) for x, g in enumerate(part, 1) if cells.get(f"{g}.{n}", ("",))[0] in changed}, size=9)
    rest = [(a, t, v) for a, t, v in rows if a.rpartition(".")[0] not in keys]
    k.table(["Показатель", "Значение"], [[t, v] for _, t, v in rest], [95, 85], {(i, -1): ORANGE for i, (_, t, _) in enumerate(rest) if t in changed}, size=size)
    if any(str(v).startswith("≈") for a, _, v in rows if a.rpartition(".")[0] in {*keys, "dr", "ez"}):
        k.p(NEAR, small=True)


def tasks(p: Project, r: Result) -> dict[str, list[Row]]:
    return {sec: filled(p, sec, rows) for sec, rows in _tasks(p, r).items()}


def _tasks(p: Project, r: Result) -> dict[str, list[Row]]:
    p = p.on(r.data)                                       # пустые поля уже заменены принятыми
    x, d, fl = r.x, p.data, r.flows
    ro, w = d["room"], d["wt"]
    t: dict[str, list[Row]] = {}
    eo: list[Row] = []
    for g in r.groups:
        q = r.positions[g.key].chosen
        eo += electro(g, q.rec if q else {}, power_class(p, r))
    total, work = sum((g.p_motor or 0) * (g.n_work + g.n_res) for g in r.groups), sum((g.p_motor or 0) * g.n_work for g in r.groups)
    if total:
        eo += [("sum", "Мощность всех насосов с резервными, кВт", fmt(total, 2, True)), ("sum1", "Из них рабочих, с пожарными, кВт", fmt(work, 2, True))]
    if x["bypass_electro"]:
        rec, m = x["power"].get("evalve") or {}, motor(x["power"].get("evalve") or {})
        eo += [("ez.n", f"Электрозатвор {around(r)}, шт.", str(d["inlet"]["count"])), ("ez.p", "Электрозатвор: мощность, кВт", fmt(rec["n"], 3, True) if rec.get("n") else None)]
        if rec:
            eo += [("ez.u", "Электрозатвор: питание", m.supply), ("ez.i", "Электрозатвор: номинальный ток, А", m.text("i", 2) or "изготовитель не даёт")]
        eo.append(("ez.c", "Электрозатвор: категория надёжности", "I"))
    if ro["pit"]:
        rec, m = x["power"].get("drain") or {}, motor(x["power"].get("drain") or {})
        eo += [("dr.n", "Дренажный насос: рабочих / резервных, шт.", "1 / 1"), ("dr.p", "Дренажный насос: мощность, кВт", fmt(rec["n"], 2, True) if rec.get("n") else None)]
        if rec:
            eo += [("dr.p1", "Дренажный насос: мощность из сети, кВт", m.text("p1", 2)), ("dr.u", "Дренажный насос: питание", m.supply), ("dr.i", "Дренажный насос: номинальный ток, А", m.text("i", 2))]
        if x.get("fire_group"):
            eo.append(("dr.c", "Дренажный насос: категория надёжности", "I — в подвальной пожарной насосной (СП 10.13130.2020, п. 12.23)"))
    if x.get("fire_group"):
        eo.append(("sign", "Табло у входа", "«Насосная станция пожаротушения», от сети аварийного освещения (СП 10.13130.2020, п. 12.15)"))
    if w["on"]:
        eo.append(("wt.p", "Водоподготовка: мощность, кВт", fmt(w["power"] / 1000, 2) if w["power"] else None))
    eo.append(("place", "Место шкафов управления", None))
    t["ЭОМ"] = eo
    ak: list[Row] = []
    for z in r.zones:
        if z.group:
            s = z.group.sysm
            ak += [(s + ".in", f"{s}: сигналы насосной установки", "работа, авария, сухой ход, давление на входе и выходе"), (s + ".set", f"{s}: поддерживаемое давление на выходе, МПа", fmt(z.h_out / M_PER_MPA))]
    ak.append(("m", "Счётчик на вводе", f"импульсный выход, {fmt(x['meter']['pulse'], 0)} л/имп" if x["meter"].get("pulse") else None))
    for q in [a for a in r.positions.values() if a.kind == "meter" and a.key != "meter" and a.chosen]:
        ak.append((q.key, q.title, "импульсный выход"))
    if d["gvs"]["scheme"] == "closed" and d["gvs"]["meter"] == "tm":
        ak.append(("m2", "Счётчики на подпитке ГВС", "импульсный выход"))
    if x.get("fire_group"):
        ak += [("f0", "Затворы насосной В2", "концевые выключатели, сигналы «открыто» и «закрыто» на пожарный пост"), ("f1", "Пуск насосов В2", "от кнопок у ПК, от сигнала АПС и местный; через заданное время контроль давления на выходе, при отсутствии — включение резервного"), ("f2", "Сигналы В2", "питание, пуск, выход на режим, авария, отключение автоматики")]
    if any(g.key.startswith("jockey") for g in r.groups):
        ak.append(("fj", "Жокей-насос В2", "включение и отключение по реле давления; отключение при пуске пожарных насосов; работа, авария"))
    if x["bypass_electro"]:
        ak.append(("ez", f"Электрозатвор {around(r)}", "открыть одновременно с пуском насосов В2; сигналы «открыт», «закрыт», «авария»"))
    if x.get("fire_group"):
        ak.append(("tel", "Связь насосной с пожарным постом", "телефонная или другая оперативная (СП 10.13130.2020, п. 12.14)"))
    if ro["pit"]:
        ak.append(("pit", "Приямок", "сигнал о затоплении"))
    t["АК"] = ak

    def dim(v: float | None) -> str | None:
        return fmt(v) if v else None
    t["АР"] = [("l", "Помещение: длина, м", dim(ro["l"])), ("w", "Помещение: ширина, м", dim(ro["w"])), ("h", "Помещение: высота, м", dim(ro["h"])), ("d1", "Проём для заноса, ширина, м", dim(ro["door_w"])), ("d2", "Проём для заноса, высота, м", dim(ro["door_h"])),
               ("dr", "Дверь", "открывание наружу; для пожарных насосов — отдельный выход наружу или на лестничную клетку" if x.get("fire_group") else "открывание наружу"), ("fin", "Отделка", "влагостойкая, пол с уклоном к приямку" if ro["pit"] else "влагостойкая"),
               ("snd", "Звукоизоляция", d["ps"]["noise"] or None), ("nb", "Соседство с жилыми помещениями", "есть — размещение не допускается (СП 30.13330.2020, п. 13.6; СанПиН 2.1.3684-21, п. 137)" if d["bld"]["near_living"] else "нет"), ("t", "Отметка пола насосной", elev(d["bld"]["z_pump"]))]
    if x.get("fire_group"):
        t["АР"].append(("sep", "Отделение пожарной насосной", "противопожарные стены 2-го типа или перегородки 1-го типа, перекрытия 3-го типа (СП 10.13130.2020, п. 12.11)"))
    if x.get("tank"):
        t["АР"].append(("res", "Приёмный резервуар: место", f"{x['tank'].text}; проходы 0,7 м, со стороны поплавкового клапана 1 м, над баком 0,6 м (СП 30.13330.2020, п. 14.5)"))
    if x["fire_heads"]:
        t["АР"].append(("gm", "Патрубки ГМ-80 на фасаде", HEADS.format(n=heads(r))))
    kr: list[Row] = []
    for g in r.groups:
        q = r.positions[g.key].chosen
        mass = q.rec.get("mass") if q else None
        kr += [(g.key + ".m", f"{g.title}: масса насосов без рам и воды, кг", f"{g.n_work + g.n_res} × {fmt(mass, 1, True)}" if mass else None), (g.key + ".mw", f"{g.title}: масса в рабочем состоянии, кг", None), (g.key + ".f", f"{g.title}: размеры фундамента, мм", None)]
    if r.groups:
        kr.append(("vib", "Основания", "виброизолирующие, с гибкими вставками на трубах"))
    if x.get("tank"):
        rt = x["tank"]
        kr.append(("res", "Приёмный резервуар: масса воды, т", f"{rt.n} × {fmt(rt.one, 1)}; нагрузка от столба воды {fmt(rt.level, 1)} м"))
    kr += [("op", "Отверстия с отметками", None), ("pit", "Приямок, мм", (ro["pit_size"] or None) if ro["pit"] else "не требуется"), ("in", "Ввод: отметка оси", elev(d["inlet"]["z"]))]
    t["КР"] = kr
    heat = sum(g.p_shaft / 1000 * g.n_work * 0.15 for g in r.groups if not g.fire)
    t["ОВ"] = [("t", "Температура в помещении, °C", "от +5 до +35, влажность не больше 80 % (СП 10.13130.2020, п. 12.12)" if x.get("fire_group") else "не ниже +5 (СП 30.13330.2020, п. 12.5)"), ("q", "Тепловыделения двигателей, кВт (оценка: 15 % мощности на валу)", fmt(heat) if r.groups else "нет"), ("v", "Вентиляция", "приточно-вытяжная, кратность по заданию ОВ")]
    if d["gvs"]["scheme"] != "none":
        g_out = x.get("gvs_out", {})
        tm: list[Row] = [("qh", "Расход Т3, наибольший часовой, м³/ч", fmt(fl["hot"].q_hr / M3H)), ("qs", "Расход Т3, секундный, л/с", fmt(fl["hot"].q_s / LS, 3)), ("cir", "Расход Т4, л/с", fmt(x["circ"]["q"] / LS, 3) if x.get("circ") else None), ("qq", "Теплота на ГВС, кВт", fmt(x["q_heat"] / 1000, 1) if x.get("q_heat") else None),
                         ("t1", "Температура горячей / холодной воды, °C", f"{fmt(d['gvs']['t_hot'], 0)} / {fmt(d['gvs']['t_cold'], 0)}")]
        tm += [(f"p{i}", f"{a['code']}: давление холодной воды к теплообменнику, МПа (DN {a['dn']:g})", fmt(a["h"] / M_PER_MPA)) for i, a in g_out.items()]
        if d["gvs"]["scheme"] == "closed":
            tm.append(("dh", "Допустимые потери в теплообменнике, м", fmt(d["gvs"]["dh_hx"], 1)))
        t["ТМ"] = tm
    if d["fire"]["on"]:
        fr = d["fire"]
        t["ПБ"] = [("j", "Число струй и расход", f"{fr['jets']} × {fmt(fr['q_jet'] / LS, 1)} л/с"), ("pk", "Пожарный кран", f"DN {fr['dn']}, ствол {fr['nozzle']} мм, рукав {fr['hose']} м, струя {fmt(fr['jet_h'], 0)} м"), ("h", "Напор у диктующего ПК, м", fmt(x["h_pk"], 1)), ("ht", "Требуемый напор В2, м", fmt(x["h_fire"], 1)),
                   ("s", "Схема питания", {"sep": "раздельная система В2", "aupt": "совмещённая с АУПТ"}.get(fr["system"], "объединённая с В1") + (", пожарные насосы" if x.get("fire_group") else ", от сети без насосов")), ("d", "Этажей с регуляторами у ПК" if fr["cut"] == "prv" else "Этажей с диафрагмами у ПК", str(sum(a["over"] for a in x.get("pk_rows", [])))), ("tm", "Время работы ПК, ч", fmt(d["aupt"]["time"] / 3600, 1, True) + " — как у АУПТ" if fr["system"] == "aupt" else "не менее 1 (СП 10.13130.2020, п. 6.1.23)"),
                   ("ln", "Трубопроводов к насосам и от них", f"{x['fire_lines']} и {x['fire_lines']}" if x.get("fire_group") else "насосов нет"), ("gm", "Патрубки ГМ-80 для пожарных машин", HEADS.format(n=heads(r)) if x["fire_heads"] else "нет")]
        if x.get("disks"):
            t["ПБ"].append(("dk", "Отверстия диафрагм, мм", "; ".join(f"{a.code}, эт. {ranges(a.floors)} — {fmt(a.d, 1)}" for a in x["disks"])))
        if len(x["fire_zones"]) > 1:
            t["ПБ"] += [(f.key + ".z", f"{f.code}: требуемый напор, м", fmt(f.h_req, 1) + (f"; насосы {fmt(f.group.h, 1)} м" if f.group else "; насосы не нужны")) for f in x["fire_zones"]]
        if d["aupt"]["on"]:
            t["ПБ"] += [("a", "АУПТ: расход, л/с, и напор, м", f"{fmt(d['aupt']['q'] / LS, 1)}; {fmt(d['aupt']['h'], 1)}")]
    ip = x["inlet_pipe"]
    t["НВ"] = [("n", "Число вводов", str(d["inlet"]["count"])), ("dn", "Труба ввода", f"DN {ip.dn:g}, {ip.title}"), ("z", "Отметка оси ввода", elev(d["inlet"]["z"]) + (f" (абс. {fmt(d['bld']['zero'] + d['inlet']['z'])})" if d["bld"]["zero"] is not None else "")), ("qd", "Расход, м³/сут", fmt(fl["tot"].q_day * 86400)),
               ("qh", "Расход, м³/ч", fmt(x["q_in_hr"] / M3H)), ("qs", "Расход, л/с", fmt(x["q_in"] / LS)), ("qf", "Расход при пожаре, л/с", fmt((x["q_in"] + x["q_fire"]) / LS) if x["q_fire"] else "нет"), ("dr", "Сброс дренажа", None if ro["pit"] else "нет")]
    if w["on"]:
        t["НВ"].append(("wash", "Сброс промывных вод, м³/ч", fmt(w["q_wash"] / M3H, 1) if w["q_wash"] else None))
    if x["fire_heads"]:
        t["НВ"].append(("gm", "Пожарные гидранты", "не дальше 200 м от патрубков ГМ-80 (СП 10.13130.2020, п. 12.18)"))
    m, pos = x["meter"], r.positions["meter"].chosen
    assert pos is not None
    t["РСО"] = [("m", "Счётчик", f"{m['maker']} {m['model']}, DN {m['dn']:g}, {meters(p, r)} шт."), ("q", "Расходы: м³/сут; м³/ч; л/с", f"{fmt(fl['tot'].q_day * 86400)}; {fmt(x['q_in_hr'] / M3H)}; {fmt(x['q_in'] / LS)}"), ("dh", "Потери в счётчике, м", fmt(x["dh_m"])),
                ("by", "Обоснование обводной линии", (f"потери в счётчике при пожаре {fmt(pos.metrics['dh_fire'])} м больше {fmt(pos.metrics['lim_fire'], 1)} м; затвор с электроприводом" if x["bypass_electro"] else "один счётчик на два ввода; вводы проходят мимо него через опломбированные закрытые задвижки (СП 30.13330.2020, п. 12.10, 12.12)" if x["common_meter"] else "один ввод в здание (СП 30.13330.2020, п. 12.10); задвижка опломбирована закрытой") if x["bypass"] else "обводной линии нет"),
                ("sch", "Схема узла учёта", "лист 1 чертежа"), ("data", "Передача данных", d["tu"]["rso_data"] or None)]
    return t


def write_tasks(p: Project, r: Result, tpl: Path, folder: Path, only: set[str] | None = None) -> tuple[list[Path], list[str]]:
    """Задания с номером редакции. Изменённые строки выделяются, к заданию прилагается «было — стало»."""
    files, missing = [], []
    for sec, rows in tasks(p, r).items():
        if only is not None and sec not in only:
            continue
        now = {k: [a, MISSING if v is None else str(v)] for k, a, v in rows}
        old = p.tasks.get(sec)
        diff: list[list[str]] = []
        if old:
            was = old["rows"]
            diff = [[now.get(k, was.get(k))[0], was.get(k, ["", "—"])[1], now.get(k, ["", "исключено"])[1]] for k in dict.fromkeys([*now, *was]) if was.get(k, ["", None])[1] != now.get(k, ["", None])[1]]
        rev = 0 if not old else old["rev"] + (1 if diff else 0)
        changed = {d[0] for d in diff}
        num = f"{p.data['obj']['code'] or '____'}-{sec}"
        f = folder / f"{safe('Задание ' + sec)} изм.{rev}.docx"

        def build(k: Kit, now: dict = now, diff: list = diff, changed: set = changed, sec: str = sec, rev: int = rev, num: str = num) -> None:
            k.p(f"Раздел: {SECTIONS[sec]}. Задание № {num}, изменение {rev}.", bold=True)
            task_table(k, [(key, a, v) for key, (a, v) in now.items()], changed, 10)
            if diff:
                k.h("Изменения: было — стало", 2)
                k.table(["Показатель", "Было", "Стало"], diff, [80, 50, 50])
            k.p("Поля «заполнить» программа не додумывает: данных нет в базе и во вводе.", small=True)
        render(tpl / "task.docx", f, {**fields(p), "title": f"Задание на раздел {sec}"}, build)
        p.tasks[sec] = {"rev": rev, "rows": now, "date": today()}
        missing += [f"Задание {sec}: {a}" for a, v in now.values() if v == MISSING]
        files.append(f)
    return files, missing


# ------------------------------------------------------------------------- текст ПЗ
def note(p: Project, r: Result, norms: Norms, tpl: Path, text: str, out: Path | HtmlKit) -> None:
    x, d, fl = r.x, p.data, r.flows
    m = r.positions["meter"].chosen
    assert m is not None
    pumped = [z for z in r.zones if z.pumped]
    fire = bool(d["fire"]["on"])
    cond = {"assumed": bool(x.get("assumptions")), "list": d["cons"]["mode"] == "list", "ready": d["cons"]["mode"] == "ready", "one": int(d["inlet"]["count"]) == 1, "two": int(d["inlet"]["count"]) == 2, "fire": fire, "nofire": not fire, "tap": d["bld"]["fclass"] == "Ф1.3", "pit": bool(d["room"]["pit"]),
            "bypass_plain": x["bypass"] and not x["bypass_electro"], "electro": x["bypass_electro"], "prv": x["prv_main"], "wt": x["wt"], "pumps": bool(pumped), "nopumps": not pumped, "vfd": any(z.group and z.group.vfd for z in pumped), "reservoir": x["reservoir"],
            "diaphragm": d["fire"]["cut"] == "disk" and any(a["over"] for a in x.get("pk_rows", [])), "pkprv": d["fire"]["cut"] == "prv" and any(a["over"] for a in x.get("pk_rows", [])), "fireprv": any(f.prv_set is not None for f in x["fire_zones"]),
            "floorprv": any(z.regs for z in r.zones), "zoneprv": any(z.prv for z in r.zones), "closed": d["gvs"]["scheme"] == "closed", "open": d["gvs"]["scheme"] == "open", "nogvs": d["gvs"]["scheme"] == "none", "circ": bool(x.get("circ")), "common": x["common_meter"], "heads": bool(x["fire_heads"]), "jockey": any(g.key.startswith("jockey") for g in r.groups), "lines2": x["fire_lines"] == 2 and bool(x.get("fire_group")), "test": bool(x["fire_test"]),
            "sleep": any(z.night and z.night.bad and z.night.way == "tank" for z in pumped), "small": any(z.small for z in pumped), "nettable": bool(d["net"]["on"]), "around": x["ps_bypass"], "firearound": x["fire_bypass"], "own": any(q.kind == "meter" and q.key != "meter" for q in r.positions.values()), "fzones": len(x["fire_zones"]) > 1}
    v = {**fields(p), "purpose": d["obj"]["purpose"], "floors": d["bld"]["floors"], "tu_number": d["tu"]["number"], "tu_date": d["tu"]["date"], "h_gar": fmt(d["tu"]["h_gar"], 1), "h_gar_fire": fmt(d["tu"]["h_gar_fire"], 1), "z_ref": elev(d["tu"]["z_ref"]),
         "inlet_dn": f"{x['inlet_pipe'].dn:g}", "inlet_pipe": x["inlet_pipe"].title, "meter": f"{x['meter']['maker']} {x['meter']['model']}", "meter_dn": f"{x['meter']['dn']:g}", "dh_m": fmt(x["dh_m"]), "dh_m_fire": fmt(m.metrics["dh_fire"]), "dh_m_lim": fmt(m.metrics["lim_fire"], 1),
         "wt_q": fmt((d["wt"]["q"] or 0) / M3H, 1), "jets": d["fire"]["jets"], "q_jet": fmt((d["fire"]["q_jet"] or 0) / LS, 1), "h_pk": fmt(x.get("h_pk"), 1), "h_fire": fmt(x.get("h_fire"), 1), "gvs_place": d["gvs"]["place"] or "ИТП", "q_heat": fmt(x["q_heat"] / 1000, 1) if x.get("q_heat") else "—",
         "regs": "; ".join(z.reg_text for z in r.zones if z.regs).rstrip("."), "regs_set": fmt(x.get("prv_floor_set", 0) / M_PER_MPA), "prv_set": fmt(x.get("prv_set", 0) / M_PER_MPA), "prv_dh": fmt(x["dh_prv"], 1),
         "tank": x["tank"].text if x.get("tank") else "", "tank_v": fmt(x["tank"].v, 1) if x.get("tank") else "", "disks": "; ".join(f"эт. {ranges(a.floors)} — {fmt(a.d, 1)} мм" for a in x.get("disks", [])), "n_heads": heads(r), "q_circ": fmt(x["circ"]["q"] / LS, 3) if x.get("circ") else "—"}

    v = {key: BLANK if a in (None, "") else a for key, a in v.items()}

    def build(k: Kit) -> None:
        for ln in text.splitlines():
            ln = ln.strip()
            c = re.match(r"\[(\w+)\]\s*(.*)", ln)
            if c:
                if c[1] not in cond:
                    raise IssueError(f"note.txt: неизвестное условие [{c[1]}]")
                if not cond[c[1]]:
                    continue
                ln = c[2]
            if not ln:
                continue
            if ln.startswith("# "):
                k.h(ln[2:])
            elif ln == "{table:flows}":
                k.table(["Вода", "м³/сут", "м³/ч", "л/с"], [[t, fmt(f.q_day * 86400), fmt(f.q_hr / M3H), fmt(f.q_s / LS, 3)] for t, f in (("Общий", fl["tot"]), ("В1", fl["cold"]), ("Т3", fl["hot"])) if f.q_s], [60, 40, 40, 40], size=10)
            elif ln == "{table:heads}":
                k.table(["Система", "Этажи", "Hтр, м", "Hгар, м", "Напор насосов, м"], [[z.group.sysm if z.group else f"Зона {z.n}", z.floors, fmt(z.h_req, 1), fmt(d["tu"]["h_gar"], 1), fmt(z.h_pump, 1) if z.pumped else "насосы не нужны"] for z in r.zones]
                        + [[f.code, "", fmt(f.h_req, 1), fmt(d["tu"]["h_gar_fire"], 1), fmt(f.group.h, 1) if f.group else "насосы не нужны"] for f in x["fire_zones"]], [35, 30, 35, 35, 45], size=10)
            elif ln == "{list:groups}":
                for g in r.groups:
                    q = r.positions[g.key].chosen
                    k.li(f"{g.title}: {g.n_work} раб. + {g.n_res} рез., {(q.rec['maker'] + ' ' + q.rec['model']) if q else 'марка не подобрана'}; Q = {fmt(g.q / M3H, 1)} м³/ч, H = {fmt(g.h, 1)} м, N = {fmt(g.p_motor, 2, True)} кВт.")
            elif ln == "{list:norms}":
                docs = {}
                for a in norms.used:
                    n = norms.data[a]
                    if n["doc"][:2] in ("СП", "СН", "ГО"):
                        docs[n["doc"]] = max(docs.get(n["doc"], ""), n["edition"] if n["edition"].startswith("с изм") else "", key=len)
                for doc in sorted([f"{a} {e}".strip() for a, e in docs.items()] + ["ГОСТ Р 21.101-2026", "ГОСТ 21.601-2011", "ГОСТ 21.110-2013"]):
                    k.li(doc)
            else:
                try:
                    k.p(ln.format(**v))
                except (KeyError, ValueError, IndexError) as e:
                    raise IssueError(f"note.txt: неизвестное поле {e} в строке «{ln[:60]}»") from e
    render(tpl / "note.docx", out, {**fields(p), "title": "Пояснительная записка. Расчётная часть"}, build)


# ------------------------------------------------------------------------- спецификация XLSX
def spec_xlsx(p: Project, r: Result, out: Path, links: dict[str, str] | None = None) -> None:
    """links: позиция → документ изготовителя, на него ведёт щелчок по марке."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, Side
    wb = Workbook()
    ws = wb.active
    ws.title = "Спецификация"
    ws.append([f"{p.data['obj']['code'] or '____'}.СО  Спецификация оборудования, изделий и материалов. {p.data['obj']['name'] or ''}"])
    ws["A1"].font = Font(name="Arial", bold=True, size=11)
    ws.append([c for c, _ in sheet.SPEC_COLS])
    for row in sheet.spec_rows(r.scheme.spec, sheet.extras(p, r)):
        conv: list[Any] = list(row)
        for i in (0, 6, 7):
            t = str(row[i]).replace(",", ".")
            if t.startswith("≈ "):                             # предварительное количество: число остаётся числом, знак — в формате
                conv[i] = float(t[2:])
                continue
            conv[i] = (float(t) if "." in t else int(t)) if re.fullmatch(r"\d+(\.\d+)?", t) else row[i] or None
        ws.append(conv)
    s = Side(style="thin")
    for rr in ws.iter_rows(min_row=2, max_col=9):
        sec = rr[0].value is None and rr[0].row > 2
        if isinstance(rr[6].value, float) and str(rr[8].value or "").startswith("предварительно"):
            rr[6].number_format = '"≈ "0.0' if rr[6].value % 1 else '"≈ "0'
        for c in rr:
            c.border = Border(s, s, s, s)
            c.font = Font(name="Arial", size=9, bold=rr[0].row == 2 or sec)
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="left" if c.column in (2, 3) and not sec else "center")
            if c.column == 3 and str(rr[0].value) in (links or {}):
                c.hyperlink, c.font = (links or {})[str(rr[0].value)], Font(name="Arial", size=9, color="0563C1", underline="single")
    for col, (_, w) in zip("ABCDEFGHI", sheet.SPEC_COLS, strict=True):
        ws.column_dimensions[col].width = w / 2.1
    ws.freeze_panes = "A3"
    ws.page_setup.orientation, ws.page_setup.paperSize, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 8, 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = "2:2"
    wb.save(out)


# ------------------------------------------------------------------------- выпуск
KINDS = {"report": "Расчётный отчёт", "dxf": "Принципиальная схема и спецификация, DXF", "spec": "Спецификация, XLSX", "papers": "Реестр паспортов и сертификатов, XLSX", "water": "Расчёт расходов воды и баланс, DOCX и XLSX", "protocol": "Протокол подбора оборудования", "quest": "Опросные листы", "tasks": "Задания смежникам", "card": "Карта настроек для наладки", "note": "Текст для ПЗ", "request": "Запрос технических условий, DOCX"}
ALONE = {"request"}                                         # нужны до проекта, а не вместе с ним: в выпуск — только если отметили


@dataclass
class Doc:
    """Документ комплекта для просмотра и сравнения."""
    key: str                       # report, note, quest:Счётчик…, task:ЭОМ…
    title: str
    make: Callable[[HtmlKit], None]
    blanks: int = 0

    def html(self, pictures: bool = True) -> str:
        k = HtmlKit(pictures)
        self.make(k)
        return k.html()


# ------------------------------------------------------------------------- карта настроек
def card_rows(p: Project, r: Result, norms: Norms) -> list[tuple[str, list[list[str]]]]:
    """Что выставить при наладке: [(раздел, [[параметр, по проекту, откуда]])]. Пустое значение впишет наладчик."""
    x, d = r.x, p.data

    def mpa(h: float) -> str:
        return fmt(h / M_PER_MPA) + " МПа"

    def dry() -> list[list[str]]:
        t = "допущение, сверить со шкафом управления"
        return [["Сухой ход: остановить при давлении на входе", mpa(norms.data["dry_stop"]["value"]), t], ["Сухой ход: разрешить пуск", mpa(norms.data["dry_start"]["value"]), t]] if not x["reservoir"] else [["Сухой ход: остановить по нижнему уровню в резервуаре", "", "паспорт датчика уровня"]]
    out: list[tuple[str, list[list[str]]]] = []
    for z in r.zones:
        g, n = z.group, z.night
        if not g:
            continue
        q = r.positions[g.key].chosen
        rows = [["Поддерживать давление на выходе" if g.vfd else "Включить первый насос при давлении на выходе", mpa(z.h_out), "расчёт напоров"]]
        if not g.vfd:
            rows.append(["Отключить насосы при давлении на выходе", mpa(z.h_out + (d["ps"]["p_low"] or 10)), "расчёт бака"])
        elif n and n.bad and n.way == "tank":
            rows += [["Ночью: включить насос при", mpa(n.on), "режим сна"], ["Ночью: отключить насос при", mpa(n.out), "режим сна"]]
        elif n and n.bad and n.way == "small":
            rows.append(["Ночной насос: поддерживать давление", mpa(z.h_out), "работа насосов ночью"])
        elif n and n.bad:
            rows.append(["Режим сна", "не предусмотрен", "решение инженера"])
        if g.tank_v:
            rows.append([f"Бак {fmt(g.tank_v * 1000, 0)} л: давление газа без воды", fmt(gas(z)) + " МПа", "на 0,02 МПа ниже включения" if n and n.bad and n.way == "tank" else "0,9 рабочего давления"])
        rows += dry()
        if g.n_work > 1:
            rows.append(["Следующий насос: включить при", "", "паспорт шкафа управления"])
        if z.prv:
            rows.append(["Регулятор на выходе зоны", mpa(z.prv_set), "подбор регулятора"])
        out.append((f"{g.sysm} — {g.n_work} раб. + {g.n_res} рез." + (f", {q.rec['maker']} {q.rec['model']}" if q else ""), rows))
    for f in x["fire_zones"]:
        g = f.group
        if not g:
            continue
        q = r.positions[g.key].chosen
        h_in = (d["ps"]["tank_level"] or 0) if x["reservoir"] else x["h_in_fire"]
        rows = [["Пуск", "автоматически, местно и дистанционно", "СП 10.13130.2020, п. 6.1.6"], ["Давление на входе при пожаре", "не ниже " + mpa(h_in), "расчёт напоров"], ["Давление на выходе при расчётном расходе", mpa(h_in + g.h), "расчёт напоров"],
                ["Резервный насос: включить, если рабочий не вышел на режим", "автоматически", "СП 10.13130.2020, п. 12.3"], ["Выдержка до включения резервного, с", "", "паспорт шкафа управления"]]
        if f.prv_set is not None:
            rows.append(["Регулятор после насосов", mpa(f.prv_set), "подбор регулятора"])
        if f.jockey:
            top = h_in + f.jockey.h
            rows += [["Жокей-насос: отключить при", mpa(top), "СП 10.13130.2020, п. 6.1.11"], ["Жокей-насос: включить при", "", "по перепаду реле давления"], [f"Бак {fmt((f.jockey.tank_v or 0) * 1000, 0)} л: давление газа без воды", "", "паспорт бака"]]
        out.append((f"{f.code} — {g.n_work} раб. + {g.n_res} рез." + (f", {q.rec['maker']} {q.rec['model']}" if q else ""), rows))
    regs = [["После водомерного узла", mpa(x["prv_set"]), "подбор регулятора"]] if x["prv_main"] else []
    regs += [[f"На этажах: {z.reg_text}", mpa(x["prv_floor_set"]), "давление по этажам"] for z in r.zones if z.regs]
    if regs:
        out.append(("Регуляторы давления", regs))
    if x.get("disks"):
        out.append(("Диафрагмы у пожарных кранов", [[f"{a.code}, эт. {ranges(a.floors)}", f"отверстие {fmt(a.d, 1)} мм", "расчёт диафрагм"] for a in x["disks"]]))
    if x.get("tank"):
        rt = x["tank"]
        rows = [["Верхний уровень воды", fmt(rt.level) + " м от дна", "расчёт резервуара"]]
        if rt.fire:
            rows.append(["Уровень пожарного запаса: ниже хоз.-питьевые насосы не берут", fmt(rt.level * rt.fire / rt.v) + " м от дна", "расчёт резервуара"])
        out.append((f"Резервуар {rt.text}", rows))
    if x.get("circ_group"):
        out.append(("Т4 — циркуляционный насос", [["Перепад температур в сети", fmt(d["gvs"]["dt"] or norms.data["circ_dt"]["value"], 0) + " °C", norms.ref("circ_dt")], ["Напор насоса", fmt(x["circ_group"].h, 1) + " м", "расчёт циркуляции"]]))
    return out


def card(p: Project, r: Result, norms: Norms, tpl: Path, out: Path | HtmlKit) -> None:
    """Лист наладчика: проектные значения и пустая графа для фактических."""
    def build(k: Kit) -> None:
        secs = card_rows(p, r, norms)
        if not secs:
            k.p("Насосов и регуляторов в проекте нет, настраивать нечего.")
        for t, rows in secs:
            k.h(t, 2)
            k.table(["Параметр", "По проекту", "Факт при наладке", "Откуда"], [[a, b or "______", "", c] for a, b, c in rows], [72, 40, 28, 40], size=9)
        k.p("Прочерк в графе «По проекту» — значение из паспорта оборудования, его вписывает наладчик.", small=True)
        k.p("Наладку выполнил: ____________________    Дата: ______________")
    render(tpl / "report.docx", out, {**fields(p), "title": "Карта настроек водомерного узла и насосной"}, build)


# ------------------------------------------------------------------------- запрос технических условий
ASKED = "Запрос о выдаче технических условий на подключение к централизованной системе водоснабжения"
ATTACH = ["копия документа, удостоверяющего личность, и документ о полномочиях того, кто подписал запрос", "правоудостоверяющие документы на земельный участок; выписка из ЕГРН — не старше 30 календарных дней", "правоудостоверяющие документы на подключаемый объект, если он уже построен",
          "документы о границах участка: топографическая карта М 1:500 или схема", "градостроительный план участка, если он есть", "копия договора на подготовку проектной документации, если запрос подаёт проектировщик или застройщик по договору"]


def request_rows(p: Project, r: Result) -> list[tuple[str, list[Row]]]:
    """Запрос по форме приложения № 1 к Правилам подключения (ПП РФ от 30.11.2021 № 2130). Условные числа в запрос не идут: None — заполнить."""
    raw, d, x, fl = p.data, r.data, r.x, r.flows
    assert d is not None
    lack = any(re.match(r"(cons|new)\d+\.|zone\d+\.q_", g.key) for g in r.missing)
    closed, sch, b = d["gvs"]["scheme"] == "closed", d["gvs"]["scheme"], raw["bld"]
    tall = b["floors"] and all(g.key != "bld.floors" for g in r.missing)           # этажность задана, а не принята условно
    day, hot, tot, tbl = fl["tot" if closed else "cold"].q_day, fl["hot"], fl["tot"], r.x["water"]

    def q(v: float, k: float, nd: int = 2) -> str | None:
        return None if lack or not v else fmt(v / k, nd)
    load: list[Row] = [("cold_s", "Холодная вода, л/с", q(x["q_in"], LS)), ("cold_h", "Холодная вода, м³/ч", q(x["q_in_hr"], M3H)), ("cold_d", "Холодная вода, м³/сут", q(day, 1 / 86400))]
    if sch == "open":
        load += [("hot_g", "Горячая вода, Гкал/ч", q(x.get("q_heat") or 0.0, 1.163e6, 4)), ("hot_s", "Горячая вода, л/с", q(hot.q_s, LS)), ("hot_h", "Горячая вода, м³/ч", q(hot.q_hr, M3H)), ("hot_d", "Горячая вода, м³/сут", q(hot.q_day, 1 / 86400))]
    load.append(("f_out", "На наружное пожаротушение, л/с", None))
    fr = d["fire"]
    if fr["on"]:
        load += [("f_in", "На внутреннее пожаротушение, л/с", fmt(x["q_pk"] / LS) if tall else None), ("f_pk", "Пожарных кранов, шт.", str(fr["n_pk"]) if fr["n_pk"] else None)]
    else:
        load.append(("f_in", "На внутреннее пожаротушение, л/с", "не требуется"))
    load.append(("f_au", "На автоматическое пожаротушение, л/с", fmt(d["aupt"]["q"] / LS) if d["aupt"]["on"] else "не предусмотрено"))
    load += [("k_s", "Водоотведение, л/с", None), ("k_h", "Водоотведение, м³/ч", q(tot.q_hr, M3H)), ("k_d", "Водоотведение, м³/сут", q(tbl.drain if tbl else 0.0, 1 / 86400))]
    out: list[tuple[str, list[Row]]] = [
        ("Исполнитель и заявитель", [("to", "Кому: организация водопроводно-канализационного хозяйства", None), ("who", "Заявитель: полное и сокращённое наименование или Ф. И. О.", None), ("ids", "ОГРН, ИНН; для гражданина — паспорт, ИНН, СНИЛС", None),
                                     ("mail", "Адрес, телефон, электронная почта", None), ("why", "Основание обращения: кто заявитель по п. 9 или 11 Правил", None), ("land", "Право на земельный участок, кадастровый номер", None)]),
        ("Объект", [("work", "Новое строительство, реконструкция или модернизация", None), ("name", "Наименование", raw["obj"]["name"] or None), ("use", "Назначение", raw["obj"]["purpose"] or None), ("addr", "Место расположения", raw["obj"]["address"] or None),
                    ("floors", "Этажность", str(b["floors"]) if tall else None), ("height", "Высота, м", fmt(b["height"], 1) if b["height"] else None), ("term", "Планируемый срок ввода в эксплуатацию, если известен", None)]),
        ("Подключение", [("kind", "Вид подключения", "холодное" + (" и горячее" if sch == "open" else "") + " водоснабжение; водоотведение"), ("res", "Вид ресурса", "питьевая вода" + (", горячая вода" if sch == "open" else "") + "; сброс хозяйственно-бытовых сточных вод"), ("n", "Вводов водопровода", str(d["inlet"]["count"]))]),
        ("Наибольшая необходимая мощность (нагрузка)", load), ("Ответ", [("back", "Как получить результат: электронная почта, почта, иное", None)])]
    return out


def request(p: Project, r: Result, tpl: Path, out: Path | HtmlKit) -> None:
    show = isinstance(out, HtmlKit)

    def cell(k: str, v: Any) -> Any:
        if show:
            return place(p, "request", k, v)
        return MISSING if v is None else v

    def build(k: Kit) -> None:
        k.p("По форме приложения № 1 к Правилам подключения, утверждённым постановлением Правительства РФ от 30.11.2021 № 2130.", small=True)
        for t, rows in request_rows(p, r):
            k.h(t, 2)
            k.table(["Показатель", "Значение"], [[a, cell(key, v)] for key, a, v in filled(p, "request", rows)], [95, 85], size=10)
        if r.data and r.data["gvs"]["scheme"] == "closed":
            k.p("Горячую воду готовят в здании: вода на неё входит в расходы холодной.")
        k.p("Просим указать в технических условиях гарантируемый напор в точке присоединения, отметку, к которой он относится, и наибольший напор в сети: без них нельзя подобрать насосы.")
        k.h("Приложения", 2)
        for t in ATTACH:
            k.li(t)
        k.p("Подпись: ____________________    Дата: ______________")
    render(tpl / "report.docx", out, {**fields(p), "title": ASKED}, build)


def papers_html(p: Project, r: Result, base: Path, k: HtmlKit) -> None:
    items = papers.collect(r, papers.Shelf(base))
    k.title = "Паспорта и руководства на оборудование"
    k.table(papers.HEAD, [[*a[:5], "есть" if a[5] else "—", a[6]] for a in papers.rows(items)], [8, 20, 35, 45, 25, 15, 42])
    ds = papers.diffs(items)
    if ds:
        k.h("Расхождения с документами изготовителей", 2)
        k.table(papers.HEAD2, papers.diff_rows(ds, set(p.papers.get("done", []))), [8, 40, 60, 22, 60])


def preview(src: Project, r: Result, norms: Norms, base: Path) -> list[Doc]:
    """Все текстовые документы комплекта без записи на диск. Чертёж виден в окне схемы."""
    p, tpl = src.on(r.data), base / "templates"

    def rows_doc(sec: str, title: str, rows: list[Row], raw: list[Row]) -> Callable[[HtmlKit], None]:
        def make(k: HtmlKit) -> None:
            k.title = title
            task_table(k, [(key, a, place(p, sec, key, v)) for key, a, v in rows])
            if any(v is None for _, _, v in raw):
                k.p(CLICK, small=True)
        return make

    def spec(k: HtmlKit) -> None:
        k.title = "Спецификация оборудования, изделий и материалов"
        k.table([c for c, _ in sheet.SPEC_COLS], [list(a) for a in sheet.spec_rows(r.scheme.spec, sheet.extras(p, r))], [w for _, w in sheet.SPEC_COLS])
    out = [Doc("report", KINDS["report"], lambda k: report(p, r, norms, tpl, k)), Doc("spec", "Спецификация", spec)]
    out.append(Doc("papers", "Реестр паспортов и сертификатов", lambda k: papers_html(p, r, base, k)))
    if r.x["water"]:
        out.append(Doc("water", "Расчёт расходов воды и баланс", lambda k: water_html(p, r, k)))
    out += [Doc("note", KINDS["note"], lambda k: note(p, r, norms, tpl, (base / "note.txt").read_text(encoding="utf-8"), k)), Doc("protocol", KINDS["protocol"], lambda k: protocol(p, r, tpl, k)), Doc("card", KINDS["card"], lambda k: card(p, r, norms, tpl, k))]
    for (t, rows), (_, raw) in zip(questionnaires(p, r), _questionnaires(p, r), strict=True):
        out.append(Doc("quest:" + t, "Опросный лист. " + t, rows_doc("q:" + t, "Опросный лист. " + t, rows, raw), sum(v is None for _, _, v in rows)))
    n = sum(v is None for _, rows in request_rows(p, r) for _, _, v in filled(p, "request", rows))
    out.append(Doc("request", KINDS["request"].partition(",")[0], lambda k: request(p, r, tpl, k), n))
    raw_t = _tasks(p, r)
    for s, rows in tasks(p, r).items():
        out.append(Doc("task:" + s, f"Задание {s}", rows_doc(s, f"Задание разделу {s}: {SECTIONS[s]}", rows, raw_t[s]), sum(v is None for _, _, v in rows)))
    return out


def prints(p: Project, r: Result, norms: Norms, base: Path) -> dict[str, str]:
    """Отпечаток содержания каждого документа: по нему видно, какие изменились с прошлого выпуска."""
    def sha(t: str) -> str:
        return hashlib.sha256(t.encode()).hexdigest()[:16]
    out = {d.key: sha(d.html(False)) for d in preview(p, r, norms, base)}
    s, o = r.scheme, p.data["obj"]
    out["dxf"] = sha(repr(([(e.key, e.pos, e.name, e.model, e.maker, round(e.x, 2), round(e.y, 2)) for e in s.els], [(g.pts, g.sysm, g.dn) for g in s.segs], [(t.s, t.x, t.y) for t in s.txts], sheet.spec_rows(s.spec, sheet.extras(p, r)), sorted((k, str(v)) for k, v in o.items()), p.data["pref"])))
    return out


def numbers(r: Result) -> list[list[str]]:
    """Главные числа: их сравнивают между выпусками."""
    x = r.x
    out = [["Расход на вводе, л/с", fmt(x["q_in"] / LS)], ["Счётчик", f"{x['meter']['maker']} {x['meter']['model']}"], ["Требуемый напор, м", fmt(max(z.h_req for z in r.zones), 1)]]
    for g in r.groups:
        q = r.positions[g.key].chosen
        out.append([g.title, (f"{q.rec['maker']} {q.rec['model']}" if q else "не подобран") + f", {g.n_work} + {g.n_res} шт., {fmt(g.q / M3H, 1)} м³/ч, {fmt(g.h, 1)} м, {fmt(g.p_motor, 2, True)} кВт"])
    return out


@dataclass
class Changes:
    """Чем проект отличается от последнего выпуска."""
    data: list[str]                                      # правки исходных данных словами
    nums: list[list[str]]                                # показатель, было, стало
    docs: set[str]                                       # ключи документов, которые станут другими


def since(p: Project, r: Result, norms: Norms, base: Path) -> Changes | None:
    """None — сравнивать не с чем: выпусков не было или последний сделан прежней версией программы."""
    rec = p.issues[-1] if p.issues else None
    if rec is None or "prints" not in rec or r.scheme is None:
        return None
    was, now = dict(rec["nums"]), dict(numbers(r))
    new = prints(p, r, norms, base)
    return Changes(diff.changes(rec["snap"], {k: v for k, v in p.to_dict().items() if k in rec["snap"]}) if "snap" in rec else [], [[k, was.get(k, "—"), now.get(k, "нет")] for k in dict.fromkeys([*was, *now]) if was.get(k) != now.get(k)], {k for k in new if new[k] != rec["prints"].get(k) and not (k in ALONE and k not in rec["kinds"])})


def doc_title(key: str) -> str:
    a, _, b = key.partition(":")
    return {"dxf": KINDS["dxf"], "quest": "Опросный лист. " + b, "task": "Задание " + b, "spec": KINDS["spec"], "water": KINDS["water"]}.get(a) or KINDS.get(a, key)


def changes_doc(p: Project, r: Result, c: Changes, tpl: Path, out: Path | HtmlKit) -> None:
    """Справка: что изменилось и какие документы заменить. Её отдают смежникам."""
    rec = p.issues[-1]

    def build(k: Kit) -> None:
        k.p(f"Изменения после выпуска № {rec['n']} от {rec['date']}.", bold=True)
        if c.nums:
            k.h("Показатели", 2)
            k.table(["Показатель", "Было", "Стало"], c.nums, [70, 55, 55])
        if c.data:
            k.h("Исходные данные и решения", 2)
            for t in c.data:
                k.li(t)
        k.h("Заменить документы", 2)
        for key in sorted(c.docs, key=doc_title):
            k.li(doc_title(key))
        for sec, rows in tasks(p, r).items():
            old = p.tasks.get(sec)
            if old and f"task:{sec}" in c.docs:
                was, now = {a: b[1] for a, b in old["rows"].items()}, {a: (t, MISSING if v is None else str(v)) for a, t, v in rows}
                d = [[now[a][0], was.get(a, "—"), now[a][1]] for a in now if was.get(a) != now[a][1]]
                if d:
                    k.h(f"Разделу {sec}", 2)
                    k.table(["Показатель", "Было", "Стало"], d, [80, 50, 50])
    render(tpl / "report.docx", out, {**fields(p), "title": "Справка об изменениях"}, build)


def blockers(p: Project, r: Result) -> list[str]:
    """Почему нельзя выпускать: только ошибки. Предупреждения выпуск не держат (решение ГИПа от 25.12.2026)."""
    out = [c.title if c.title.startswith("Не хватает") else f"Ошибка: {c.title}" for c in r.journal if c.level == ERROR]
    if not r.ok and not out:
        out.append("Расчёт не завершён")
    return out


def issue(p: Project, r: Result, norms: Norms, base: Path, folder: Path, kinds: set[str] | None = None, progress: Callable[[str], None] | None = None, changed: Changes | None = None) -> dict:
    """Выпускает документы в новую папку. Ранее выпущенные файлы не затираются. changed — выпустить только то, что изменилось, и справку."""
    stop = blockers(p, r)
    if stop:
        raise IssueError("Выпуск запрещён:\n" + "\n".join(stop))
    kinds = kinds or set(KINDS)
    only: dict[str, set[str] | None] = {"quest": None, "task": None}
    if changed is not None:
        only = {a: {k.partition(":")[2] for k in changed.docs if k.startswith(a + ":")} for a in only}
        kinds = {k for k in kinds if k in changed.docs or k == "quest" and only["quest"] or k == "tasks" and only["task"]}
    h, snap, sums = p.input_hash(), {k: v for k, v in p.to_dict().items() if k in ("data", "overrides", "selection", "elements", "added", "shifts", "comments", "pipes", "fills", "variants")}, prints(p, r, norms, base)
    p = p.on(r.data)                                       # дальше — данные без пустот
    n = len(p.issues) + 1
    code = safe(p.data["obj"]["code"])
    while (dst := folder / f"{code} выпуск {n:02d}{' изменённые' if changed is not None else ''}").exists():
        n += 1
    dst.mkdir(parents=True)
    tpl = base / "templates"
    was = dst / f"{code} Справка об изменениях.docx"
    if changed is not None:
        changes_doc(p, r, changed, tpl, was)               # до заданий: там прежние редакции сменятся новыми
    files: list[Path] = []
    missing: list[str] = []

    def say(s: str) -> None:
        if progress:
            progress(s)
    if "dxf" in kinds:
        say(KINDS["dxf"])
        f = dst / f"{code} Схема.dxf"
        dxf.write(sheet.compose(p, r), f, p.data["obj"]["code"], dxf.layer_names(base))
        files.append(f)
    if "spec" in kinds:
        say(KINDS["spec"])
        f = dst / f"{code} Спецификация.xlsx"
        spec_xlsx(p, r, f, papers.links(papers.collect(r, papers.Shelf(base))))
        files.append(f)
    if "papers" in kinds:
        say(KINDS["papers"])
        f = dst / f"{code} Реестр паспортов.xlsx"
        papers.xlsx(p, papers.collect(r, papers.Shelf(base)), f)
        files.append(f)
    if "water" in kinds and r.x["water"]:
        say(KINDS["water"])
        files += write_water(p, r, dst, code)
    if "note" in kinds:
        say(KINDS["note"])
        f = dst / f"{code} ПЗ.docx"
        note(p, r, norms, tpl, (base / "note.txt").read_text(encoding="utf-8"), f)
        files.append(f)
    if "protocol" in kinds:
        say(KINDS["protocol"])
        f = dst / f"{code} Протокол подбора.docx"
        protocol(p, r, tpl, f)
        files.append(f)
    if "card" in kinds:
        say(KINDS["card"])
        f = dst / f"{code} Карта настроек.docx"
        card(p, r, norms, tpl, f)
        files.append(f)
    if "request" in kinds:
        say(KINDS["request"])
        f = dst / f"{code} Запрос ТУ.docx"
        request(p, r, tpl, f)
        missing += [f"Запрос технических условий: {a}" for _, rows in request_rows(p, r) for _, a, v in filled(p, "request", rows) if v is None]
        files.append(f)
    if "quest" in kinds:
        say(KINDS["quest"])
        (dst / "Опросные листы").mkdir()
        a, b = write_questionnaires(p, r, tpl, dst / "Опросные листы", only["quest"])
        files, missing = files + a, missing + b
    if "tasks" in kinds:
        say(KINDS["tasks"])
        (dst / "Задания").mkdir()
        a, b = write_tasks(p, r, tpl, dst / "Задания", only["task"])
        files, missing = files + a, missing + b
    if "report" in kinds:
        say(KINDS["report"])
        f = dst / f"{code} Расчёт.docx"
        report(p, r, norms, tpl, f)
        files.insert(0, f)
    if changed is not None:
        files.insert(0, was)
    if missing:
        f = dst / "Не заполнено.txt"
        f.write_text("Поля, для которых нет данных:\n" + "\n".join("- " + m for m in missing), encoding="utf-8")
        files.append(f)
    rec = {"n": n, "date": today(), "hash": h, "folder": str(dst), "kinds": sorted(kinds), "files": [str(f.relative_to(dst)) for f in files], "missing": missing, "part": changed is not None, "prints": sums, "nums": numbers(r), "snap": snap}
    for a in p.issues:
        a.pop("snap", None)                                # сравнивают только с последним выпуском
    p.issues.append(rec)
    return rec


def outdated(p: Project, rec: dict) -> bool:
    return rec["hash"] != p.input_hash()
