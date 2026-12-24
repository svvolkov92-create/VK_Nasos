"""Расчётные расходы по СП 30.13330 (ТЗ 4.1): вероятностный метод, сутки, час, секунда, минимальный час."""
from __future__ import annotations

from dataclasses import dataclass

from .norms import extrapolate, interp
from .units import LS, M3H


@dataclass
class Group:
    """Потребители одного типа. Расходы — в единицах таблицы СП: л/сут, л/ч, л/с."""
    title: str
    u: float
    n: float
    qu: float
    qhr: float
    q0: float
    q0hr: float
    hours: float = 24.0


@dataclass
class Flow:
    """Расход одного вида воды, СИ (м³/с). p, np_, alpha — для отчёта."""
    q_s: float = 0.0
    q_hr: float = 0.0
    q_day: float = 0.0
    q_t: float = 0.0          # средний часовой
    q0: float = 0.0           # л/с
    q0hr: float = 0.0         # л/ч
    p: float = 0.0
    np_: float = 0.0
    alpha: float = 0.0
    p_hr: float = 0.0
    np_hr: float = 0.0
    alpha_hr: float = 0.0
    n: float = 0.0
    table_b1: bool = False    # по СП нужна таблица Б.1, взята Б.2 с запасом


def alpha(table: list[list[float]], np_: float) -> float:
    return extrapolate(table, np_)


def calc(groups: list[Group], table: list[list[float]]) -> Flow:
    groups = [g for g in groups if g.u > 0 and g.n > 0 and g.q0 > 0 and g.q0hr > 0]
    f = Flow()
    if not groups:
        return f
    f.n = sum(g.n for g in groups)
    nps = [g.qhr * g.u / (3600 * g.q0) for g in groups]                    # N·P каждой группы
    f.np_ = sum(nps)
    f.p = f.np_ / f.n
    f.q0 = sum(a * g.q0 for a, g in zip(nps, groups, strict=True)) / f.np_
    f.alpha = alpha(table, f.np_)
    f.q_s = 5 * f.q0 * f.alpha * LS
    nph = [3600 * a * g.q0 / g.q0hr for a, g in zip(nps, groups, strict=True)]
    f.np_hr = sum(nph)
    f.p_hr = f.np_hr / f.n
    f.q0hr = sum(a * g.q0hr for a, g in zip(nph, groups, strict=True)) / f.np_hr
    f.alpha_hr = alpha(table, f.np_hr)
    f.q_hr = 0.005 * f.q0hr * f.alpha_hr * M3H
    f.q_day = sum(g.qu * g.u for g in groups) / 1000 / 86400
    f.q_t = sum(g.qu * g.u / g.hours for g in groups) / 1000 * M3H
    f.table_b1 = f.n <= 200 and (f.p > 0.1 or f.p_hr > 0.1)
    return f


def min_hour(f: Flow, kmin: list[list[float]]) -> tuple[float, float, float]:
    """(q_hr,min, Kmax, Kmin) по п. 5.11 СП 30."""
    if f.q_t <= 0:
        return 0.0, 0.0, 0.0
    kmax = f.q_hr / f.q_t
    k = interp(kmin, max(kmax, 1.0))
    return f.q_t * k, kmax, k
