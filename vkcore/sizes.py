"""Габариты насосов и арматуры для компоновки помещения: каталог → данные поставки → типовое по DN."""
from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from statistics import median
from typing import Any

from .insert import FLANGE
from .paths import data_dir

# типовая строительная длина, м: наклон на 1 м DN и постоянная — для арматуры, которой нет в базе
TYPICAL = {"valve": (1.0, 0.09), "check": (0.9, 0.05), "filter": (2.6, 0.13), "flex": (0.4, 0.1), "meter": (2.0, 0.12), "prv": (2.6, 0.13), "evalve": (0.35, 0.03), "kip": (1.0, 0.2)}


@dataclass
class Gab:
    """Насос, м: длина между фланцами, ширина поперёк трубы, высота, ось патрубков и низ двигателя от основания, диаметр двигателя."""
    l: float                                      # noqa: E741
    w: float
    h: float
    axis: float
    motor: float
    d: float
    source: str = ""
    exact: bool = False


@lru_cache(maxsize=1)
def shipped() -> dict[str, Any]:
    return json.loads((data_dir() / "sizes.json").read_text(encoding="utf-8"))


def numbers(size: str | None) -> dict[str, float]:
    """«D=200, H=311 мм» → {"D": 0.2, "H": 0.311}."""
    return {k.upper(): float(v.replace(",", ".")) / 1000 for k, v in re.findall(r"([A-Za-z])\s*=\s*(\d+(?:[.,]\d+)?)", size or "")}


def pump(rec: dict[str, Any], dn: float, kw: float | None) -> Gab:
    """Свои размеры в базе (L, B, H) главнее данных поставки; нет ни тех ни других — допущение по мощности."""
    own, ship = numbers(rec.get("size")), shipped()
    row = ship["pumps"].get(rec.get("model", ""))
    if {"L", "B", "H"} <= own.keys():
        h = own["H"]
        return Gab(own["L"], own["B"], h, own.get("A", min(0.1, h / 3)), h * 0.55, own["B"] * 0.8, "размеры из базы оборудования", True)
    if row:
        a = [v / 1000 for v in row[:6]]
        return Gab(*a, ship["sources"][row[6]], not row[7])
    n = kw or 1.5
    h = 0.55 + min(0.1 * n, 1.0)
    return Gab(0.24 + dn / 500, 0.24 + min(0.012 * n, 0.3), h, 0.06 + dn / 2000, h * 0.55, 0.18 + min(0.01 * n, 0.22), "размеров нет в базе: приняты по мощности")


def tank(rec: dict[str, Any], v: float) -> tuple[float, float, bool]:
    """Диаметр и высота бака, м; v — объём, м³."""
    s = numbers(rec.get("size"))
    if {"D", "H"} <= s.keys():
        return s["D"], s["H"], True
    d = max(0.2, round((4 * max(v, 0.008) / (3.1416 * 1.6)) ** (1 / 3), 2))
    return d, round(1.8 * d, 2), False


def flange(dn: float | None) -> float:
    """Наружный диаметр фланца, м."""
    return FLANGE[min(FLANGE, key=lambda a: abs(a - (dn or 50)))][0] / 1000


def lengths(items: Callable[[str], list[dict[str, Any]]]) -> Callable[[Any], float]:
    """Строительная длина элемента схемы: выбранная марка → средняя по базе для этого DN → типовая."""
    by_model: dict[str, dict[str, float]] = {}
    by_dn: dict[tuple[str, float], float] = {}

    def table(kind: str) -> None:
        by_model[kind] = {}
        same: dict[float, list[float]] = {}
        for a in items(kind):
            n = numbers(a.get("size")).get("L")
            if n:
                by_model[kind][a["model"]] = n
                same.setdefault(a.get("dn") or 0, []).append(n)
        for dn, ls in same.items():
            by_dn[kind, dn] = median(ls)

    def of(e: Any) -> float:
        kind = e.kind if e.kind in TYPICAL else "valve"
        if kind not in by_model:
            table(kind)
        dn = e.dn or 50
        k, c = TYPICAL[kind]
        return by_model[kind].get(e.model) or by_dn.get((kind, dn)) or (0.05 if kind == "valve" and e.block.startswith("ZATVOR") else c + k * dn / 1000)
    return of
