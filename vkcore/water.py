"""Расчёт потребителей: расходы по каждой строке, по зонам и зданию, баланс водопотребления и водоотведения."""
from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil
from typing import Any

from . import flows as FL
from .norms import Norms
from .schema import CONS_NORM, Data
from .units import LS, M3H, fmt

M3D = 1 / 86400
WATERS = (("tot", "Общий"), ("cold", "Холодная, В1"), ("hot", "Горячая, Т3"))


def norm_of(c: dict, norms: dict[str, dict]) -> dict:
    """Нормы строки: из справочника, с заменами этого проекта."""
    zero = {k: 0.0 for k, _ in CONS_NORM}
    return {**zero, **norms.get(c["type"], {}), **{k: v for k, v in (c.get("norm") or {}).items() if v is not None}}


def group(c: dict, t: dict, water: str) -> FL.Group:
    if water == "tot":
        a = (t["qu"], t["qhr"], t["q0"], t["q0hr"])
    elif water == "hot":
        a = (t["qu_h"], t["qhr_h"], t["q0p"], t["q0hrp"])
    else:
        a = (t["qu"] - t["qu_h"], t["qhr"] - t["qhr_h"], t["q0p"], t["q0hrp"])
    return FL.Group(c.get("name") or c["type"], c["u"], c["n"] or 0, *a, float("inf") if t.get("mode") == "loss" else t["T"] or 24, c.get("u_hr"))


@dataclass
class Line:
    """Строка потребителей и её собственные расходы (без сложения с другими)."""
    title: str
    zone: Any
    per: str
    u: float
    u_hr: float
    n: float
    norm: dict
    flow: dict[str, FL.Flow]

    @property
    def loss(self) -> bool:
        return self.norm.get("mode") == "loss"

    @property
    def drain(self) -> float:
        """Водоотведение, м³/с: водопотребление без полива (СП 30.13330.2020, п. 5.13)."""
        return 0.0 if self.loss else self.flow["tot"].q_day


@dataclass
class Table:
    lines: list[Line] = field(default_factory=list)
    total: dict[str, FL.Flow] = field(default_factory=dict)
    zones: dict[Any, dict[str, FL.Flow]] = field(default_factory=dict)
    q_min: dict[str, float] = field(default_factory=dict)          # минимальный часовой
    kmin: list[list[float]] = field(default_factory=list)          # таблица, по которой он найден
    heat_t: float = 0.0            # Вт, средний час
    heat_hr: float = 0.0           # Вт, наибольший час

    @property
    def drain(self) -> float:
        return sum(a.drain for a in self.lines)


def table(d: Data, n: Norms) -> Table:
    """d — данные без пустот (gaps.complete)."""
    ref = {c["name"]: c for c in n.v("consumers")}
    al, b1, kmin = n.v("alpha"), n.v("alpha1"), n.v("kmin")
    hot = d["gvs"]["scheme"] != "none"

    def flows(rows: list[dict]) -> dict[str, FL.Flow]:
        out = {}
        for w, _ in WATERS:
            if not hot and w != "tot":
                out[w] = out["tot"] if w == "cold" else FL.Flow()
            else:
                out[w] = FL.calc([group(c, norm_of(c, ref), w) for c in rows], al, b1)
        return out
    t = Table(kmin=kmin)
    rows = d["consumers"]
    for c in rows:
        a = norm_of(c, ref)
        t.lines.append(Line(c.get("name") or c["type"], c["zone"], a.get("per", ""), c["u"], c["u"] if c.get("u_hr") is None else c["u_hr"], c["n"] or 0, a, flows([c])))
    t.total = flows(rows)
    if len(d["zones"]) > 1:
        t.zones = {z["n"]: flows([c for c in rows if c["zone"] == z["n"]]) for z in d["zones"]}
    t.q_min = {w: FL.min_hour(f, kmin)[0] for w, f in t.total.items()}
    if hot:
        dt = (d["gvs"]["t_hot"] or 65) - (5.0 if d["gvs"]["t_cold"] is None else d["gvs"]["t_cold"])
        loss = d["gvs"]["q_ht"] or 0.0
        h = t.total["hot"]
        t.heat_t, t.heat_hr = (1.16 * q / M3H * dt * 1000 + loss if q else 0.0 for q in (h.q_t, h.q_hr))
    return t


