"""Описание исходных данных (ТЗ, раздел 3). По нему строятся форма, шаблон Excel, проверки и отчёт."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

Data = dict[str, Any]


@dataclass
class F:
    key: str                          # группа.поле; для списков — только поле
    title: str
    kind: str = "num"                 # num | int | text | choice | bool | date
    unit: str = "num"                 # семейство единиц из units.UNITS
    default: Any = None
    required: bool = False            # без него подбор условный, выпуск закрыт
    doc: bool = False                 # нужно только документам: пустое — предупреждение
    options: list[tuple[str, str]] = field(default_factory=list)
    help: str = ""
    show: Callable[[Data], bool] | None = None
    lo: float | None = None
    hi: float | None = None
    nd: int = 2


@dataclass
class Group:
    key: str
    title: str
    fields: list[F]


def _has(path: str, *vals: Any) -> Callable[[Data], bool]:
    g, k = path.split(".")
    return lambda d: d.get(g, {}).get(k) in vals


CLASSES = ["Ф1.1", "Ф1.2", "Ф1.3", "Ф2.1", "Ф2.2", "Ф3.1", "Ф3.2", "Ф3.3", "Ф3.4", "Ф3.5", "Ф3.6", "Ф4.1", "Ф4.2", "Ф4.3",
           "Ф5.1", "Ф5.2", "другое"]
MATS = ["Сталь оцинкованная", "Сталь электросварная", "Сталь нержавеющая", "Полиэтилен ПЭ100 SDR17", "Полипропилен PP-R SDR6"]
_fire = _has("fire.on", True)
_ready = _has("cons.mode", "ready")
_closed = _has("gvs.scheme", "closed")
_gvs = _has("gvs.scheme", "closed", "open")
_wt = _has("wt.on", True)
_aupt = _has("aupt.on", True)
_two = _has("inlet.count", 2)
_risers, _floors = _has("net.scheme", "risers"), _has("net.scheme", "floors")
_vfd = _has("ps.control", "vfd")


def _tank(d: Data) -> bool:
    return d["ps"]["reservoir"] != "no"


def _fire_zones(d: Data) -> bool:
    return bool(d["fire"]["on"]) and len(d.get("zones", [])) > 1 and d["fire"]["system"] != "joint"


def fire_by_zones(d: Data) -> bool:
    """Своя пожарная группа на каждую зону."""
    return _fire_zones(d) and d["fire"]["zoning"] == "zones"


def _one_fire(d: Data) -> bool:
    return bool(d["fire"]["on"]) and not fire_by_zones(d)


GROUPS: list[Group] = [
    Group("obj", "Объект", [
        F("obj.code", "Шифр", "text", doc=True), F("obj.name", "Наименование", "text", doc=True),
        F("obj.address", "Адрес", "text", doc=True),
        F("obj.stage", "Стадия", "choice", default="Р", options=[("П", "П"), ("Р", "Р")]),
        F("obj.gip", "ГИП", "text", doc=True), F("obj.author", "Исполнитель", "text", doc=True),
        F("obj.checker", "Проверил", "text"), F("obj.contact", "Контакты исполнителя", "text"),
        F("obj.org", "Организация", "text", default="ООО ПМ «Тандем»"),
        F("obj.purpose", "Назначение здания", "text", default="Многоквартирный жилой дом"),
    ]),
    Group("bld", "Здание", [
        F("bld.floors", "Число этажей", "int", required=True, lo=1, hi=100), F("bld.floor_h", "Высота этажа", unit="len", default=3.0, lo=2, hi=12),
        F("bld.zero", "Абсолютная отметка 0,000", unit="len", help="Для справки в заданиях НВ; в расчёте все отметки — от 0,000."),
        F("bld.z_pump", "Пол насосной, отметка", unit="len", nd=3), F("bld.z_meter", "Пол водомерного узла, отметка", unit="len", nd=3),
        F("bld.volume", "Строительный объём", unit="volume", nd=0), F("bld.area", "Площадь (для Ф2.2, Ф3, Ф5)", unit="area", nd=0),
        F("bld.height", "Пожарно-техническая высота", unit="len", help="От проезда до низа окна верхнего этажа. По ней — число струй (табл. 7.1) и высота струи (п. 7.15 СП 10.13130.2020). Пусто — по числу этажей."),
        F("bld.flats", "Квартир в здании", "int", lo=1, hi=5000, show=lambda d: d["bld"]["fclass"] == "Ф1.3", help="Больше 400 — нужны два ввода (СП 30.13330.2020, п. 8.4)."),
        F("bld.seats", "Посадочных мест", "int", lo=1, hi=200000, show=lambda d: d["bld"]["fclass"] == "Ф2.1", help="Больше 300 — четыре струи (СП 10.13130.2020, табл. 7.1)."),
        F("bld.fclass", "Класс функциональной пожарной опасности", "choice", default="Ф1.3", options=[(c, c) for c in CLASSES]),
        F("bld.corridor", "Коридор длиннее 10 м", "bool", default=True),
        F("bld.near_living", "Насосная рядом с жилыми помещениями", "bool", default=False),
    ]),
    Group("tu", "Технические условия", [
        F("tu.number", "Номер ТУ", "text", doc=True), F("tu.date", "Дата ТУ", "date", doc=True),
        F("tu.h_gar", "Гарантированный напор, хоз.-питьевой", unit="head", required=True, lo=0, hi=160),
        F("tu.h_gar_fire", "Гарантированный напор при пожаре", unit="head", lo=0, hi=160),
        F("tu.h_ref", "Напор отнесён к", "choice", default="ground",
          options=[("ground", "поверхности земли"), ("axis", "оси трубы"), ("point", "точке подключения")]),
        F("tu.z_ref", "Отметка привязки напора", unit="len", nd=3, help="Относительно 0,000 здания."),
        F("tu.q_day", "Разрешённый расход", unit="flow_d", lo=0), F("tu.q_hr", "Разрешённый часовой расход", unit="flow_h"),
        F("tu.h_max", "Максимальный напор в сети", unit="head"),
        F("tu.direct_ban", "РСО запрещает прямой отбор насосами", "bool", default=False),
        F("tu.rso_meter", "Требования РСО к счётчику", "text"), F("tu.rso_bypass", "Требования РСО к обводной линии", "text"),
        F("tu.rso_data", "Требования РСО к передаче данных", "text"),
    ]),
    Group("inlet", "Вводы", [
        F("inlet.count", "Число вводов", "choice", default=1, options=[(1, "один"), (2, "два")]),
        F("inlet.node", "Узел учёта при двух вводах", "choice", default="common", show=_two, options=[("common", "один счётчик между вводами"), ("each", "счётчик на каждом вводе")],
          help="Один счётчик на перемычке, вводы идут мимо него через закрытые затворы. Счётчик на каждом вводе допускает п. 12.12 СП 30.13330.2020."),
        F("inlet.dn", "Диаметр ввода DN", "choice", default=0, options=[(0, "подобрать"), *((d, str(d)) for d in (50, 65, 80, 100, 125, 150, 200))]),
        F("inlet.mat", "Материал", "choice", default="Полиэтилен ПЭ100 SDR17", options=[(m, m) for m in MATS]),
        F("inlet.length", "Длина от точки подключения", unit="len", lo=0), F("inlet.z", "Отметка оси ввода", unit="len", nd=3),
        F("inlet.local", "Местные потери, доля от линейных", unit="percent", default=0.3, nd=0),
        F("inlet.h_node", "Потери в фильтре и арматуре водомерного узла", unit="head", default=1.0),
        F("inlet.prv", "Регулятор давления после водомерного узла", "choice", default="auto", options=[("auto", "по расчёту"), ("yes", "поставить"), ("no", "не ставить")], help="По расчёту — если наибольшее давление перед насосами выше 45 м. Потери в регуляторе и срезанный напор входят в напор насосов."),
        F("inlet.prv_set", "Настройка этого регулятора", unit="head", lo=5, hi=100, show=lambda d: d["inlet"]["prv"] != "no", help="Давление после регулятора, на оси насосов. Пусто — 45 м (СП 30.13330.2020, п. 8.22)."),
        F("inlet.l_before", "Прямой участок до счётчика, диаметров", default=3.0, nd=0, lo=0, hi=30, help="По паспорту счётчика (СП 30.13330.2020, п. 12.9). У ВСХНд — 3 DN до и 1 DN после."),
        F("inlet.l_after", "Прямой участок после счётчика, диаметров", default=1.0, nd=0, lo=0, hi=30),
        F("inlet.insert", "Лист «Водомерная вставка»", "bool", default=True),
    ]),
    Group("cons", "Потребители и расходы", [
        F("cons.mode", "Откуда расходы", "choice", default="list", options=[("list", "посчитать по потребителям"), ("ready", "заданы готовые")]),
        F("cons.q_day", "Сутки, общий", unit="flow_d", show=_ready, required=True), F("cons.q_day_h", "Сутки, горячая", unit="flow_d", show=_ready),
        F("cons.q_hr", "Час, общий", unit="flow_h", show=_ready, required=True), F("cons.q_hr_c", "Час, В1", unit="flow_h", show=_ready), F("cons.q_hr_h", "Час, Т3", unit="flow_h", show=_ready),
        F("cons.q_s", "Секунда, общий", unit="flow_s", show=_ready, required=True, nd=3), F("cons.q_s_c", "Секунда, В1", unit="flow_s", show=_ready, nd=3), F("cons.q_s_h", "Секунда, Т3", unit="flow_s", show=_ready, nd=3),
        F("cons.q_hr_min", "Минимальный часовой расход", unit="flow_h", help="Если пусто — по п. 5.11 СП 30.", nd=3),
    ]),
    Group("gvs", "ГВС и циркуляция", [
        F("gvs.scheme", "Схема", "choice", default="closed", options=[("closed", "закрытая"), ("open", "открытая"), ("none", "нет")]),
        F("gvs.place", "Место приготовления", "text", default="ИТП", show=_closed), F("gvs.dh_hx", "Потери в теплообменнике", unit="head", default=5.0, show=_closed),
        F("gvs.meter", "Счётчик на подпитке ГВС", "choice", default="tm", show=_closed, options=[("tm", "марку даёт раздел ТМ"), ("pick", "подобрать здесь")], help="При подборе здесь потери в счётчике входят в требуемый напор Т3."),
        F("gvs.t_hot", "Температура горячей воды", unit="temp", default=65.0, show=_gvs, nd=0), F("gvs.t_cold", "Температура холодной воды", unit="temp", default=5.0, nd=0),
        F("gvs.q_ht", "Теплопотери сети ГВС", unit="power", show=_gvs), F("gvs.dt", "Перепад температур при циркуляции", unit="temp", show=_gvs, help="Если пусто — из справочника."),
        F("gvs.h_sup", "Потери в подающих трубах при циркуляции", unit="head", show=_gvs), F("gvs.h_circ", "Потери в циркуляционных трубах", unit="head", show=_gvs),
        F("gvs.h_hx_circ", "Потери в теплообменнике при циркуляции", unit="head", default=1.0, show=_closed),
    ]),
    Group("net", "Сеть дома", [
        F("net.on", "Считать потери в сети по схеме дома", "bool", default=False, help="Участки до диктующего прибора программа соберёт сама. Число в таблице зон тогда не используется; участки, вписанные вручную, важнее."),
        F("net.scheme", "Как разведена вода", "choice", default="risers", options=[("risers", "стояки у квартир"), ("floors", "главный стояк, на этажах — коллекторы")]),
        F("net.ff", "Квартир на этаже", "int", lo=1, hi=100, help="Пусто — квартиры здания, разделённые на число этажей."),
        F("net.nr", "Стояков в доме", "int", lo=1, hi=60, show=_risers, help="Пусто — по стояку на две квартиры этажа."),
        F("net.place", "Насосная", "choice", default="end", options=[("end", "у торца дома"), ("mid", "в середине дома")], show=_risers),
        F("net.l0", "От насосной до первого стояка", unit="len", default=12.0, lo=0, hi=1000, nd=1), F("net.step", "Между стояками", unit="len", default=8.0, lo=0.5, hi=200, nd=1, show=_risers),
        F("net.lf", "Труба в квартире до дальнего прибора", unit="len", default=8.0, lo=0, hi=100, nd=1, show=_risers), F("net.lk", "От коллектора до дальнего прибора", unit="len", default=25.0, lo=0, hi=200, nd=1, show=_floors),
        F("net.h_flat", "Потери в фильтре и клапане квартиры", unit="head", default=1.0, lo=0, hi=20, nd=1),
        F("net.mat_main", "Трубы в подвале", "choice", default="Сталь оцинкованная", options=[(m, m) for m in MATS]), F("net.mat_riser", "Трубы стояков", "choice", default="Полипропилен PP-R SDR6", options=[(m, m) for m in MATS]),
        F("net.mat_flat", "Трубы в квартирах", "choice", default="Полипропилен PP-R SDR6", options=[(m, m) for m in MATS]), F("net.v", "Скорость, не больше, м/с", default=1.5, lo=0.3, hi=3, nd=1),
        F("net.fire", "Потери до диктующего ПК — тоже по схеме дома", "bool", default=False, show=_fire), F("net.mat_fire", "Трубы В2", "choice", default="Сталь оцинкованная", options=[(m, m) for m in MATS], show=lambda d: bool(d["fire"]["on"] and d["net"]["fire"])),
    ]),
    Group("fire", "Пожаротушение", [
        F("fire.on", "Есть внутренний противопожарный водопровод (В2)", "bool", default=True),
        F("fire.jets", "Число струй", "int", show=_fire, lo=1, hi=8), F("fire.q_jet", "Расход струи", unit="flow_s", show=_fire, help="Пусто — по табл. 7.3 СП 10.13130.2020 для выбранного крана."),
        F("fire.dn", "Диаметр ПК", "choice", default=50, options=[(50, "DN 50"), (65, "DN 65")], show=_fire),
        F("fire.nozzle", "Наконечник ствола", "choice", default=16, options=[(13, "13 мм"), (16, "16 мм"), (19, "19 мм")], show=_fire),
        F("fire.hose", "Длина рукава", "choice", default=20, options=[(10, "10 м"), (15, "15 м"), (20, "20 м")], show=_fire),
        F("fire.jet_h", "Высота компактной струи", unit="len", show=_fire, nd=0, help="Пусто — по п. 7.15 СП 10.13130.2020: 6 м; в зданиях выше 50 м — 8 м в жилых, 16 м в остальных."),
        F("fire.system", "Система", "choice", default="sep", options=[("sep", "раздельная"), ("joint", "объединённая с В1"), ("aupt", "совмещённая с АУПТ")], show=_fire),
        F("fire.zoning", "Пожарные насосы", "choice", default="one", options=[("one", "одна группа на здание"), ("zones", "своя группа на каждую зону")], show=_fire_zones, help="При группах по зонам отметки и потери ПК задаются на странице «Зоны»."),
        F("fire.z_pk", "Отметка диктующего ПК", unit="len", show=_one_fire, nd=3), F("fire.z_low", "Отметка нижнего ПК", unit="len", default=1.35, show=_one_fire, nd=3),
        F("fire.h_net", "Потери в сети до диктующего ПК", unit="head", show=lambda d: _one_fire(d) and not (d["net"]["on"] and d["net"]["fire"])),
        F("fire.n_pk", "Пожарных кранов в здании", "int", show=_fire, lo=1, hi=5000, help="Меньше 12 — допускается один трубопровод к насосам и один ввод (СП 10.13130.2020, п. 12.27 и 6.1.7). Пусто — как для 12 и более."),
        F("fire.lines", "Трубопроводов к насосам и от них", "choice", default="auto", options=[("auto", "по норме"), ("1", "по одному"), ("2", "по два")], show=_fire),
        F("fire.heads", "Патрубки ГМ-80 для пожарных машин", "bool", default=False, show=_fire, help="Норма требует их при расходе ВПВ больше 10 л/с: не менее двух, DN 80 (СП 10.13130.2020, п. 12.17). Если нужны, а галочки нет, программа предупредит."),
        F("fire.jockey", "Жокей-насос с мембранным баком", "bool", default=False, show=_fire, help="Держит давление в сети, не требуется нормой. Допускается п. 6.1.11 СП 10.13130.2020."),
        F("fire.bypass", "Обводная линия вокруг пожарных насосов", "bool", default=True, show=_fire, help="Затвор и обратный клапан: пока насосы стоят, сеть В2 наполнена под напором ввода. Норма её не требует. После резервуара не ставится."),
        F("fire.cut", "Избыток давления у ПК снижают", "choice", default="disk", options=[("disk", "диафрагмы"), ("prv", "регуляторы давления")], show=_fire, help="Ставят между клапаном и головкой при давлении больше 0,45 МПа (СП 10.13130.2020, п. 7.5). На этажах с избытком."),
        F("fire.disk_n", "Одно отверстие диафрагмы на этажей", "int", lo=1, hi=4, show=lambda d: bool(d["fire"]["on"]) and d["fire"]["cut"] == "disk", help="Пусто — 3. Норма допускает 3–4 этажа (СП 10.13130.2020, п. 7.5). Если нижнему этажу всё ещё много, программа поделит группу сама."),
        F("fire.n_floor", "Пожарных кранов на этаже", "int", lo=1, hi=50, show=_fire, help="Чтобы сосчитать диафрагмы. Пусто — по числу кранов в здании или по числу струй."),
        F("fire.prv", "Регулятор после пожарных насосов", "choice", default="auto", options=[("auto", "по расчёту"), ("no", "не ставить")], show=_fire, help="По расчёту — если без расхода давление у нижнего ПК выше предела (СП 10.13130.2020, п. 6.2.20, 13.12–13.14)."),
        F("fire.reserve", "Запас по напору В2", unit="head", default=2.0, show=_fire), F("fire.confirmed", "Число струй и расход подтверждены инженером", "bool", default=False, show=_fire),
        F("aupt.on", "Есть АУПТ от этого ввода", "bool", default=False), F("aupt.q", "АУПТ: расход на вводе в узел управления", unit="flow_s", show=_aupt, required=True),
        F("aupt.h", "АУПТ: напор на вводе в узел управления", unit="head", show=_aupt, required=True),
        F("aupt.uu", "Узел управления АУПТ на схеме", "bool", default=True, show=_aupt), F("aupt.time", "АУПТ: продолжительность", unit="time_h", default=3600.0, show=_aupt),
    ]),
    Group("wt", "Водоподготовка", [
        F("wt.on", "Есть водоподготовка", "bool", default=False), F("wt.q", "Производительность", unit="flow_h", show=_wt, required=True), F("wt.dh", "Потери напора", unit="head", show=_wt, required=True),
        F("wt.q_wash", "Расход промывки", unit="flow_h", show=_wt), F("wt.wash", "Частота промывки", "text", show=_wt), F("wt.power", "Мощность", unit="power", show=_wt),
        F("wt.bypass", "Обводная линия", "bool", default=True, show=_wt),
    ]),
    Group("ps", "Насосная", [
        F("ps.n_work", "Рабочих насосов в группе зоны", "int", default=2, lo=1, hi=10), F("ps.n_res", "Резервных насосов в группе зоны", "int", default=1, lo=0, hi=3),
        F("ps.n_res_fire", "Резервных насосов В2", "int", default=1, lo=0, hi=2),
        F("ps.control", "Регулирование", "choice", default="vfd", options=[("vfd", "частотное"), ("cascade", "каскадное, без частотного")]),
        F("ps.unit", "Комплектная установка (рамка на схеме)", "bool", default=True),
        F("ps.reservoir", "Резервуар с разрывом струи перед насосами", "choice", default="auto", options=[("auto", "по расчёту"), ("yes", "поставить"), ("no", "не ставить")], help="По расчёту — если РСО запрещает прямой отбор или перед насосами меньше 5 м (СП 30.13330.2020, п. 13.14). Зоны, которым хватает напора сети, питаются до резервуара."),
        F("ps.bypass", "Обводная линия вокруг хоз.-питьевых насосов", "bool", default=True, help="Затвор и обратный клапан: при отключённых насосах вода идёт в сеть под напором ввода. СП 30.13330.2020 (раздел 13) её не требует — так принято в схемах мастерской. После резервуара не ставится."),
        F("ps.prv_floor", "Регуляторы на этажах, где давление выше 45 м", "choice", default="flat", options=[("flat", "на ответвлениях в квартиры"), ("floor", "на этажных коллекторах"), ("no", "не ставить")], help="СП 30.13330.2020, п. 8.22, 10.6, 11.15. Программа сама найдёт этажи."),
        F("ps.prv_floor_set", "Настройка регуляторов на этажах", unit="head", lo=5, hi=60, help="Пусто — из справочника норм (30 м)."),
        F("ps.prv_n", "Таких ответвлений на этаже", "int", lo=1, hi=100, help="Квартир или коллекторов на одном этаже: чтобы сосчитать регуляторы. Пусто — без количества."),
        F("ps.h_int", "Потери в обвязке насосной", unit="head", help="Пусто — по плану помещения: трубы, фитинги и арматура. Пока размеры помещения не заданы — 2 м."), F("ps.axis", "Ось насоса над полом", unit="len", default=0.3),
        F("ps.p_low", "Снижение напора до включения насосов (каскад)", unit="head", default=10.0, show=_has("ps.control", "cascade")),
        F("ps.night", "Если ночной расход меньше допустимого для насоса", "choice", default="tank", options=[("tank", "режим сна с баком"), ("small", "малый ночной насос"), ("none", "оставить как есть")], show=_vfd, help="Насос с частотным приводом нельзя долго держать на малой подаче: вода в корпусе греется."),
        F("ps.q_low", "Наименьшая подача одного насоса", unit="flow_h", lo=0, show=_vfd, help="По паспорту насоса. Пусто — из базы, а если там нет — 10 % номинальной подачи (допущение)."),
        F("ps.starts", "Включений ночью в час, не больше", "int", lo=1, hi=200, show=_vfd, help="Пусто — 8: СП 30.13330.2020, п. 14.8 даёт 6–10. Чем больше, тем меньше бак. Руководство Антарус MLV допускает до 200 пусков в час у двигателей до 4 кВт."),
        F("ps.night_drop", "Падение давления ночью до включения", unit="head", lo=1, hi=40, nd=1, show=_vfd, help="Пусто — 8 м, но не больше потерь в сети, которых ночью нет."),
        F("ps.tank_v", "Объём бака по данным изготовителя", unit="volume_l", show=_vfd, help="Пусто — по расчёту ночного режима.", nd=0),
        F("ps.tank_level", "Уровень воды над осью насоса при разрыве струи", unit="len", default=0.5),
        F("ps.res_fill", "Резервуар: сколько даёт сеть", unit="flow_h", lo=0, show=_tank, help="Пусто — разрешённый часовой расход из ТУ, а если его нет — суточный, поделённый на 24."),
        F("ps.res_hours", "Резервуар: время тушения", unit="time_h", lo=0, hi=36000, nd=1, show=_tank, help="Пусто — 1 час (СП 10.13130.2020, п. 6.1.23)."),
        F("ps.res_top", "Резервуар пополняется во время пожара", "bool", default=False, show=_tank, help="Только если это подтвердила ресурсоснабжающая организация."),
        F("ps.res_n", "Резервуаров", "int", lo=1, hi=10, show=_tank, help="Пусто — 2: один можно мыть, пока работает другой."),
        F("ps.res_level", "Резервуар: глубина воды", unit="len", lo=0.3, hi=10, show=_tank, help="Пусто — 1,6 м."), F("ps.res_w", "Резервуар: ширина одного", unit="len", lo=0.3, hi=30, show=_tank, help="Пусто — 2,0 м. Длину программа посчитает."),
        F("ps.noise", "Ограничения по шуму", "text"), F("ps.eta", "КПД насоса для оценки мощности", unit="percent", help="Если пусто — из справочника."),
    ]),
    Group("room", "Помещение", [
        F("room.l", "Длина", unit="len"), F("room.w", "Ширина", unit="len"), F("room.h", "Высота", unit="len"), F("room.door_w", "Проём, ширина", unit="len", help="Пусто — на плане 0,9 м."), F("room.door_h", "Проём, высота", unit="len", help="Пусто — на плане 2,1 м."),
        F("room.pit", "Есть приямок", "bool", default=True), F("room.pit_size", "Размеры приямка", "text", show=_has("room.pit", True)),
        F("room.drain_q", "Подача дренажного насоса", unit="flow_h", show=_has("room.pit", True), lo=0, nd=1, help="Приток в приямок задаёт проектировщик. С подачей и напором программа подберёт насос по кривой."),
        F("room.drain_h", "Напор дренажного насоса", unit="head", show=_has("room.pit", True), lo=0, nd=1, help="От воды в приямке до выпуска в канализацию плюс потери."),
        F("room.bom", "Трубы, фитинги и крепления по плану — в спецификацию", "bool", default=True, help="Работает, когда заданы длина и ширина помещения. Количество меняется вместе с местом агрегатов."),
        F("room.insul", "Трубы в изоляции", "bool", default=True, help="Опоры труб в изоляции стоят чаще (СП 73.13330.2016, табл. 2). Изоляция попадает в спецификацию."),
        F("room.sheet", "Лист «План размещения оборудования»", "bool", default=False, help="Добавить план с экспликацией и привязками в комплект чертежей."),
    ]),
    Group("pref", "Предпочтения", [
        F("pref.pump", "Изготовитель насосов", "choice", default="", options=[("", "любой")]), F("pref.meter", "Изготовитель счётчиков", "choice", default="", options=[("", "любой")]),
        F("pref.mat", "Материал труб насосной", "choice", default="Сталь оцинкованная", options=[(m, m) for m in MATS]),
        F("pref.aged", "Учесть зарастание стальных труб", "bool", default=False, help="Потери во всех стальных трубах — вводе, насосной, сети дома — как в послуживших: формула Шевелёва для неновых труб (СНиП 2.04.02-84*, прил. 10). Нержавеющих и полимерных труб не касается. Потери, введённые вручную, не меняются. В действующем СП 31.13330.2021 этой формулы нет — решение за проектировщиком."),
        F("pref.pn", "Класс давления арматуры, PN", "choice", default=16, options=[(10, "10"), (16, "16"), (25, "25")]),
        F("pref.joint", "Вид соединений", "text"),
        F("pref.legend", "Таблица условных обозначений", "bool", default=True),
        F("pref.format", "Формат листа схемы", "choice", default="auto", options=[("auto", "наименьший подходящий"), *((t, "не меньше " + t) for t in ("А3", "А2", "А1", "А2×3", "А0"))]),
    ]),
]
ZONE = [
    F("n", "№", "int"), F("use", "Назначение", "choice", default="res", options=[("res", "жильё"), ("com", "нежилые")]), F("floors", "Этажи", "text"), F("z", "Отметка диктующего прибора", unit="len", nd=3),
    F("h_free", "Свободный напор", unit="head"), F("z_low", "Отметка нижнего прибора", unit="len", nd=3),
    F("h_c", "Потери в сети В1", unit="head", required=True), F("h_h", "Потери в сети Т3", unit="head"),
    F("reserve", "Запас по напору", unit="head"), F("supply", "Питание", "choice", default="auto", options=[("auto", "по расчёту"), ("net", "от сети"), ("pumps", "насосы")]),
    F("meter", "Свой узел учёта", "bool", default=False, help="Счётчики на ответвлениях к отдельным помещениям назначает задание на проектирование (СП 30.13330.2020, п. 12.3)."),
    F("z_pk", "Отметка диктующего ПК", unit="len", nd=3), F("z_pk_low", "Отметка нижнего ПК", unit="len", nd=3), F("h_pk_net", "Потери в сети В2 до ПК", unit="head"),
    F("q_s", "Секунда, общий", unit="flow_s", nd=3), F("q_s_c", "Секунда, В1", unit="flow_s", nd=3), F("q_s_h", "Секунда, Т3", unit="flow_s", nd=3), F("q_hr", "Час, общий", unit="flow_h"),
]
# поля, от которых зависят схема и подбор: остальные на странице свёрнуты
MAIN = {"bld": {"floors", "floor_h", "z_pump", "z_meter", "fclass", "flats"}, "tu": {"number", "date", "h_gar", "h_gar_fire", "h_max", "z_ref", "q_day", "direct_ban"}, "inlet": {"count", "node", "dn", "length", "z", "prv"},
        "gvs": {"scheme", "q_ht", "h_sup", "h_circ"}, "fire": {"on", "jets", "dn", "system", "zoning", "z_pk", "h_net", "n_pk", "disk_n", "n_floor", "confirmed"}, "aupt": {"on", "q", "h"}, "ps": {"n_work", "n_res", "n_res_fire", "control", "q_low", "starts", "night_drop", "tank_v", "reservoir", "res_fill", "res_hours", "res_top", "res_n", "res_level", "res_w", "prv_floor"}, "net": {"on", "scheme", "ff", "nr", "place", "l0", "step", "lf", "lk", "fire"}}
FLOOR_PRV = {"flat": "на ответвлениях в квартиры", "floor": "на этажных коллекторах"}
READY_ZONE = {"q_s", "q_s_c", "q_s_h", "q_hr"}
FIRE_ZONE = {"z_pk", "z_pk_low", "h_pk_net"}
CONS = [F("type", "Потребитель", "choice"), F("zone", "Зона", "int", default=1), F("u", "Количество U", required=True, nd=0), F("n", "Приборов N", "int", help="Пусто — по числу потребителей (СП 30.13330.2020, п. 5.4)."),
        F("u_hr", "В час максимума", nd=0, help="Если в час наибольшего потребления людей меньше, чем за сутки: смены, посетители, блюда. Пусто — все."), F("name", "Своё название", "text")]
CONS_NORM = [("qu", "л/сут общая"), ("qu_h", "л/сут горячая"), ("qhr", "л/ч общая"), ("qhr_h", "л/ч горячая"), ("q0", "прибор, л/с"), ("q0hr", "прибор, л/ч"), ("q0p", "прибор х/г, л/с"), ("q0hrp", "прибор х/г, л/ч"), ("T", "часов")]
SEG = [F("l", "Длина", unit="len", required=True), F("dn", "DN", "int", required=True), F("mat", "Материал", "choice", default=MATS[0], options=[(m, m) for m in MATS]), F("zeta", "Σζ", default=0.0), F("q", "Расход", unit="flow_s", required=True, nd=3), F("sys", "Сеть", "choice", default="c", options=[("c", "В1"), ("h", "Т3")])]
FIELDS: dict[str, F] = {f.key: f for g in GROUPS for f in g.fields}


def new_zone(n: int = 1) -> dict:
    return {"n": n, "use": "res", "meter": False, "z_pk": None, "z_pk_low": None, "h_pk_net": None, "floors": "", "z": None, "h_free": 20.0, "z_low": None, "h_c": None, "h_h": None, "reserve": 2.0,
            "supply": "auto", "q_s": None, "q_s_c": None, "q_s_h": None, "q_hr": None, "segments": [], "net_dn": {}}


def new_data() -> Data:
    d: Data = {}
    for f in FIELDS.values():
        g, k = f.key.split(".")
        d.setdefault(g, {})[k] = f.default
    d["zones"] = [new_zone()]
    d["consumers"] = []
    return d


def visible(f: F, d: Data) -> bool:
    return f.show is None or f.show(d)


def active(f: F, d: Data) -> bool:
    """Поле участвует в расчёте: сеть дома, пока её расчёт не включён, — нет."""
    return visible(f, d) and (d["net"]["on"] or f.key == "net.on" or not f.key.startswith("net."))


def main(key: str) -> bool:
    """Поле показано сразу, а не под строкой «Ещё полей»."""
    g, k = key.split(".")
    return g not in MAIN or k in MAIN[g]


def get(d: Data, key: str) -> Any:
    g, k = key.split(".")
    return d[g][k]
