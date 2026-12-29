"""Сеть дома: участки от насосов до диктующего прибора собираются сами по этажности, стоякам и способу разводки.

Расход участка — вероятностный метод: доля NP зоны по числу квартир, которые он питает. Диаметр — наименьший по скорости,
любой можно заменить (zone["net_dn"]). Формулы труб — те же, что у ввода и обвязки (hydraulics).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from . import flows as FL
from . import hydraulics as HY
from .norms import interp
from .units import LS

Pipes = Callable[[str], list[HY.Pipe]]
SCHEMES = [("risers", "стояки у квартир"), ("floors", "главный стояк, на этажах — коллекторы")]


@dataclass
class Seg:
    """Участок. keys — ключи правки диаметра: у стояка в строку сложены этажи с одним DN."""
    keys: list[str]
    name: str
    part: str                      # main — подвал, riser — стояк, flat — квартира
    units: float                   # сколько квартир питает
    q: float                       # м³/с
    length: float
    h: float
    pipe: HY.Pipe | None = None
    manual: bool = False
    a: int = 0                     # стояк: от этажа (0 — подвал) до этажа
    b: int = 0
    dns: list[float] = field(default_factory=list)          # из чего выбирать вручную

    @property
    def v(self) -> float:
        return HY.velocity(self.q, self.pipe.d) if self.pipe else 0.0


@dataclass
class Net:
    """Путь до диктующего прибора одной системы одной зоны."""
    zone: int
    sysm: str                      # В1, Т3, В2
    f1: int
    f2: int
    risers: int
    segs: list[Seg] = field(default_factory=list)
    k_cir: float = 0.0             # добавка на циркуляцию на начальном участке

    @property
    def total(self) -> float:
        return sum(s.h for s in self.segs)


def np_of(table: list[list[float]], alpha: float) -> float:
    """NP по α — для расходов, которые заданы готовыми."""
    return interp([[a, x] for x, a in table], alpha)


def floors(z: dict[str, Any], fh: float) -> tuple[int, int]:
    """Нижний и верхний этаж зоны по отметкам приборов."""
    a, b = (max(int((v + 1e-6) // fh) + 1, 1) for v in (z["z_low"], z["z"]))
    return min(a, b), b


def path(d: dict[str, Any], i: int, sysm: str, flow: FL.Flow, table: list[list[float]], pipes: Pipes, v: Any, z_from: float, kcir: tuple[float, float] = (0.0, 0.0)) -> Net:
    """Участки В1 или Т3 зоны i. v — функция значений справочника норм, z_from — ось насосов, kcir — (K_cir, 0)."""
    n, z, fh = d["net"], d["zones"][i], d["bld"]["floor_h"]
    f1, f2 = floors(z, fh)
    st = n["scheme"] == "risers"
    ff, risers = max(float(n["ff"]), 1.0), max(int(n["nr"]), 1) if st else 1
    hot = sysm == "Т3"
    t = (d["gvs"]["t_hot"] if hot else d["gvs"]["t_cold"]) or 5.0
    lv, k, vmax, own = f2 - f1 + 1, v("k_local_hh"), n["v"], z.get("net_dn") or {}
    every = lv * ff
    q0 = flow.q0 or 0.2
    np1 = (flow.np_ if flow.np_ > 0 else np_of(table, flow.q_s / LS / (5 * q0))) / every       # NP одной квартиры
    net = Net(i, sysm, f1, f2, risers, k_cir=kcir[0])
    pre = {"В1": "c", "Т3": "h"}[sysm] + ("" if st else "k") + ":"

    def add(key: str, name: str, part: str, units: float, length: float, mat: str, a: int = 0, b: int = 0, more: float = 0.0) -> Seg:
        q = flow.q_s if units >= every - 1e-9 else min(5 * q0 * FL.alpha(table, np1 * units) * LS, flow.q_s)
        q *= 1 + more
        s = segment(pre + key, name, part, units, q, length, pipes(mat), own, vmax, k, t)
        s.a, s.b = a, b
        net.segs.append(s)
        return s
    per = ff / risers                                        # квартир на этаже у одного стояка
    mid = st and n["place"] == "mid" and risers > 1
    add("m0", "Подвал: насосная — " + ("развилка" if mid else "первый стояк" if st else "главный стояк"), "main", every, n["l0"], n["mat_main"], more=kcir[0])
    side = -(-risers // 2) if mid else risers                # стояков в ту сторону, где диктующий
    for j in range(1, side):
        add(f"m{j}", f"Подвал: стояк {j} — {j + 1}", "main", (side - j) * per * lv, n["step"], n["mat_main"])
    add("r0", f"Стояк: подвал — эт. {f1}" + (", мимо нижних этажей" if f1 > 1 else ""), "riser", per * lv, max(z["z_low"] - z_from, 1.0), n["mat_riser"], 0, f1)
    last: Seg | None = None
    for f in range(f1, f2):
        s = add(f"r{f}", "", "riser", per * (f2 - f), fh, n["mat_riser"], f, f + 1)
        if last and last.pipe == s.pipe and last.manual == s.manual:
            last.keys += s.keys
            last.length, last.h, last.b = last.length + s.length, last.h + s.h, s.b
            net.segs.pop()
        else:
            last = s
    for s in net.segs:
        if s.part == "riser" and s.a:
            s.name = f"Стояк: эт. {s.a} — {s.b}"
    fl = add("f", "Ввод в квартиру и разводка" if st else "От коллектора до дальнего прибора", "flat", 1, n["lf"] if st else n["lk"], n["mat_flat"])
    q = fl.q / LS
    net.segs.append(Seg([], "Счётчик квартиры DN 15", "flat", 1, fl.q, 0.0, v("meter_flat_s") * q * q))
    net.segs.append(Seg([], "Фильтр и обратный клапан квартиры", "flat", 1, fl.q, 0.0, n["h_flat"] or 0.0))
    return net


def segment(key: str, name: str, part: str, units: float, q: float, length: float, ps: list[HY.Pipe], own: dict[str, float], vmax: float, k: float, t: float, dn_min: float = 0) -> Seg:
    mine = next((p for p in ps if p.dn == own.get(key)), None)
    pipe = mine or HY.choose(ps, q, vmax, dn_min) or max(ps, key=lambda p: p.d)
    return Seg([key], name, part, units, q, length, HY.loss(pipe, q, length, share=k, t=t), pipe, mine is not None, dns=sorted({p.dn for p in ps}))


def fire_path(d: dict[str, Any], i: int, code: str, z_pk: float, q: float, pipes: Pipes, v: Any, z_from: float) -> Net:
    """Сеть В2 до диктующего крана: весь расход струй идёт до верха одним путём — это запас."""
    n, fh = d["net"], d["bld"]["floor_h"]
    st = n["scheme"] == "risers"
    risers = max(int(n["nr"]), 1) if st else 1
    side = -(-risers // 2) if st and n["place"] == "mid" and risers > 1 else risers
    f2 = max(int((z_pk + 1e-6) // fh) + 1, 1)
    own = (d["zones"][i].get("net_dn") or {}) if i < len(d["zones"]) else {}
    net = Net(i, code, 1, f2, risers)
    k, vmax, t, dn = v("k_local_fire"), v("v_fire"), d["gvs"]["t_cold"] or 5.0, float(d["fire"]["dn"])
    ps = pipes(n["mat_fire"])
    net.segs = [segment("p:m", "Подвал: насосная — дальний стояк", "main", 0, q, n["l0"] + (side - 1) * n["step"], ps, own, vmax, k, t, dn),
                segment("p:r", f"Пожарный стояк: подвал — эт. {f2}", "riser", 0, q, max(z_pk - z_from, 1.0), ps, own, vmax, k, t, dn)]
    net.segs[1].b = f2
    return net


def compare(zr: Any, z: dict[str, Any], nets: dict[Any, Net]) -> dict[str, Any]:
    """Потери числом и по схеме дома для одной зоны и что от этого станет с требуемым напором."""
    num = {"c": float(z["h_c"] or 0), "h": float(z["h_h"] or 0)}
    net = {s: nets[zr.idx, code].total for s, code in (("c", "В1"), ("h", "Т3")) if (zr.idx, code) in nets}

    def head(loss: dict[str, float]) -> float:
        c = zr.h_c - zr.loss["c"] + loss.get("c", zr.loss["c"])
        return c if zr.h_t is None else max(c, zr.h_t - zr.loss["h"] + loss.get("h", zr.loss["h"]))
    return {"num": num, "net": net, "h_num": head(num) - zr.h_req, "h_net": head(net) - zr.h_req}


def text(net: Net) -> str:
    """Участки одной строкой — для протокола расчёта."""
    from .units import fmt
    return "; ".join(f"{s.name.lower()}{f' DN {s.pipe.dn:g}, {fmt(s.q / LS, 2)} л/с, {fmt(s.length, 1)} м' if s.pipe else ''}: {fmt(s.h)}" for s in net.segs)
