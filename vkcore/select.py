"""Подбор насосов и счётчиков (ТЗ, раздел 5): варианты с запасом и причинами отклонения."""
from __future__ import annotations

from typing import Any

from . import pumps as P
from .result import Option, Position, PumpGroup, Result
from .units import M3H, fmt

BIG = 2.0               # напор выше требуемого во столько раз — насос заведомо велик
ZONE = (0.5, 1.15)      # рекомендуемая зона: доля номинальной подачи (в каталоге CNP TD границ зоны нет — допущение)


def off_zone(z: float | None) -> float:
    """Насколько точка вышла из рекомендуемой зоны, с шагом 0,1: границы зоны — допущение, из-за пары процентов насос не меняем и не ругаем."""
    return 0.0 if z is None else round(max(ZONE[0] - z, z - ZONE[1], 0.0), 1)


def pump_curve(rec: dict) -> P.Curve | None:
    return [[q * M3H, h] for q, h in rec["qh"]] if rec.get("qh") else None


def pump_option(rec: dict, g: PumpGroup, h_in_max: float) -> Option:
    """Оценка одного насоса для группы: q и h — требуемые на группу."""
    q1 = g.q / g.n_work
    reasons: list[str] = []
    m: dict[str, Any] = {"n": rec.get("n"), "q1": q1}
    t_max = rec.get("t_max")
    if t_max and g.t > t_max:
        reasons.append(f"вода {fmt(g.t, 0)} °C горячее допустимой {fmt(t_max, 0)} °C")
    curve = pump_curve(rec)
    h_top = P.shutoff(curve) if curve else rec.get("h") or 0.0
    pn = (rec.get("pn") or 0) * 1e5 / (P.RHO * P.G)
    if pn and h_in_max + h_top > pn:
        reasons.append(f"давление {fmt((h_in_max + h_top) / 10.197, 1)} бар выше PN {fmt(rec['pn'], 0)}")
    if curve:
        hp = P.at(curve, q1)
        if hp is None:
            reasons.append(f"подача мала: кривая кончается на {fmt(curve[-1][0] / M3H, 1)} м³/ч, нужно {fmt(q1 / M3H, 1)}")
        else:
            m["hp"] = hp
            m["margin"] = hp / g.h - 1 if g.h > 0 else 0.0
            if hp < g.h - 1e-6:
                reasons.append(f"напор ниже требуемого на {fmt(g.h - hp, 1)} м")
            elif hp > BIG * g.h:
                reasons.append(f"насос велик: напор {fmt(hp, 1)} м при требуемых {fmt(g.h, 1)} м")
        if not reasons:
            if g.vfd:
                m["ratio"] = P.speed(curve, g.n_work, g.q, g.h)
                m["point"] = (g.q, g.h)
            else:
                m["point"] = P.working_point(curve, g.n_work, g.system)
                if m["point"] is None:
                    reasons.append("рабочая точка правее конца кривой: нужна дросселировка или частотное регулирование")
    else:
        m["hp"] = None
        qn, hn = rec.get("q") or 0, rec.get("h") or 0
        if q1 / M3H > qn:
            reasons.append(f"подача мала: номинальная {fmt(qn, 1)} м³/ч, нужно {fmt(q1 / M3H, 1)}")
        if g.h > hn:
            reasons.append(f"напор ниже требуемого на {fmt(g.h - hn, 1)} м")
        elif hn > BIG * g.h:
            reasons.append(f"насос велик: напор {fmt(hn, 1)} м при требуемых {fmt(g.h, 1)} м")
    qnom = (rec.get("q") or 0) * M3H
    m["zone"] = q1 / qnom if qnom else None
    eta = None
    if rec.get("qn"):
        pw = P.at([[q * M3H, w] for q, w in rec["qn"]], q1)
        eta = P.RHO * P.G * q1 * m["hp"] / (pw * 1000) if pw and m.get("hp") else None
    m["eta"] = eta
    # порядок: есть кривая → она табличная → в рекомендуемой зоне → наибольший КПД (если известен) → наименьшая мощность → запас
    rank = (curve is None, bool(rec.get("approx")), off_zone(m["zone"]), -round(eta or 0, 2), rec.get("n") or 1e9, m.get("margin", 9.0))
    return Option(rec, not reasons, reasons, m, rank)


def meter_option(rec: dict, q_avg: float, q_max: float, q_fire: float, q_min: float, lim: dict[str, float]) -> Option:
    """Счётчик по п. 4.3 ТЗ и п. 12.14–12.17 СП 30. Пожар — не причина отказа, а признак fire_ok."""
    v = rec.get("mtype") == "vane"
    s = rec["s"]
    ls = q_max * 1e3
    dh, dhf = s * ls * ls, s * ((q_max + q_fire) * 1e3) ** 2
    l1, l2 = (lim["vane"], lim["vane_fire"]) if v else (lim["turbine"], lim["turbine_fire"])
    reasons = []
    if rec["qexp"] * M3H < q_avg:
        reasons.append(f"эксплуатационный расход {fmt(rec['qexp'], 1)} м³/ч меньше среднечасового {fmt(q_avg / M3H, 2)}")
    if dh > l1:
        reasons.append(f"потери {fmt(dh)} м больше {fmt(l1, 1)} м")
    if q_max > rec["qmax"] * M3H:
        reasons.append(f"расчётный расход {fmt(q_max / M3H, 1)} м³/ч больше Qmax {fmt(rec['qmax'], 0)}")
    low = q_min < rec["qmin"] * M3H
    thr = rec.get("thr")
    blind = thr is not None and q_min < thr * M3H
    fire_ok = q_fire <= 0 or (dhf <= l2 and q_max + q_fire <= rec["qmax"] * M3H)
    m = {"dh": dh, "dh_fire": dhf, "lim": l1, "lim_fire": l2, "fire_ok": fire_ok, "low": low, "blind": blind, "thr": thr}
    return Option(rec, not reasons, reasons, m, (blind, low, not fire_ok, rec["dn"], dh))


