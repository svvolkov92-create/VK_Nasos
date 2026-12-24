"""Подбор насосов и счётчиков (ТЗ, раздел 5): варианты с запасом и причинами отклонения."""
from __future__ import annotations

from typing import Any

from . import pumps as P
from .result import Option, PumpGroup
from .units import M3H, fmt

BIG = 2.0               # напор выше требуемого во столько раз — насос заведомо велик
ZONE = (0.5, 1.15)      # рекомендуемая зона: доля номинальной подачи (в каталоге CNP TD границ зоны нет — допущение)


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
    z = m["zone"]
    off = 0.0 if z is None else max(ZONE[0] - z, z - ZONE[1], 0.0)        # насколько точка вышла из рекомендуемой зоны
    eta = None
    if rec.get("qn"):
        pw = P.at([[q * M3H, w] for q, w in rec["qn"]], q1)
        eta = P.RHO * P.G * q1 * m["hp"] / (pw * 1000) if pw and m.get("hp") else None
    m["eta"] = eta
    # порядок: есть кривая → в рекомендуемой зоне → наибольший КПД (если известен) → наименьшая мощность → запас
    rank = (curve is None, round(off, 1), -(eta or 0), rec.get("n") or 1e9, m.get("margin", 9.0))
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
