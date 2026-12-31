"""Какие допущения важны: каждое значение сдвигается, проект считается заново, смотрим, что стало с насосами и счётчиком."""
from __future__ import annotations

import copy
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from .project import Project
from .result import Result
from .schema import FIELDS, F
from .units import UNITS, fmt

STEP = 0.2                         # на сколько сдвигаем число
FEEL = 0.5                         # м: меньшее изменение напора насос не заметит


@dataclass
class Effect:
    key: str
    dh: float = 0.0                # на сколько сдвинулся напор насосов, м
    how: str = ""                  # при каком значении
    what: list[str] = field(default_factory=list)          # что ещё сменилось: состав насосов, счётчик

    @property
    def matters(self) -> bool:
        return self.dh >= FEEL or bool(self.what)


def shown(f: F, v: Any) -> str:
    if f.kind == "bool":
        return "да" if v else "нет"
    if f.kind == "choice":
        return dict(f.options).get(v, str(v))
    if f.kind in ("num", "int") and isinstance(v, (int, float)):
        u = next(iter(UNITS[f.unit]), "") if f.kind == "num" else ""
        return f"{fmt(v / UNITS[f.unit][u] if u else v, max(f.nd, 2) if f.kind == 'num' else 0, True)} {u}".strip()
    return str(v)


def tries(f: F, v: Any) -> list[Any]:
    """Чем заменить значение: число — на пятую часть в обе стороны, выбор — остальными вариантами."""
    if f.kind == "bool":
        return [not v]
    if f.kind == "choice":
        return [a for a, _ in f.options if a != v and a not in (None, "")][:3]
    if f.kind not in ("num", "int") or isinstance(v, bool) or not isinstance(v, (int, float)) or not v:
        return []
    if f.key.startswith("room."):                        # полный расчёт с новым планом: он дольше
        return [v * (1 + STEP)]
    d = max(abs(v) * STEP, 1 if f.kind == "int" else 0)
    out = [v + d, v - d]
    if f.kind == "int":
        out = [round(a) for a in out]
    return [a for a in out if (f.lo is None or a >= f.lo) and (f.hi is None or a <= f.hi)]


def plan(p: Project, r: Result) -> list[tuple[str, Any]]:
    """Все пробы: (поле, значение). Пустые и условные поля не трогаем."""
    out = []
    for k in p.assumed():
        f, (g, n) = FIELDS.get(k), k.split(".")
        if f and p.data[g][n] not in (None, "") and r.data and r.data[g][n] is not None:
            out += [(k, v) for v in tries(f, r.data[g][n])]
    return out


def compare(a: Result, b: Result) -> tuple[float, list[str]]:
    """Насколько другой подбор: сдвиг напора, м, и что сменилось."""
    if not a.ok or not b.ok:
        return 0.0, []
    x, y = {g.key: g for g in a.groups}, {g.key: g for g in b.groups}
    what = []
    if set(x) != set(y) or any((x[k].n_work, x[k].n_res) != (y[k].n_work, y[k].n_res) for k in x):
        what.append("состав насосов")
    m, n = (r.positions["meter"].chosen if "meter" in r.positions else None for r in (a, b))
    if (m and m.rec["model"]) != (n and n.rec["model"]):
        what.append("счётчик")
    return max((abs(x[k].h - y[k].h) for k in x.keys() & y.keys()), default=0.0), what


def decision(key: str) -> bool:
    return FIELDS[key].kind in ("choice", "bool") or key.startswith("ps.n_")


class Study:
    """Считает по одной пробе за вызов: окно успевает отвечать."""

    def __init__(self, p: Project, r: Result, run: Callable[[Project], Result], full: Callable[[Project], Result] | None = None):
        """run — быстрая проба, full — полный расчёт: размеры помещения сказываются только через новый план."""
        self.p, self.run, self.full, self.todo = p, run, full or run, plan(p, r)
        self.r, self.whole = run(p), r
        self.total, self.done = len(self.todo), 0
        self.effects = {k: Effect(k) for k in p.assumed()}

    def step(self) -> bool:
        """True — есть что считать дальше."""
        if self.todo:
            k, v = self.todo.pop(0)
            self.done += 1
            q = copy.copy(self.p)
            g, n = k.split(".")
            q.data = {**self.p.data, g: {**self.p.data[g], n: v}}
            dh, what = compare(self.whole, self.full(q)) if g == "room" else compare(self.r, self.run(q))
            e = self.effects[k]
            if (bool(what), dh) > (bool(e.what), e.dh):
                e.dh, e.what, e.how = dh, what, shown(FIELDS[k], v)
        return bool(self.todo)

    def important(self) -> tuple[list[Effect], list[Effect]]:
        """(числа, решения), сначала самые важные. Решение — выбор из вариантов: ставить ли резервуар, сколько насосов."""
        a = sorted((e for e in self.effects.values() if e.matters), key=lambda e: (-e.dh, e.key))
        return [e for e in a if not decision(e.key)], [e for e in a if decision(e.key)]


__all__ = ["Effect", "Study", "compare", "decision", "plan", "shown", "tries"]
