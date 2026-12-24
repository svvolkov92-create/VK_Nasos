"""Насосы (ТЗ 4.5, 4.6, 4.9): кривая, параллельная работа, рабочая точка, регулирование, кавитация, бак."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .units import RHO, G

Curve = list[list[float]]        # [[Q м³/с, H м], …] одного насоса
STEPS = 40                       # делений отрезка пополам: точность 1e-12 от его длины


def at(curve: Curve, q: float) -> float | None:
    """Значение кривой: слева от первой точки — первое значение, справа от последней — None."""
    if q <= curve[0][0]:
        return curve[0][1]
    for (q0, h0), (q1, h1) in zip(curve, curve[1:], strict=False):
        if q <= q1 + 1e-12:
            return h0 + (h1 - h0) * (q - q0) / (q1 - q0)
    return None


def shutoff(curve: Curve) -> float:
    """Напор при нулевой подаче: по первым точкам параболой H = H0 − c·Q², не ниже наибольшего в каталоге."""
    top = max(h for _, h in curve)
    if curve[0][0] <= 0 or len(curve) < 2:
        return top
    (q0, h0), (q1, h1) = curve[0], curve[1]
    return max(top, h0 + max(h0 - h1, 0.0) * q0 * q0 / (q1 * q1 - q0 * q0))


@dataclass
class System:
    """Характеристика сети H = h_st + k·q²."""
    h_st: float
    k: float

    def h(self, q: float) -> float:
        return self.h_st + self.k * q * q


def _bisect(fn: Callable[[float], float], a: float, b: float) -> float:
    fa = fn(a)
    for _ in range(STEPS):
        m = (a + b) / 2
        fm = fn(m)
        if (fm > 0) == (fa > 0):
            a, fa = m, fm
        else:
            b = m
    return (a + b) / 2


def working_point(curve: Curve, n: int, sys: System) -> tuple[float, float] | None:
    """Пересечение суммарной кривой n насосов с сетью; None — кривая обрывается раньше (нужна дросселировка или ЧРП)."""
    qmax = curve[-1][0] * n

    def diff(q: float) -> float:
        h = at(curve, q / n)
        assert h is not None
        return h - sys.h(q)
    if diff(0.0) <= 0 or diff(qmax) > 0:
        return None
    q = _bisect(diff, 0.0, qmax)
    return q, sys.h(q)


def speed(curve: Curve, n: int, q: float, h: float) -> float | None:
    """Доля номинальных оборотов, при которой n насосов дают точку (q, h): q ~ n, H ~ n²."""
    def ok(s: float) -> float | None:
        v = at(curve, q / n / s)
        return None if v is None else v * s * s - h
    top = ok(1.0)
    if top is None or top < -1e-9:
        return None
    lo, hi = 0.3, 1.0
    for _ in range(STEPS):
        m = (lo + hi) / 2
        v = ok(m)
        lo, hi = (lo, m) if v is not None and v > 0 else (m, hi)
    return hi


def shaft_power(q: float, h: float, eta: float) -> float:
    """Мощность на валу, Вт."""
    return RHO * G * q * h / eta


def npsh_available(p_atm: float, h_in: float, p_vap: float, v: float) -> float:
    """h_in — избыточный напор на входе в насос, м."""
    return (p_atm - p_vap) / (RHO * G) + h_in + v * v / (2 * G)


def tank_volume(q_pump: float, starts: float, a: float, b: float) -> tuple[float, float]:
    """(регулирующий объём W, полный объём V), м³. q_pump — подача одного насоса, м³/с."""
    w = q_pump * 3600 / (4 * starts)
    return w, w * b / (1 - a)
