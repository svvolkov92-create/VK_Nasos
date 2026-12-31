"""Гидравлика труб (ТЗ 4.2): λ по материалу, потери, подбор диаметра."""
from __future__ import annotations

from dataclasses import dataclass
from math import exp, log10, pi

from .units import G


@dataclass(frozen=True)
class Pipe:
    mat: str
    dn: float
    d_out: float        # м
    wall: float         # м
    ke: float           # м
    method: str         # steel | old (сталь с учётом зарастания) | polymer
    pn: float           # бар
    title: str = ""
    doc: str = ""
    m1: float | None = None

    @property
    def d(self) -> float:
        return self.d_out - 2 * self.wall


def pipe_from(rec: dict) -> Pipe:
    return Pipe(rec["mat"], rec["dn"], rec["d"] / 1e3, rec["s"] / 1e3, rec["ke"] / 1e3, rec["method"], rec["pn"] or 0,
                rec["model"], rec.get("doc") or "", rec.get("m1"))


def aged(rec: dict) -> dict:
    """Та же труба, но послужившая: нержавеющая сталь и полимеры не зарастают."""
    return {**rec, "method": "old"} if rec["method"] == "steel" and "нержав" not in rec["mat"].lower() else rec


def viscosity(t: float) -> float:
    """Кинематическая вязкость воды, м²/с (формула Пуазейля)."""
    return 1.78e-6 / (1 + 0.0337 * t + 0.000221 * t * t)


def vapor_pressure(t: float) -> float:
    """Давление насыщенных паров воды, Па (формула Бака)."""
    return 611.21 * exp((18.678 - t / 234.5) * (t / (257.14 + t)))


def velocity(q: float, d: float) -> float:
    return 4 * q / (pi * d * d)


def friction(pipe: Pipe, q: float, t: float = 10.0) -> float:
    """Коэффициент λ. Сталь — формула Альтшуля, послужившая сталь — Шевелёв, полимеры — СП 40-102-2000."""
    v = velocity(q, pipe.d)
    if v <= 0:
        return 0.0
    re = v * pipe.d / viscosity(t)
    if re < 2300:
        return 64 / re
    if pipe.method == "polymer":
        lg = log10(3.7 * pipe.d / pipe.ke)
        b = min(1 + log10(re) / log10(500 * pipe.d / pipe.ke), 2.0)
        root = 0.5 * (b / 2 + 1.312 * (2 - b) * lg / (log10(re) - 1)) / lg
        return root * root
    if pipe.method == "old":                                 # СНиП 2.04.02-84*, прил. 10, табл. 1: неновые стальные, вода 10 °C
        return (0.0179 * (1 + 0.867 / v) ** 0.3 if v < 1.2 else 0.021) / pipe.d ** 0.3
    return 0.11 * (pipe.ke / pipe.d + 68 / re) ** 0.25


def loss(pipe: Pipe, q: float, length: float, zeta: float = 0.0, share: float = 0.0, t: float = 10.0) -> float:
    """Потери напора, м. Местные — суммой ζ и (или) долей share от линейных."""
    if q <= 0:
        return 0.0
    v = velocity(q, pipe.d)
    return (friction(pipe, q, t) * length / pipe.d * (1 + share) + zeta) * v * v / (2 * G)


METHOD = {"polymer": "СП 40-102-2000", "steel": "формула Альтшуля", "old": "формула Шевелёва, СНиП 2.04.02-84*, прил. 10"}


def choose(pipes: list[Pipe], q: float, v_max: float, dn_min: float = 0) -> Pipe | None:
    """Наименьший диаметр сортамента со скоростью не выше допустимой; None — сортамента не хватает."""
    for p in sorted(pipes, key=lambda x: x.d):
        if p.dn >= dn_min and velocity(q, p.d) <= v_max + 1e-9:
            return p
    return None