# ---------------------------------------------------------------- помощники ввода
def residents(flats: list[int], people: list[float] | None = None) -> int:
    """Жителей по числу квартир: 1-, 2-, 3-, 4-комнатные… По умолчанию в квартире на одного больше, чем комнат."""
    per = people or [k + 2 for k in range(len(flats))]
    return ceil(sum(a * b for a, b in zip(flats, per, strict=True)) - 1e-9)


SEATS = {"столовая, кафе": (2.0, 0.45), "столовая при предприятии, студенческая": (3.0, 0.45), "ресторан": (1.5, 0.55)}


def dishes(seats: float, m: float, hours: float, psi: float) -> tuple[int, int]:
    """(блюд в сутки, блюд в час): U_ч = 2,2·n·m, U_сут = U_ч·T·ψ — примечание к табл. А.2 СП 30.13330.2020."""
    h = 2.2 * seats * m
    return ceil(h * hours * psi - 1e-9), ceil(h - 1e-9)


# ---------------------------------------------------------------- таблицы для экрана и документов
FLOW_HEAD = ["Вода", "Сутки, м³", "Средний час, м³/ч", "Наиб. час, м³/ч", "Наим. час, м³/ч", "Секунда, л/с", "P", "NP", "α", "P ч", "NP ч", "α ч"]


def flow_rows(t: Table) -> list[list[str]]:
    out = []

    def row(name: str, f: FL.Flow, qmin: float | None) -> list[str]:
        return [name, fmt(f.q_day / M3D), fmt(f.q_t / M3H), fmt(f.q_hr / M3H), "" if qmin is None else fmt(qmin / M3H, 3), fmt(f.q_s / LS, 3), fmt(f.p, 4), fmt(f.np_, 3), fmt(f.alpha, 3), fmt(f.p_hr, 4), fmt(f.np_hr, 3), fmt(f.alpha_hr, 3)]
    for w, title in WATERS:
        if t.total[w].q_day or t.total[w].q_s:
            out.append(row(title, t.total[w], t.q_min[w] if w == "tot" else None))
    for z, fl in t.zones.items():
        out += [row(f"Зона {z}: {title.lower().split(',')[0]}", fl[w], None) for w, title in WATERS if fl[w].q_s]
    return out


BAL_HEAD = ["Потребитель", "Измеритель", "Кол.", "Норма, л/сут", "в т. ч. горячей", "Всего, м³/сут", "Холодной, м³/сут", "Горячей, м³/сут", "Водоотведение, м³/сут", "Безвозвратно, м³/сут"]


def balance_rows(t: Table) -> list[list[str]]:
    """Последняя строка — итог."""
    out = []
    for a in t.lines:
        q, h = a.flow["tot"].q_day, a.flow["hot"].q_day
        out.append([a.title, a.per, fmt(a.u, 0), fmt(a.norm["qu"], 1, True), fmt(a.norm["qu_h"], 1, True) if h else "—", *(fmt(v / M3D) if v else "—" for v in (q, q - h, h, a.drain, q - a.drain))])
    q, h, dr = t.total["tot"].q_day, t.total["hot"].q_day, t.drain
    return [*out, ["Итого", "", "", "", "", *(fmt(v / M3D) for v in (q, q - h, h, dr, q - dr))]]


def notes(t: Table) -> list[str]:
    out = ["Расход здания меньше суммы строк: приборы работают не одновременно, поэтому складываются вероятности, а не расходы.", "Нормы — средние за сутки, СП 30.13330.2020, прил. А, табл. А.2, для климатических районов I и II."]
    if any(a.norm.get("mode") for a in t.lines):
        out.append("Полив и пополнение бассейна учтены только в сутках: в час наибольшего водопотребления их не ведут.")
    if any(any(f.b1) for f in t.total.values()):
        out.append("При P > 0,1 и числе приборов до 200 коэффициент α взят по табл. Б.1.")
    if t.heat_hr:
        out.append(f"Теплота на ГВС: средний час {fmt(t.heat_t / 1000, 1)} кВт, наибольший {fmt(t.heat_hr / 1000, 1)} кВт (п. 5.12), с теплопотерями сети, если они заданы.")
    return out
