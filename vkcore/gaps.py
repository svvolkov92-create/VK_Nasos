"""Чего не хватает в исходных данных и что взято вместо пустого.

Расчёт идёт всегда: complete() возвращает копию данных без пустот. Пустое поле бывает двух видов:
нужное (hard) — от него зависит подбор, подставлено условное число, выпуск закрыт; и остальное — программа берёт
значение из соседних полей или обходится без него, это только предупреждение.
"""
from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from typing import Any

from .norms import Norms, fire_height, jet_height, jets_by_norm
from .schema import CONS, FIELDS, SEG, ZONE, Data, F, active, fire_by_zones, new_zone
from .units import LS, M3H, elev, fmt

BLANK = "____"
FLOORS, H_GAR, H_NET, PEOPLE = 9, 20.0, 5.0, 100
ZF, CF = {f.key: f for f in ZONE}, {f.key: f for f in CONS}


@dataclass
class Gap:
    key: str                       # поле: tu.h_gar, zone0.h_c, cons1.u, new0.u (новая строка потребителей зоны)
    title: str
    used: str                      # что принято вместо пустого
    hard: bool = False
    hint: str = ""


# что править, если проверка не прошла: код проверки (или его начало) → поле
FIX = {"fire:qjet": "fire.q_jet", "fire:qmin": "fire.q_jet", "fire:jets": "fire.jets", "fire:table": "fire.nozzle", "fire:confirm": "fire.confirmed", "fire:jeth": "fire.jet_h", "fire:rest": "ps.reservoir", "ps:reservoir": "ps.reservoir", "inlet:flats": "inlet.count", "fire:absent": "fire.on", "fire:lines": "fire.lines", "fire:npk": "fire.n_pk",
       "fire:inlets": "inlet.count", "fire:heads": "fire.heads", "fire:wt": "wt.bypass", "fire:res": "ps.n_res_fire", "fire:jockey": "fire.jockey", "fire:reserve": "fire.reserve", "tu:day": "tu.q_day", "tu:hr": "tu.q_hr", "tu:hmax": "tu.h_max",
       "tu:hfire": "tu.h_gar_fire", "inlet:dn": "inlet.dn", "v:Ввод": "inlet.dn", "pn:inlet": "inlet.mat", "ps:living": "bld.near_living", "ps:vfd": "ps.control", "ps:bypass": "ps.bypass", "wt:wash": "wt.q_wash", "wt:q": "wt.q",
       "circ:none": "gvs.q_ht", "circ:h": "gvs.h_circ", "aupt:h": "aupt.h", "prv:loss": "ps.h_int", "ps:prv_set": "ps.prv_floor_set", "fire:static": "fire.prv", "fire:diaphragm": "fire.cut", "fire:prv": "fire.prv", "res:fill": "ps.res_fill", "res:age": "ps.res_n", "net:rest": "ps.reservoir", "pipe:none": "pref.mat"}
FIX_PS = {"low": "prv_floor", "res": "n_res", "tank": "tank_v", "night": "night", "stop": "p_low"}
FIX_ZONE = {"hfree": "h_free", "reserve": "reserve", "zlow": "z_low", "zero": "supply"}


def fix_for(code: str) -> str:
    """Поле, которое снимает замечание; пусто — одного поля нет."""
    if code.startswith(("in:", "as:")):
        return code[3:]
    code = re.sub(r"^fire\d+:", "fire:", code)              # свои пожарные группы зон: поля у них общие
    m = re.fullmatch(r"zone(\d+):(\w+)", code)
    if m:
        return f"zone{m[1]}.{FIX_ZONE[m[2]]}" if m[2] in FIX_ZONE else f"ps.{FIX_PS[m[2]]}" if m[2] in FIX_PS else ""
    return next((v for k, v in FIX.items() if code == k or code.startswith(k + ":")), "")


def resolve(d: Data, key: str) -> tuple[F, dict[str, Any], str] | None:
    """Описание поля и место, где лежит его значение."""
    if key in FIELDS:
        g, k = key.split(".")
        return FIELDS[key], d[g], k
    m = re.fullmatch(r"(zone|cons|new)(\d+)\.(\w+)", key)
    if not m:
        return None
    i, k = int(m[2]), m[3]
    if m[1] == "new":
        return CF["u"], {"u": None}, "u"
    rows, fs = (d["zones"], ZF) if m[1] == "zone" else (d["consumers"], CF)
    return (fs[k], rows[i], k) if i < len(rows) and k in fs else None


