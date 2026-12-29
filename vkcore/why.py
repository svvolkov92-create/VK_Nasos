"""Откуда взялось число: из чего сложилось, по какой формуле, где это исправить."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .house import Net
from .result import Result, Step, Val, ZoneRes
from .units import UNITS, elev, fmt

Part = tuple[str, float, str]              # что, сколько метров, «страница#поле»


@dataclass
class Why:
    key: str
    title: str
    value: str
    parts: list[Part] = field(default_factory=list)      # слагаемые, м
    note: str = ""
    step: Step | None = None                             # шаг протокола с формулой
    go: str = ""                                         # где исправить, если слагаемых нет
    manual: str = ""                                     # ручная замена: что было по расчёту


def lost(r: Result, fire: bool, key: str) -> list[Part]:
    """Потери от сети до насосов."""
    x, f = r.x, "_f" if fire else ""
    rd = x["dh_prv" + f] + x["cut" + f]
    out = [("Ввод", x["dh_in" + f], "inlet#inlet.length"), ("Счётчик", x["dh_m" + f], "select"), ("Фильтр и арматура узла учёта", x["dh_node"], "inlet#inlet.h_node"),
           ("Водоподготовка", 0.0 if fire else x["dh_wt"], "wt#wt.dh"), ("Регулятор после узла учёта", rd, "inlet#inlet.prv"), ("Обвязка насосной", x["hint"].get(key, 0.0), "ps#ps.h_int" if r.data["ps"]["h_int"] is not None or not x.get("room") else "room")]
    return [p for p in out if p[1]]


def segments(net: Net) -> list[Part]:
    return [(s.name + (f", DN {s.pipe.dn:g}" if s.pipe else ""), s.h, "zones#net.on") for s in net.segs if s.h > 1e-9]


def zone(r: Result, z: ZoneRes, hot: bool) -> list[Part]:
    i, d = z.idx, r.data
    src = d["zones"][i]
    out = [(f"Подъём до верхнего прибора, {elev(src['z'])}", src["z"] - d["tu"]["z_ref"], f"zones#zone{i}.z"), ("Свободный напор у прибора", src["h_free"], f"zones#zone{i}.h_free")]
    if hot:
        total = z.h_t if z.h_t is not None else 0.0
        out += [("Теплообменник ГВС", d["gvs"]["dh_hx"], "gvs#gvs.dh_hx"), ("Счётчик на подпитке ГВС", z.dh_gvs, "select")]
    else:
        total = z.h_c
    rest = [*lost(r, False, f"zone{z.idx}"), ("Счётчик зоны", z.dh_own, "select")]
    net = total - sum(p[1] for p in out + rest)
    out.append(("Сеть горячей воды до прибора" if hot else "Сеть до прибора", net, "zones#net.on" if d["net"]["on"] else f"zones#zone{i}.{'h_h' if hot else 'h_c'}"))
    return [p for p in [*out, *rest] if abs(p[1]) > 1e-9]


STEPS = {"q_s_tot": "Здание: секундный расход, общий", "q_s_c": "Здание: секундный расход, В1", "q_s_h": "Здание: секундный расход, Т3", "q_hr_tot": "Здание: часовой расход, общий", "q_hr_c": "Здание: часовой расход, В1", "q_hr_h": "Здание: часовой расход, Т3",
         "q_min": "Минимальный часовой расход", "h_pk": "Напор у пожарного крана", "dh_in": "Потери во вводе", "dh_in_f": "Потери во вводе при пожаре", "dh_m": "Потери в счётчике ", "dh_m_f": "Потери в счётчике при пожаре", "q_heat": "Теплота на ГВС в наибольший час",
         "q_circ": "Циркуляционный расход", "h_circ": "Напор циркуляционного насоса", "q_fire_pump": "Расход на ВПВ"}
GO = {"q_day": "cons", "q_hr": "cons", "q_s": "cons", "q_min": "cons#cons.q_hr_min", "h_pk": "fire#fire.dn", "dh_in": "inlet#inlet.dn", "dh_in_f": "inlet#inlet.dn", "dh_m": "select", "dh_m_f": "select", "q_heat": "gvs#gvs.t_hot", "q_circ": "gvs#gvs.q_ht", "h_circ": "gvs#gvs.h_sup", "q_fire_pump": "fire#fire.jets"}


def step_of(r: Result, key: str) -> Step | None:
    """Шаг протокола, в котором посчитано это число."""
    m = re.match(r"zone(\d+)(?:\.(wm|gm))?:(\w+)$", key)
    if m:
        z = r.zones[int(m[1])]
        nm = f"Зона {z.n}: "
        if m[2]:
            q = r.positions.get(f"zone{m[1]}.{m[2]}")
            t = f"{q.title}: потери" if q else ""
        else:
            t = {"q": nm + "секундный расход, " + ("общий" if r.data["gvs"]["scheme"] != "open" else "В1"), "h_c": nm + "требуемый напор, В1", "h_t": nm + "требуемый напор, Т3", "h_pump": nm + "напор насосов", "tank": f"{z.group.title}: бак для режима сна" if z.night and z.group else nm + "объём бака", "net_c": nm[:-2] + ", В1: потери до диктующего прибора", "net_h": nm[:-2] + ", Т3: потери до диктующего прибора"}.get(m[3], "")
            if m[3] == "q" and len(r.zones) == 1:
                t = STEPS["q_s_tot" if r.data["gvs"]["scheme"] != "open" else "q_s_c"]
    else:
        head, _, z_ = key.partition(":")
        code = next((f.code for f in r.x.get("fire_zones", []) if f.key == (z_ or "fire")), "В2")
        t = {"h_fire": f"{code}: требуемый напор при пожаре", "h_fire_pump": f"{code}: напор насосов"}.get(head) or STEPS.get(head, "")
    if not t:
        return None
    # короткое название — начало другого («Потери во вводе» и «…при пожаре»): сначала точное совпадение
    return next((s for s in r.steps if s.title == t), None) or next((s for s in r.steps if s.title.startswith(t) and (key == "dh_m_f" or "при пожаре" not in s.title)), None)


def show(v: Val, x: float | None) -> str:
    u, k = next(iter(UNITS[v.fam].items()))
    return "—" if x is None else f"{fmt(x / k, v.nd)} {u}".strip()


def why(r: Result, key: str) -> Why | None:
    v = next((a for a in r.vals if a.key == key), None)
    if v is None:
        return None
    w = Why(key, f"{v.section}: {v.title[0].lower() + v.title[1:]}" if v.section.startswith("Зона") else v.title, show(v, v.value), step=step_of(r, key), manual=show(v, v.computed) if v.manual else "")
    d, x = r.data, r.x
    m = re.match(r"zone(\d+):(h_c|h_t|h_pump|q|tank|q_night|net_c|net_h)$", key)
    head, _, fz = key.partition(":")
    if m:
        z = r.zones[int(m[1])]
        if m[2] in ("h_c", "h_t"):
            w.parts = zone(r, z, m[2] == "h_t")
            w.note = f"Сеть даёт {fmt(d['tu']['h_gar'], 1)} м. " + (f"Остальное добавляют насосы {z.group.sysm}." if z.group else "Насосы не нужны.")
        elif m[2] == "h_pump":
            gar = -(v.computed or 0) + z.h_req + z.reserve
            w.parts = [(f"Требуемый напор, {z.lead}", z.h_req, f"zones#zone{z.idx}.z"), ("Запас", z.reserve, f"zones#zone{z.idx}.reserve"), ("Уже есть перед насосами" if x["reservoir"] else "Гарантированный напор сети", -gar, "ps#ps.reservoir" if x["reservoir"] else "tu#tu.h_gar")]
        elif m[2] in ("net_c", "net_h"):
            w.parts = segments(x["house"][z.idx, "В1" if m[2] == "net_c" else "Т3"])
            w.note = "Участки до самого дальнего прибора — на странице «Зоны», диаметры там же."
        elif m[2] == "q_night":
            w.go, w.note = "cons#cons.q_hr_min", "Доля зоны в наименьшем часовом расходе здания: по среднему часовому расходу зон."
        else:
            w.go = "cons" if m[2] == "q" else "ps#ps.tank_v" if z.night else "ps#ps.p_low"
    elif head == "h_fire_net":
        f = next(a for a in x["fire_zones"] if a.key == (fz or "fire"))
        w.parts = segments(x["house"][int(f.key[4:] or 0), f.code])
        w.note = "Весь расход струй идёт до верхнего крана одним путём: это запас."
    elif head in ("h_fire", "h_fire_pump"):
        f = next(a for a in x["fire_zones"] if a.key == (fz or "fire"))
        i = f.key[4:]
        page = f"zones#zone{i}." if i else "fire#fire."
        if head == "h_fire":
            w.parts = [p for p in [(f"Подъём до верхнего ПК, {elev(f.z_pk)}", f.z_pk - d["tu"]["z_ref"], page + "z_pk"), ("Напор у пожарного крана", x["h_pk"], "fire#fire.dn"), ("Сеть до крана", f.h_net, "zones#net.on" if d["net"]["on"] and d["net"]["fire"] else page + ("h_pk_net" if i else "h_net")), *lost(r, True, f.key)] if p[1]]
            w.note = f"Сеть при пожаре даёт {fmt(d['tu']['h_gar_fire'], 1)} м."
        else:
            res = d["fire"]["reserve"] or 0.0
            w.parts = [p for p in [("Требуемый напор", f.h_req, page + "z_pk"), ("Регулятор после насосов", f.prv_dh or 0.0, "fire#fire.prv"), ("Запас", res, "fire#fire.reserve"), ("Уже есть перед насосами" if x["reservoir"] else "Напор сети при пожаре", (v.computed or 0) - f.h_req - (f.prv_dh or 0.0) - res, "tu#tu.h_gar_fire")] if p[1]]
    else:
        w.go = next((GO[k] for k in (head, head.rsplit("_", 1)[0]) if k in GO), "select" if ".wm" in key or ".gm" in key else "")
        if head.startswith("q_day"):
            w.note = "Сумма по потребителям: норма в сутки × количество. Строки — на странице «Потребители»."
    w.parts.sort(key=lambda p: -p[1])
    return w


def lead(r: Result) -> str:
    """Главное число объекта: требуемый напор самой высокой зоны."""
    if not r.ok or not r.zones:
        return ""
    z = max(r.zones, key=lambda a: a.h_req)
    return f"zone{z.idx}:{'h_t' if z.lead == 'Т3' else 'h_c'}"


def of_element(e: object, label: str) -> str:
    """Какое число расчёта стоит в строке карточки элемента."""
    pos = str(getattr(e, "params", {}).get("position", ""))
    if label == "Нужно на насос":
        return f"{pos}:h_pump" if pos.startswith("zone") else "h_circ" if pos == "circ" else ("h_fire_pump" + ("" if pos == "fire" else ":" + pos)) if pos.startswith("fire") else ""
    if label == "Потери" and pos:
        return "dh_m" if pos == "meter" else f"{pos}:dh"
    return ""
