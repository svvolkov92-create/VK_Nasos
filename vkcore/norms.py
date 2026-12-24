"""Справочник норм: числа, пункты и редакции лежат в data/norms.json, а не в коде."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .paths import data_dir


class Norms:
    def __init__(self, data: dict[str, dict]):
        self.data = data
        self.used: set[str] = set()

    @classmethod
    def load(cls, path: Path) -> Norms:
        """Нормы, появившиеся в новой версии, добавляются к своим; значения пользователя не меняются."""
        ship = json.loads((data_dir() / "norms.json").read_text(encoding="utf-8"))
        mine = {**ship, **json.loads(path.read_text(encoding="utf-8"))}
        rows, new = mine["consumers"]["value"], {a["name"]: a for a in ship["consumers"]["value"]}
        have = {a["name"] for a in rows}
        mine["consumers"]["value"] = [{**{k: v for k, v in new.get(a["name"], {}).items() if k in ("cat", "mode")}, **a} for a in rows] + [a for k, a in new.items() if k not in have]
        return cls(mine)

    def save(self, path: Path) -> None:
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    def v(self, key: str) -> Any:
        self.used.add(key)
        return self.data[key]["value"]

    def ref(self, key: str) -> str:
        """Ссылка для отчёта: документ, пункт."""
        d = self.data[key]
        return d["doc"] + (f", {d['clause']}" if d["clause"] not in ("", "—") else "")

    def unverified(self) -> list[str]:
        return sorted(k for k in self.used if not self.data[k].get("verified"))

    def snapshot(self) -> dict[str, Any]:
        """Копия использованных норм — хранится в проекте."""
        return {k: {"value": self.data[k]["value"], "ref": self.ref(k), "edition": self.data[k]["edition"]}
                for k in sorted(self.used)}


def interp(table: list[list[float]], x: float) -> float:
    """Линейная интерполяция по таблице [[x, y], …]; за краями — крайнее значение."""
    if x <= table[0][0]:
        return table[0][1]
    for (x0, y0), (x1, y1) in zip(table, table[1:], strict=False):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return table[-1][1]


def extrapolate(table: list[list[float]], x: float) -> float:
    """То же, но справа от таблицы — по наклону последнего отрезка (α при NP > 1000)."""
    (x0, y0), (x1, y1) = table[-2], table[-1]
    return y1 + (y1 - y0) / (x1 - x0) * (x - x1) if x > x1 else interp(table, x)


def jets_by_norm(table: list[dict], cls: str, floors: int, area: float | None, corridor: bool) -> int:
    """Число струй по табл. 7.1; 0 — не требуется или строки нет."""
    for t in table:
        if cls in t["cls"]:
            v = floors if t["by"] == "floors" else area
            if v is None:
                return 0
            for lo, hi, cond, a, b in t["rows"]:
                if lo <= v <= hi:
                    return b if cond == "corr" and corridor else a
    return 0
