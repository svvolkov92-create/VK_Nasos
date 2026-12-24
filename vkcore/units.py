"""Единицы. Внутри — СИ: расход м³/с, напор м вод. ст., давление Па, длина м, мощность Вт."""
from __future__ import annotations

import ast
import operator
import re

G = 9.80665
RHO = 1000.0
LS = 1e-3                      # л/с → м³/с
M3H = 1 / 3600.0               # м³/ч → м³/с
M_PER_MPA = 1e6 / (RHO * G)    # 101,97 м вод. ст. в 1 МПа

# единица на экране → множитель к СИ
UNITS: dict[str, dict[str, float]] = {
    "head": {"м": 1.0, "МПа": M_PER_MPA, "бар": M_PER_MPA / 10},
    "flow_s": {"л/с": LS, "м³/ч": M3H},
    "flow_h": {"м³/ч": M3H, "л/с": LS},
    "flow_d": {"м³/сут": 1 / 86400.0},
    "len": {"м": 1.0},
    "mm": {"мм": 1e-3},
    "power": {"кВт": 1e3},
    "volume_l": {"л": 1e-3},
    "volume": {"м³": 1.0},
    "area": {"м²": 1.0},
    "temp": {"°C": 1.0},
    "percent": {"%": 1e-2},
    "time_h": {"ч": 3600.0},
    "num": {"": 1.0},
}


def fmt(x: float | None, nd: int = 2, strip: bool = False) -> str:
    """Число для вывода: запятая, фиксированное число знаков. Округление — только здесь."""
    if x is None:
        return "—"
    s = f"{x:.{nd}f}"
    if float(s) == 0:
        s = s.lstrip("-")
    if strip and "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def sig(x: float, n: int = 3) -> str:
    """Число с n значащими цифрами — для подстановок в формулы."""
    if x == 0:
        return "0"
    from math import floor, log10
    nd = max(0, n - 1 - floor(log10(abs(x))))
    return fmt(x, min(nd, 8), strip=True)


def elev(z: float | None) -> str:
    """Отметка: +0,000 / −2,500."""
    if z is None:
        return "—"
    s = f"{abs(z):.3f}".replace(".", ",")
    return s if abs(z) < 5e-4 else ("+" if z > 0 else "−") + s


OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.USub: operator.neg, ast.UAdd: operator.pos}


def parse(text: str, fam: dict[str, float] | None = None, unit: str | None = None) -> float:
    """Число или арифметика из строки пользователя: «0,25», «2×180+40». Если задано семейство единиц fam,
    к числу можно приписать единицу: «6 бар» при единице поля unit = «м» даст 61,2."""
    t = text.strip().replace("\u00a0", " ").replace("−", "-").replace("–", "-").replace(",", ".")
    t = re.sub(r"(?<=\d)\s+(?=\d)", "", t)
    t = re.sub(r"(?<=[\d)\s])[×хx·](?=[\d(\s])", "*", t)
    if fam and unit in fam:
        for u in sorted(filter(None, fam), key=len, reverse=True):
            t = re.sub(r"(\d[\d.]*)\s*" + re.escape(u) + r"(?![\w/])", lambda m, u=u: f"({m[1]}*{fam[u] / fam[unit]!r})", t, flags=re.I)

    def ev(n: ast.expr) -> float:
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return float(n.value)
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.left), ev(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.operand))
        raise ValueError(f"«{text}» — не число")
    try:
        v = ev(ast.parse(re.sub(r"(?<![\d.])0+(?=\d)", "", t), mode="eval").body)
    except (SyntaxError, ZeroDivisionError, OverflowError, RecursionError, MemoryError) as e:
        raise ValueError(f"«{text}» — не число") from e
    if v != v or v in (float("inf"), float("-inf")):
        raise ValueError(f"«{text}» — не число")
    return v


def ranges(ns: list[int]) -> str:
    """1, 2, 3, 5 → «1–3, 5»."""
    out: list[list[int]] = []
    for n in sorted(set(ns)):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}–{b}" for a, b in out)