def put(p: Any, key: str, value: Any) -> None:
    """Записать значение поля в проект."""
    if key in FIELDS:
        p.set(key, value)
        return
    m = re.fullmatch(r"new(\d+)\.u", key)
    if m:
        z = p.data["zones"][int(m[1])]
        p.data["consumers"].append({"type": p.data["consumers"][-1]["type"] if p.data["consumers"] else "", "zone": z["n"], "u": value, "n": None})
        return
    at = resolve(p.data, key)
    if at:
        at[1][at[2]] = value


def page_of(key: str) -> str:
    g = key.split(".")[0].rstrip("0123456789")
    return {"aupt": "fire", "zone": "zones", "net": "zones", "new": "cons"}.get(g, g)


def top_floor(text: Any, i: int, n: int, floors: int) -> int:
    """Верхний этаж зоны: из надписи «10–18» или делением здания на равные части."""
    nums = re.findall(r"\d+", str(text or ""))
    return int(nums[-1]) if nums else max(round(floors * (i + 1) / n), 1)


def complete(src: Data, norms: Norms) -> tuple[Data, list[Gap]]:
    d = copy.deepcopy(src)
    out: list[Gap] = []

    def need(key: str, value: Any, used: str, hard: bool = False, hint: str = "", title: str = "") -> None:
        at = resolve(d, key)
        assert at is not None
        f, box, k = at
        box[k] = value
        out.append(Gap(key, title or f.title, used, hard, hint))

    def empty(key: str) -> bool:
        g, k = key.split(".")
        return d[g][k] in (None, "") and active(FIELDS[key], d)

    if not d["zones"]:
        d["zones"] = [new_zone()]
    zs = d["zones"] = d["zones"][:4]
    # поля, у которых есть значение по умолчанию, и надписи штампа
    for key, f in FIELDS.items():
        if empty(key) and f.default not in (None, ""):
            need(key, f.default, "принято по умолчанию: " + shown(f, f.default))
        elif empty(key) and f.doc:
            need(key, BLANK if key.startswith("tu.") else "", "пусто", hint="На расчёт и схему не влияет, попадёт в штамп и документы.")
    tu, bld, inl, fire = d["tu"], d["bld"], d["inlet"], d["fire"]
    # здание и отметки
    fh = bld["floor_h"]
    known = [z["z"] for z in zs if z.get("z") is not None]
    if empty("bld.floors"):
        if known:
            n = max(round((max(known) - 1.1) / fh) + 1, 1)
            need("bld.floors", n, f"{n} — по отметке верхнего прибора")
        else:
            need("bld.floors", FLOORS, f"условно {FLOORS}", True, "По этажности программа поставит отметки приборов и пожарных кранов.")
    floors = int(min(max(bld["floors"], 1), 100))
    if empty("bld.z_meter"):
        v = bld["z_pump"] if bld["z_pump"] is not None else inl["z"] - 0.3 if inl["z"] is not None else -3.0
        need("bld.z_meter", v, elev(v))
    if empty("bld.z_pump"):
        need("bld.z_pump", bld["z_meter"], elev(bld["z_meter"]) + " — как водомерный узел")
    if empty("inlet.z"):
        need("inlet.z", bld["z_meter"] + 0.3, elev(bld["z_meter"] + 0.3) + " — на 0,3 м выше пола")
    if empty("inlet.length"):
        need("inlet.length", 20.0, "20 м")
    # технические условия
    if empty("tu.h_gar"):
        need("tu.h_gar", H_GAR, f"условно {fmt(H_GAR, 0)} м", True, "От гарантированного напора зависит, нужны ли насосы и какие.")
    if empty("tu.h_gar_fire"):
        need("tu.h_gar_fire", tu["h_gar"], fmt(tu["h_gar"], 1) + " м — как хозяйственно-питьевой")
    if empty("tu.z_ref"):
        need("tu.z_ref", 0.0, "0,000")
    if empty("tu.q_day"):
        need("tu.q_day", None, "расход не с чем сравнить", hint="На схему не влияет. Без него программа не проверит разрешённый расход.")
    # зоны
    closed, by_zones = d["gvs"]["scheme"] == "closed", fire_by_zones(d)
    for i, z in enumerate(zs):
        key, nm = f"zone{i}.", f"Зона {z.get('n') or i + 1}: "
        if z.get("n") is None:
            z["n"] = i + 1
        for j, s in reversed(list(enumerate(z["segments"]))):
            if any(s.get(f.key) in (None, "") for f in SEG if f.required):
                del z["segments"][j]
                out.append(Gap(f"zone{i}.segments", f"{nm}участок сети {j + 1} заполнен не полностью", "участок не учтён", True, "Откройте «Участки» в таблице зон."))
        seg = {s["sys"] for s in z["segments"]}
        if z["z"] is None:
            v = (top_floor(z["floors"], i, len(zs), floors) - 1) * fh + 1.1
            need(key + "z", v, elev(v) + " — по этажности", title=nm + ZF["z"].title.lower())
        if z["z_low"] is None:
            nums = re.findall(r"\d+", str(z["floors"] or ""))
            v = (int(nums[0]) - 1) * fh + 1.1 if nums else 1.1 if i == 0 else zs[i - 1]["z"] + fh
            v = min(v, z["z"])
            need(key + "z_low", v, elev(v) + " — нижний этаж зоны", title=nm + ZF["z_low"].title.lower())
        for k in ("h_free", "reserve"):
            if z[k] is None:
                v = new_zone()[k]
                need(key + k, v, f"{fmt(v, 0)} м", title=nm + ZF[k].title.lower())
        if d["net"]["on"]:                                  # потери посчитает схема дома (house.py), число не нужно
            z["h_c"], z["h_h"] = z["h_c"] or 0.0, z["h_h"] or 0.0
            seg = {"c", "h"}
        if z["h_c"] is None and "c" not in seg:
            need(key + "h_c", H_NET, f"условно {fmt(H_NET, 0)} м", True, "Потери от насосной до диктующего прибора входят в напор насосов.", nm + "потери в сети В1")
        if z["h_h"] is None and closed and "h" not in seg:
            v = z["h_c"] if z["h_c"] is not None else H_NET
            need(key + "h_h", v, fmt(v, 1) + " м — как в В1", title=nm + "потери в сети Т3")
        if by_zones and z["z_pk"] is None:
            need(key + "z_pk", z["z"] + 0.25, elev(z["z"] + 0.25) + " — на этаже диктующего прибора", title=nm + "отметка диктующего ПК")
        if by_zones and z["z_pk_low"] is None:
            need(key + "z_pk_low", z["z_low"] + 0.25, elev(z["z_low"] + 0.25) + " — нижний этаж зоны", title=nm + "отметка нижнего ПК")
        if by_zones and z["h_pk_net"] is None:
            v = z["h_c"] or H_NET
            need(key + "h_pk_net", v, fmt(v, 1) + " м — как в В1", title=nm + "потери в сети В2 до ПК")
    house(d, floors, need, empty)
    consumers(d, norms, zs, need, out)
    # пожаротушение и водоподготовка
    if fire["on"]:
        if fire["jets"] is None:
            n = jets_by_norm(norms.v("jets"), bld["fclass"], floors, bld["area"], bool(bld["corridor"]), bld["height"], bld["seats"]) or 1
            need("fire.jets", n, f"{n} — по табл. 7.1 СП 10.13130.2020")
        if empty("fire.jet_h"):
            h = fire_height(bld)
            v = jet_height(norms.v("jet_h_min"), bld["fclass"], h)
            need("fire.jet_h", v, f"{fmt(v, 0)} м — по п. 7.15 СП 10.13130.2020, высота здания {fmt(h, 1)} м")
        if empty("fire.q_jet"):
            row = next((a for a in norms.v("pk_table").get(f"{fire['dn']}/{fire['nozzle']}", []) if a[0] >= fire["jet_h"] - 1e-9), None)
            v = row[1] if row else norms.v("jet_flow")
            need("fire.q_jet", v * LS, f"{fmt(v, 1)} л/с — по табл. 7.3 СП 10.13130.2020")
        if empty("fire.z_pk"):
            v = (floors - 1) * fh + 1.35
            need("fire.z_pk", v, elev(v) + " — на верхнем этаже")
        if empty("fire.h_net") and not (d["net"]["on"] and d["net"]["fire"]):
            v = max([z["h_c"] for z in zs if z["h_c"] is not None], default=H_NET) or H_NET
            need("fire.h_net", v, fmt(v, 1) + " м — как в В1")
        if fire["system"] == "aupt" and not d["aupt"]["on"]:
            fire["system"] = "sep"
            out.append(Gap("aupt.on", "Система совмещена с АУПТ, а АУПТ не задано", "системы показаны раздельно", True, "Включите АУПТ и задайте его расход и напор или выберите другую систему."))
    for key, v, t in (("aupt.q", 10 * LS, "10 л/с"), ("aupt.h", 40.0, "40 м"), ("wt.q", 5 * M3H, "5 м³/ч"), ("wt.dh", 10.0, "10 м")):
        if empty(key):
            need(key, v, "условно " + t, True, "Задание смежного раздела.")
    return d, out


