"""Деление здания на зоны по этажам и подсказки быстрого старта."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from math import ceil
from typing import Any

from .norms import Norms, jets_by_norm
from .schema import new_zone
from .units import M_PER_MPA, elev, fmt

TAP_H = 1.1                    # прибор над полом этажа, м
MAX = 4                        # зон в проекте
TOP = 60.0                     # напор у нижнего прибора, выше которого быстрый старт предлагает ещё одну зону


def bounds(d: dict[str, Any]) -> list[int]:
    """Верхний этаж каждой зоны: из надписи «10–18», иначе поровну."""
    zs, n = d["zones"], int(d["bld"]["floors"] or 9)
    out: list[int] = []
    for i, z in enumerate(zs):
        nums = [int(a) for a in re.findall(r"\d+", str(z.get("floors") or ""))]
        top = nums[-1] if nums else round(n * (i + 1) / len(zs))
        out.append(min(max(top, out[-1] + 1 if out else 1), max(n - (len(zs) - 1 - i), 1)))
    if out:
        out[-1] = max(n, out[-1])
    return out


def split(p: Any, tops: list[int]) -> None:
    """Поставить границы зон: надписи этажей и отметки приборов. Новая зона берёт потери и запас у прежней верхней."""
    d = p.data
    zs, fh = d["zones"], d["bld"]["floor_h"] or 3.0
    was = [z["n"] for z in zs]
    while len(zs) < len(tops):
        z = new_zone(max([a["n"] or 0 for a in zs], default=0) + 1)
        if zs:
            z.update({k: zs[-1][k] for k in ("h_free", "h_c", "h_h", "reserve", "h_pk_net")})
        zs.append(z)
    if len(zs) > len(tops):
        drop_zones(p, len(tops))
    lo = 1
    for z, top in zip(zs, tops, strict=True):
        z["floors"] = str(top) if top == lo else f"{lo}–{top}"
        z["z"], z["z_low"] = round((top - 1) * fh + TAP_H, 3), round((lo - 1) * fh + TAP_H, 3)
        z["z_pk"] = z["z_pk_low"] = None                      # их поставит программа по отметкам приборов
        lo = top + 1
    if len(was) != len(zs):
        share(d, tops)


def share(d: dict[str, Any], tops: list[int]) -> None:
    """Жителей — по зонам, пропорционально этажам. Трогаем только жильё: остальные потребители стоят на своих этажах."""
    rows = d["consumers"]
    if not rows or any(c.get("type") != rows[0].get("type") for c in rows):
        return
    u, n, keep = sum(c.get("u") or 0 for c in rows), sum(c.get("n") or 0 for c in rows), rows[0]
    d["consumers"] = []
    done_u, done_n = 0, 0
    for z, top in zip(d["zones"], tops, strict=True):
        k = top / tops[-1]
        a, b = round(u * k), round(n * k)
        d["consumers"].append({**keep, "zone": z["n"], "u": (a - done_u) or None, "n": (b - done_n) or None})
        done_u, done_n = a, b


def drop_zones(p: Any, n: int) -> None:
    """Оставить первые n зон. Правки и выбор оборудования убранных зон сбрасываются, потребители переходят в последнюю."""
    d = p.data
    gone = {z["n"] for z in d["zones"][n:]}
    del d["zones"][n:]
    for box in (p.over, p.selection, p.elements, p.shifts):
        for k in list(box):
            m = re.search(r"(?:^|:)zone(\d+)", k)
            if m and int(m[1]) >= n:
                del box[k]
    for c in d["consumers"]:
        if c.get("zone") in gone:
            c["zone"] = d["zones"][-1]["n"]


def low_head(d: dict[str, Any], floors: int, zones: int) -> float:
    """Напор у нижнего прибора зоны при делении здания поровну."""
    z = d["zones"][-1]
    per = ceil(floors / zones)
    return (z["h_free"] or 20.0) + (z["h_c"] or 5.0) + (per - 1) * (d["bld"]["floor_h"] or 3.0)


@dataclass
class Tip:
    title: str
    why: str
    button: str = ""                                     # пусто — уже так
    do: Callable[[Any], None] | None = None


def tips(p: Any, norms: Norms) -> list[Tip]:
    """Что программа предлагает по этажности, квартирам и напору."""
    d, out = p.data, []
    b = d["bld"]
    n = b["floors"]
    if not n:
        return [Tip("Впишите число этажей", "По нему программа предложит зоны и пожарный водопровод.")]
    n = int(n)
    k = next((i for i in range(1, MAX + 1) if low_head(d, n, i) <= TOP), MAX)
    tops = [round(n * (i + 1) / k) for i in range(k)]
    lim = norms.data["h_max_device"]["value"]
    one, many = low_head(d, n, 1), low_head(d, n, k)
    names = ", ".join(f"{(tops[i - 1] if i else 0) + 1}–{t}" for i, t in enumerate(tops))
    words = {1: "Одна зона", 2: "Две зоны", 3: "Три зоны", 4: "Четыре зоны"}
    title = f"{words[k]}: этажи {names}" if k > 1 else words[1]
    more = f" На нижних этажах останется до {fmt(many / M_PER_MPA)} МПа — туда программа поставит регуляторы." if many > lim else ""
    why = (f"В одной зоне у нижних приборов было бы {fmt(one / M_PER_MPA)} МПа при пределе {fmt(lim, 0)} м." if k > 1 else f"У нижних приборов {fmt(one / M_PER_MPA)} МПа.") + more
    now = bounds(d)
    same = now == tops and all(z["z"] is not None for z in d["zones"])
    out.append(Tip(title, why, "" if same else "Применить", None if same else lambda q, t=tops: split(q, t)))
    jets = jets_by_norm(norms.data["jets"]["value"], b["fclass"], n, b["area"], bool(b["corridor"]), b["height"], b["seats"])
    on = bool(d["fire"]["on"])
    if bool(jets) != on:
        out.append(Tip(f"Пожарный водопровод: струй {jets}" if jets else "Пожарный водопровод не нужен", "Табл. 7.1 СП 10.13130.2020, по классу здания и этажности.", "Включить" if jets else "Убрать", lambda q, v=bool(jets): q.set("fire.on", v)))
    else:
        out.append(Tip(f"Пожарный водопровод: струй {d['fire']['jets'] or jets}" if on else "Пожарный водопровод не нужен", "Табл. 7.1 СП 10.13130.2020, по классу здания и этажности."))
    two = norms.data["flats_two"]["value"]
    if (b["flats"] or 0) > two and int(d["inlet"]["count"]) < 2:
        out.append(Tip("Два ввода", f"Квартир больше {fmt(two, 0)}: {norms.ref('flats_two')}.", "Применить", lambda q: q.set("inlet.count", 2)))
    return out


def people(flats: int) -> int:
    """Жителей, если известно только число квартир: 2,5 человека на квартиру — ориентир, а не норма."""
    return ceil(flats * 2.5)


def set_people(p: Any, u: int | None, kind: str) -> None:
    """Число жителей здания — по зонам."""
    d = p.data
    if not d["consumers"]:
        d["consumers"].append({"type": kind, "zone": d["zones"][0]["n"], "u": u, "n": None})
    rows = d["consumers"]
    old = sum(c.get("u") or 0 for c in rows)
    if len(rows) == 1 or not old:
        rows[0]["u"] = u
        if len(d["zones"]) > 1 and len(rows) == 1:
            share(d, bounds(d))
        return
    left = u or 0
    for c in rows[:-1]:
        c["u"] = round((u or 0) * (c.get("u") or 0) / old)
        left -= c["u"]
    rows[-1]["u"] = left


__all__ = ["bounds", "split", "tips", "Tip", "people", "set_people", "drop_zones", "elev"]
