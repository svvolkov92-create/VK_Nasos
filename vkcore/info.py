"""Что показать об элементе или трубе по щелчку на схеме. Только чтение результата расчёта."""
from __future__ import annotations

from typing import Any

from . import hydraulics as HY
from .motor import motor
from .net import Section
from .result import Result
from .scheme import El
from .units import LS, M3H, M_PER_MPA, RHO, G, fmt

Row = tuple[str, str]
# поля исходных данных, которые удобно править прямо на схеме
QUICK = {"NASOS:zone": ["pref.pump", "ps.n_work", "ps.n_res", "ps.control"], "NASOS:fire": ["pref.pump", "ps.n_res_fire", "fire.reserve", "fire.jockey"], "NASOS_J:night": ["ps.night", "pref.pump"], "NASOS_J": ["fire.jockey"], "NASOS:circ": ["gvs.q_ht", "gvs.h_sup", "gvs.h_circ"],
         "NASOS:drain": ["room.drain_q", "room.drain_h", "room.pit_size"], "SCHETCHIK:meter": ["pref.meter", "inlet.node"], "SCHETCHIK:wm": ["pref.meter"], "SCHETCHIK:gm": ["gvs.meter", "pref.meter"], "SCHETCHIK": ["gvs.meter"],
         "GOLOVKA": ["fire.heads"], "UZEL_UPR": ["aupt.uu"], "VODOPODG": ["wt.q", "wt.dh", "wt.bypass"], "BAK": ["ps.night", "ps.tank_v", "ps.starts", "ps.night_drop"], "REZERVUAR": ["ps.res_n", "ps.res_level", "ps.res_w", "ps.tank_level"], "inlet": ["inlet.count", "inlet.node", "inlet.dn", "inlet.mat"], "line2": ["fire.lines", "fire.n_pk"], "around": ["ps.bypass"],
         "PRIYAMOK": ["room.pit_size"]}


def quick(e: El) -> list[str]:
    pos = str(e.params.get("position", "")).split(".")[-1]                 # zone0.wm → wm
    named = QUICK.get(f"{e.block}:{pos.rstrip('0123456789')}") or QUICK.get(e.block)
    if named:
        return named
    tail = e.key.split(".")[-1]
    if e.block == "REG_DAVL":
        return ["inlet.prv", "inlet.prv_set"] if e.key == "prv_main" else ["fire.prv"] if e.key.startswith("fire") else ["ps.prv_floor", "ps.prv_floor_set", "ps.prv_n"]
    if tail in ("v0", "va", "vb"):
        return QUICK["inlet"]
    if tail in ("sv2", "ov2"):
        return QUICK["line2"]
    return QUICK["around"] if e.key.startswith("zone") and tail in ("bv", "bchk") else []