def house(d: Data, floors: int, need: Any, empty: Any) -> None:
    """Сеть дома: сколько квартир и стояков. Пока её расчёт выключен, значения нужны только для показа, замечаний о них нет."""
    n = d["net"]
    if n["ff"] is None:
        flats = d["bld"]["flats"]
        v = max(round(flats / floors), 1) if flats else 4
        if empty("net.ff"):
            need("net.ff", v, f"{v} — " + ("квартиры здания по этажам" if flats else "условно"))
        n["ff"] = v
    if n["nr"] is None:
        v = max(-(-int(n["ff"]) // 2), 1)
        if empty("net.nr"):
            need("net.nr", v, f"{v} — по стояку на две квартиры этажа")
        n["nr"] = v
    for k in ("scheme", "place", "l0", "step", "lf", "lk", "h_flat", "mat_main", "mat_riser", "mat_flat", "mat_fire", "v"):
        if n[k] in (None, ""):
            f = FIELDS["net." + k]
            if empty(f.key):
                need(f.key, f.default, f"{dict(f.options)[f.default] if f.options else fmt(f.default, 1)} — обычное значение")
            n[k] = f.default


def consumers(d: Data, norms: Norms, zs: list[dict], need: Any, out: list[Gap]) -> None:
    """Потребители или готовые расходы: без них считать нечего."""
    c = d["cons"]
    if c["mode"] == "ready":
        for k, v, t in (("q_day", 50 / 86400, "50 м³/сут"), ("q_hr", 5 * M3H, "5 м³/ч"), ("q_s", 2 * LS, "2 л/с")):
            if not c[k]:
                need("cons." + k, v, "условно " + t, True, "Впишите расход или переключите на расчёт по потребителям.")
        for i, z in enumerate(zs):
            if not z["q_s"]:
                v = c["q_s"] / len(zs)
                need(f"zone{i}.q_s", v, f"{fmt(v / LS, 2)} л/с — " + ("как у здания" if len(zs) == 1 else "поровну между зонами"), len(zs) > 1, title=f"Зона {z['n']}: секундный расход")
        return
    known = {a["name"]: a for a in norms.v("consumers")}
    first = next(iter(known))
    numbers = [z["n"] for z in zs]
    for i, a in enumerate(d["consumers"]):
        key, nm = f"cons{i}.", f"Потребители, строка {i + 1}: "
        if a.get("type") not in known and "qu" not in (a.get("norm") or {}):
            if a.get("type"):
                need(key + "type", first, f"условно «{first}»", True, "Выберите тип из справочника или задайте нормы.", f"{nm}нет норм для «{a['type']}»")
            else:
                need(key + "type", first, f"«{first}»", title=nm + "тип")
        if a.get("zone") not in numbers:
            need(key + "zone", numbers[0], f"зона {numbers[0]}", True, "Исправьте номер зоны.", f"{nm}зоны {a.get('zone') or '—'} нет")
        per = known.get(a["type"], {}).get("per", "")
        if not a.get("u"):
            need(key + "u", PEOPLE, f"условно {PEOPLE}", True, title=f"{nm}количество" + (f" ({per})" if per else ""))
        if not a.get("n") and not known.get(a["type"], {}).get("mode"):
            need(key + "n", a["u"], f"{fmt(a['u'], 0)} — по числу потребителей", hint="Так разрешает п. 5.4 СП 30.13330.2020, если число приборов неизвестно.", title=nm + "приборов")
    for i, z in enumerate(zs):
        if not any(a["zone"] == z["n"] and not known.get(a["type"], {}).get("mode") for a in d["consumers"]):
            d["consumers"].append({"type": first, "zone": z["n"], "u": PEOPLE, "n": PEOPLE})
            out.append(Gap(f"new{i}.u", ("Число жителей" if len(zs) == 1 else f"Зона {z['n']}: число жителей"), f"условно {PEOPLE}", True, "Нет ни одного потребителя. Другой тип — на странице «Потребители»."))


def shown(f: F, v: Any) -> str:
    from .units import UNITS
    if f.kind == "choice":
        return next((t for o, t in f.options if o == v), str(v))
    if f.kind == "bool":
        return "да" if v else "нет"
    if f.kind in ("text", "date", "int"):
        return str(v)
    u, k = next(iter(UNITS[f.unit].items()))
    return f"{fmt(v / k, f.nd, True)} {u}".strip()