def verdict(o: Option, kind: str) -> str:
    """Вывод по варианту одной строкой — для таблиц программы и протокола."""
    if not o.ok:
        return "; ".join(o.reasons)
    m, r = o.metrics, o.rec
    if kind == "meter":
        return "; ".join(["подходит"] + (["пожарный расход — через обводную линию"] if not m["fire_ok"] else []) + (["мин. расход ниже Qmin"] if m["low"] else []))
    out = ["подходит"]
    if not r.get("qh"):
        out = ["проверить по графику изготовителя"]
    elif r.get("approx"):
        out.append("кривая приближённая")
    z = m.get("zone")
    if z and off_zone(z):
        out.append(f"вне зоны: {fmt(z * 100, 0)} % номинала")
    if not r.get("pn"):
        out.append("PN уточнить")
    return "; ".join(out)


# ---------------------------------------------------------------- арматура, баки, вставки: таблица из базы
VTYPE = {"KRAN": "кран", "ZATVOR": "затвор", "ZADVIZHKA": "задвижка", "ZATVOR_K": "затвор"}
STATUS = {"ok": "подобрано", "pre": "предварительно", "bad": "не подходит", "old": "устарело", "none": "нет марки"}


def candidates(items: list[dict], e: Any, all_dn: bool = False) -> list[Option]:
    """Записи базы для элемента схемы e. Потери — по Kv и расходу участка."""
    if e.kind == "pump":                                   # дренажный насос: его параметры — в опросном листе
        return []
    out = []
    need_v = (e.params.get("v") or 0) * 1000
    q = (e.params.get("q") or 0) / M3H
    for r in items:
        if e.kind == "tank":
            if e.block != "BAK":
                continue
        elif e.dn and r.get("dn") != e.dn and not all_dn:
            continue
        why = []
        if e.dn and r.get("dn") and r["dn"] != e.dn:
            why.append(f"DN{r['dn']:g} вместо DN{e.dn:g}")
        if e.pn and r.get("pn") and r["pn"] < e.pn:
            why.append(f"PN{r['pn']:g} ниже PN{e.pn:g}")
        if e.block in VTYPE and r.get("vtype") and r["vtype"] != VTYPE[e.block]:
            why.append(f"это {r['vtype']}, на схеме {VTYPE[e.block]}")
        bar = (e.params.get("set") or 0) / 10.197
        if bar and r.get("pmax") and not (r.get("pmin") or 0) <= bar <= r["pmax"]:
            why.append(f"настройка до {fmt(r['pmax'], 1, True)} бар, нужно {fmt(bar, 1)}")
        if need_v and (r.get("v") or 0) < need_v:
            why.append(f"объём меньше {fmt(need_v, 0)} л")
        dh = (q / r["kv"]) ** 2 * 1e5 / (P.RHO * P.G) if r.get("kv") and q else r["s"] * (q / 3.6) ** 2 if r.get("s") and q else None
        out.append(Option(r, not why, why, {"dh": dh}, (r.get("v") or 0, dh if dh is not None else 9.0, r.get("mass") or 1e6)))
    out.sort(key=lambda o: (not o.ok, o.rank))
    return out


def element_edit(e: Any, rec: dict) -> dict[str, Any]:
    """Что записать в правки элемента, когда выбрана запись базы. dn — чтобы заметить, что диаметр потом изменился."""
    return {"title": e.name, "model": rec["model"], "maker": rec.get("maker") or "", "mass": rec.get("mass"), "code": rec.get("article") or "", "dn": e.dn}


def fill_empty(elements: dict[str, dict], r: Result, items: Any) -> int:
    """Ставит лучшую подходящую запись базы всем позициям без марки. Изготовитель — тот, что уже выбран для этого вида."""
    s, n = r.scheme, 0
    used = {e.kind: e.maker for e in s.els if e.maker and e.kind not in ("pump", "meter")}
    for row in s.spec:
        e = s.el(row.keys[0])
        if row.model or e.kind in ("pump", "meter", "kip", "") or (e.kind == "tank" and not e.params.get("v")):
            continue                                       # бак без расчётного объёма программа не выбирает
        ok = [o for o in candidates(items(e.kind), e) if o.ok]
        ok.sort(key=lambda o: o.rec.get("maker") != used.get(e.kind))
        if ok:
            used.setdefault(e.kind, ok[0].rec.get("maker"))
            for k in row.keys:
                elements.setdefault(k, {}).update(element_edit(s.el(k), ok[0].rec))
            n += 1
    return n


def position_status(q: Position) -> str:
    c = q.chosen
    if c is None:
        return "none"
    if not c.ok:
        return "bad"
    return "ok" if c.rec.get("verified") and not c.rec.get("approx") and (q.kind != "pump" or c.rec.get("qh")) else "pre"


def statuses(r: Result, base: dict[tuple[str, str], dict]) -> dict[str, str]:
    """Статус подбора по позициям спецификации. base: (изготовитель, марка) → запись базы."""
    out = {}
    for row in r.scheme.spec:
        e = r.scheme.el(row.keys[0])
        q = r.positions.get(e.params.get("position", ""))
        dn = e.params.get("picked_dn")
        if q:
            out[row.pos] = position_status(q)
        elif not e.model:
            out[row.pos] = "none"
        elif dn and e.dn and dn != e.dn:
            out[row.pos] = "old"
        else:
            rec = base.get((e.maker, e.model))
            out[row.pos] = "pre" if rec and not rec["verified"] else "ok"
    return out
