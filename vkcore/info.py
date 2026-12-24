"""Что показать об элементе или трубе по щелчку на схеме. Только чтение результата расчёта."""
from __future__ import annotations

from typing import Any

from . import hydraulics as HY
from .result import Result
from .scheme import El, Seg
from .units import LS, M3H, M_PER_MPA, RHO, G, fmt

Row = tuple[str, str]
# поля исходных данных, которые удобно править прямо на схеме
QUICK = {"NASOS:zone": ["pref.pump", "ps.n_work", "ps.n_res", "ps.control"], "NASOS:fire": ["pref.pump", "ps.n_res_fire", "fire.reserve", "fire.jockey"], "NASOS_J": ["fire.jockey"], "NASOS:circ": ["gvs.q_ht", "gvs.h_sup", "gvs.h_circ"],
         "NASOS:drain": ["room.pit_size"], "SCHETCHIK:meter": ["pref.meter", "inlet.node"], "SCHETCHIK:wm": ["pref.meter"], "SCHETCHIK:gm": ["gvs.meter", "pref.meter"], "SCHETCHIK": ["gvs.meter"],
         "GOLOVKA": ["fire.heads"], "UZEL_UPR": ["aupt.uu"], "VODOPODG": ["wt.q", "wt.dh", "wt.bypass"], "BAK": ["ps.tank_v"], "REZERVUAR": ["ps.tank_level"], "inlet": ["inlet.count", "inlet.node", "inlet.dn", "inlet.mat"], "line2": ["fire.lines", "fire.n_pk"], "around": ["ps.bypass"],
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
    if e.params.get("v"):
        out.append(("Нужный объём", f"{fmt(e.params['v'] * 1000, 0)} л"))
    return out


def pipe_of(r: Result, s: Seg) -> HY.Pipe | None:
    """Труба участка: ввод — из своего материала, остальное — из материала насосной."""
    i = r.x["inlet_pipe"]
    if s.mod == "circ" and r.x.get("circ_group"):
        return r.x["circ_group"].branch
    if s.mod.startswith("inlet") and s.dn == i.dn:
        return i
    return next((HY.pipe_from(a) for a in r.x["db_pipes"] if a["dn"] == s.dn), None)


def pipe(r: Result, s: Seg) -> tuple[str, list[Row]]:
    out: list[Row] = []
    p = pipe_of(r, s) if s.dn else None
    if p:
        out.append(("Труба", p.title))
    if s.q and p:
        t = 5.0 if s.sysm[:1] == "В" else 60.0
        out += [("Расход", f"{fmt(s.q / LS)} л/с ({fmt(s.q / M3H, 1)} м³/ч)"), ("Скорость", f"{fmt(HY.velocity(s.q, p.d))} м/с"), ("Потери на 1 м", f"{fmt(HY.loss(p, s.q, 1.0, t=t) * RHO * G, 0)} Па")]
    elif not s.q:
        out.append(("Расход", "расчётного расхода нет"))
    return f"Трубопровод {s.sysm}" + (f" DN{s.dn:g}" if s.dn else ""), out


def run_of(segs: list[Seg], s: Seg) -> list[Seg]:
    """Весь участок: куски той же трубы с тем же расходом в том же модуле."""
    return [a for a in segs if (a.sysm, a.dn, a.q, a.mod) == (s.sysm, s.dn, s.q, s.mod)]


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