# что меняет поле, словами: для подписи у подсвеченного места схемы
WHAT = {"ps.n_work": "число и марку насосов, DN ветвей", "ps.n_res": "число резервных насосов", "ps.control": "марку насосов, датчик и бак", "ps.unit": "рамку комплектной установки", "ps.reservoir": "резервуар и напор насосов", "ps.bypass": "обводную линию насосов",
        "ps.h_int": "напор насосов", "ps.axis": "отметку оси и подпор", "ps.tank_v": "объём бака", "ps.night": "бак или малый ночной насос", "ps.q_low": "нужен ли бак для ночи", "ps.starts": "объём бака", "ps.night_drop": "объём бака", "ps.res_n": "число и размеры резервуаров", "ps.res_level": "размеры резервуаров", "ps.res_w": "размеры резервуаров", "ps.res_fill": "объём резервуара", "ps.res_hours": "пожарный запас в резервуаре", "ps.res_top": "пожарный запас в резервуаре", "ps.n_res_fire": "число резервных пожарных насосов", "tu.h_gar": "нужны ли насосы и их напор", "tu.h_gar_fire": "напор пожарных насосов", "tu.h_max": "регулятор после узла учёта",
        "inlet.count": "число вводов", "inlet.node": "место счётчика", "inlet.dn": "диаметр ввода", "inlet.prv": "регулятор после узла учёта", "inlet.prv_set": "настройку регулятора", "inlet.h_node": "напор насосов", "fire.jets": "пожарный расход и насосы", "fire.q_jet": "пожарный расход и насосы",
        "fire.lines": "число трубопроводов пожарной насосной", "fire.n_pk": "число трубопроводов пожарной насосной", "fire.heads": "патрубки для пожарных машин", "fire.jockey": "жокей-насос с баком", "fire.prv": "регулятор после пожарных насосов", "fire.reserve": "напор пожарных насосов",
        "fire.zoning": "число пожарных групп", "gvs.scheme": "отводы на ГВС и узлы учёта", "gvs.q_ht": "расход и насос циркуляции", "gvs.h_sup": "напор насоса циркуляции", "gvs.h_circ": "напор насоса циркуляции", "gvs.meter": "счётчик на подпитке ГВС", "room.pit": "дренажные насосы",
        "pref.pump": "марку всех насосов", "pref.meter": "марку счётчиков", "pref.pn": "класс давления арматуры", "h_c": "напор насосов зоны", "h_h": "напор насосов зоны", "z": "напор насосов зоны", "h_free": "напор насосов зоны", "reserve": "напор насосов зоны", "supply": "есть ли насосы у зоны", "meter": "узел учёта зоны", "u": "расход зоны, счётчик и насосы"}
PAGE_MODS = {"tu": "inlet", "inlet": "inlet", "gvs": "circ", "fire": "fire", "wt": "wt", "ps": "zone", "room": "drain", "zones": "zone", "aupt": "aupt"}


def affects(s: Any, key: str, d: dict[str, Any]) -> tuple[list[str], str]:
    """(модули схемы, что изменится) для поля исходных данных. Пусто — на схеме не видно."""
    g, _, k = key.partition(".")
    mods = [m.key for m in s.mods]

    def like(*heads: str) -> list[str]:
        return [m for m in mods if m.rstrip("0123456789") in heads]
    base = g.rstrip("0123456789")
    if g in ("obj", "bld") and key not in ("bld.z_pump", "bld.z_meter"):
        return [], ""
    if base == "zone":
        i = g[4:]
        out = [m for m in (f"fire{i}",) if m in mods] if k in ("z_pk", "z_pk_low", "h_pk_net") else [m for m in (f"zone{i}", f"wm{i}") if m in mods]
        return out, WHAT.get(k, "расчёт зоны")
    if base == "cons" and g != "cons":
        rows = d["consumers"]
        n = rows[int(g[4:])].get("zone") if int(g[4:]) < len(rows) else None
        i = next((i for i, z in enumerate(d["zones"]) if z.get("n") == n), None)
        return [m for m in ("inlet", f"zone{i}") if m in mods], WHAT["u"]
    if key in ("ps.n_res_fire",) or g == "fire":
        out = like("fire")
    elif g == "aupt":
        out = like("aupt") or like("fire")
    elif g == "gvs":
        out = like("zone") if key in ("gvs.scheme", "gvs.meter", "gvs.dh_hx", "gvs.place") else like("circ", "t", "zone") if key == "gvs.t_hot" else like("circ") or like("zone")
    elif g == "net":
        return like("fire") if key in ("net.fire", "net.mat_fire") else like("zone"), "потери в сети и напор насосов"
    elif key == "pref.pump":
        out = like("zone", "fire")
    elif g == "ps" or key == "bld.z_pump":
        out = like("zone")
    elif g in ("tu", "inlet") or key in ("bld.z_meter", "pref.meter"):
        out = ["fire"] if key == "tu.h_gar_fire" and "fire" in mods else like("inlet")
    elif g == "wt":
        out = like("wt") or like("inlet")
    elif key in ("room.pit", "room.pit_size", "room.drain_q", "room.drain_h"):
        out = like("drain")
    else:
        return [], ""
    return out, WHAT.get(key, "")


def page_mod(s: Any, page: str) -> str | None:
    """Какую часть схемы показать крупно вместе со страницей."""
    head = PAGE_MODS.get(page)
    return next((m.key for m in s.mods if m.key.rstrip("0123456789") == head), None) if head else None


def element(r: Result, e: El) -> list[Row]:
    out: list[Row] = [("Узел", e.node), ("Система", e.sysm)]
    if e.dn:
        out.append(("Диаметр", f"DN{e.dn:g}" + (f", PN{e.pn:g}" if e.pn else "")))
    g = next((a for a in r.groups if a.key == e.params.get("position")), None)
    q = r.positions.get(str(e.params.get("position", "")))
    ch = q.chosen if q else None
    if g:
        out.append(("Нужно на насос", f"{fmt(g.q / g.n_work / M3H, 1)} м³/ч; {fmt(g.h, 1)} м"))
        if g.point:
            out.append(("Рабочая точка группы", f"{fmt(g.point[0] / M3H, 1)} м³/ч; {fmt(g.point[1], 1)} м"))
        if g.ratio:
            out.append(("Обороты", f"{fmt(g.ratio * 100, 0)} %"))
        if ch and ch.metrics.get("margin") is not None:
            out.append(("Запас по напору", f"{fmt(ch.metrics['margin'] * 100, 0)} %"))
        if ch and ch.metrics.get("eta"):
            out.append(("КПД", f"{fmt(ch.metrics['eta'] * 100, 0)} %"))
        out.append(("Двигатель", f"{fmt(g.p_motor, 2, True)} кВт" + (f", на валу {fmt(g.p_shaft / 1000)} кВт" if g.p_shaft else "")))
        if ch:
            m = motor(ch.rec)
            out += [(t, v) for t, v in (("Питание", ", ".join(a for a in (m.supply, f"{m.text('i', 2)} А" if m.i else "", f"cos φ {m.text('cos', 2)}" if m.cos else "") if a)), ("Пусковой ток", f"≈ {fmt(m.start, 0)} А при прямом пуске" if m.start else ""), ("Исполнение", m.body)) if v]
        if g.npsh_a is not None:
            out.append(("Кавитационный запас", f"{fmt(g.npsh_a, 1)} м" + (f", насосу нужно {fmt(g.npsh_r, 1)} м" if g.npsh_r else "")))
    elif q and q.kind == "meter" and ch:
        m = ch.metrics
        out += [("Потери", f"{fmt(m['dh'])} м, предел {fmt(m['lim'], 1)} м")] + ([("Потери при пожаре", f"{fmt(m['dh_fire'])} м, предел {fmt(m['lim_fire'], 1)} м")] if m["dh_fire"] != m["dh"] else [])
    elif e.params.get("q"):
        out.append(("Расход", f"{fmt(e.params['q'] / LS)} л/с"))
    if e.params.get("h") is not None:
        out.append(("Давление", f"{fmt(max(e.params['h'], 0) / M_PER_MPA)} МПа ({fmt(e.params['h'], 1)} м)"))
    if e.params.get("set"):
        a, dh = e.params, e.params["dh"]
        out += [("Настройка", f"{fmt(a['set'] / M_PER_MPA)} МПа ({fmt(a['set'], 1)} м)"), ("До регулятора", f"{fmt(a['before'] / M_PER_MPA)} МПа ({fmt(a['before'], 1)} м)"), ("Потери в открытом", f"{fmt(dh, 1)} м" if dh is not None else "нет Kv в базе")]
    if e.params.get("h_need"):
        out.append(("Нужный напор", f"{fmt(e.params['h_need'], 1)} м"))
    for k, t in (("at", "Настройка"), ("below", "Настройка ниже"), ("top", "Наибольшее давление")):
        if e.params.get(k):
            out.append((t, f"{fmt(e.params[k] / M_PER_MPA)} МПа ({fmt(e.params[k], 1)} м)"))
    if e.params.get("v"):
        out.append(("Нужный объём", f"{fmt(e.params['v'] * 1000, 0)} л"))
    return out


def pipe_of(r: Result, s: Section) -> HY.Pipe | None:
    """Труба участка: ввод — из своего материала, остальное — из материала насосной."""
    i = r.x["inlet_pipe"]
    if s.mod == "circ" and r.x.get("circ_group"):
        return r.x["circ_group"].branch
    if s.mod.startswith("inlet") and s.dn == i.dn:
        return i
    return next((HY.pipe_from(a) for a in r.x["db_pipes"] if a["dn"] == s.dn), None)


def pipe(r: Result, s: Section) -> tuple[str, list[Row]]:
    """Участок трубы: откуда и докуда, расход, скорость, потери."""
    out: list[Row] = []
    if len(s.ends) == 2:
        out.append(("Участок", f"{s.ends[0]} — {s.ends[1]}"))
    p = pipe_of(r, s) if s.dn else None
    if p:
        out.append(("Труба", p.title))
    t = 5.0 if s.sysm[:1] == "В" else 60.0
    for q, sfx in ((s.q, ""), (s.qf, " при пожаре")):
        if q and p:
            out += [("Расход" + sfx, f"{fmt(q / LS)} л/с ({fmt(q / M3H, 1)} м³/ч)"), ("Скорость" + sfx, f"{fmt(HY.velocity(q, p.d))} м/с"), ("Потери на 1 м" + sfx, f"{fmt(HY.loss(p, q, 1.0, t=t) * RHO * G, 0)} Па")]
    if not s.flow:
        out.append(("Расход", "расчётного расхода нет"))
    if s.note:
        out.append(("Когда", s.note[0].upper() + s.note[1:]))
    return f"Трубопровод {s.sysm}" + (f" DN{s.dn:g}" if s.dn else ""), out


def changes(old: Any, new: Any) -> tuple[list[str], set[str]]:
    """Что изменилось на схеме после пересчёта: строки для человека и ключи элементов для подсветки."""
    a, b = {e.key: e for e in old.els}, {e.key: e for e in new.els}
    add, gone = [k for k in b if k not in a], [k for k in a if k not in b]
    out, keys = [], set(add)
    if add:
        out.append(f"добавлено {len(add)}: " + _names([b[k] for k in add]))
    if gone:
        out.append(f"убрано {len(gone)}: " + _names([a[k] for k in gone]))
    seen, first = set(), 0
    for k in b:
        if k not in a:
            continue
        x, y = a[k], b[k]
        t = ""
        if (x.maker, x.model) != (y.maker, y.model) and not x.model:
            first += 1
            keys.add(k)
            one = f"{y.maker} {y.model}".strip()
        elif (x.maker, x.model) != (y.maker, y.model):
            t = f"{x.model or 'без марки'} → {y.model or 'без марки'}"
        elif x.dn != y.dn:
            t = f"диаметр DN{x.dn or 0:g} → DN{y.dn or 0:g}"
        if t:
            keys.add(k)
            if t not in seen:
                seen.add(t)
                out.append(t)
    if first:
        out.insert(0, f"выбрана марка {one}" if len({(b[k].maker, b[k].model) for k in keys if k in a and not a[k].model}) == 1 else f"выбраны марки у {first} элементов")
    return out, keys


def _names(es: list[El]) -> str:
    n: dict[str, int] = {}
    for e in es:
        t = e.name.split(" DN")[0].split(",")[0].lower()
        n[t] = n.get(t, 0) + 1
    return ", ".join(f"{t}" + (f" ×{c}" if c > 1 else "") for t, c in list(n.items())[:4]) + ("…" if len(n) > 4 else "")
