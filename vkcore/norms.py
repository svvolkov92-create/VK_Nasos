"""Справочник норм: числа, пункты и редакции лежат в data/norms.json, а не в коде."""
from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from .paths import data_dir


def stamp(rec: dict[str, Any]) -> str:
    """Отпечаток записи поставки без того, что пользователь меняет, не меняя сути: отметка «проверено», включено ли правило."""
    return hashlib.sha256(json.dumps({k: v for k, v in rec.items() if k not in ("verified", "enabled", "cat", "mode")}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


@lru_cache(maxsize=1)
def superseded() -> dict[str, Any]:
    """Отпечатки норм и правил прежних поставок. Совпала запись — пользователь её не менял, можно ставить исправленную."""
    return json.loads((data_dir() / "superseded.json").read_text(encoding="utf-8"))


class Norms:
    def __init__(self, data: dict[str, dict]):
        self.data = data
        self.used: set[str] = set()

    @classmethod
    def load(cls, path: Path) -> Norms:
        """Нормы, появившиеся в новой версии, добавляются к своим, исправленные — заменяются; значения пользователя не меняются."""
        ship = json.loads((data_dir() / "norms.json").read_text(encoding="utf-8"))
        old = superseded()
        mine = {**ship, **{k: v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if k not in ship or stamp(v) not in old["norms"].get(k, [])}}
        rows, new = mine["consumers"]["value"], {a["name"]: a for a in ship["consumers"]["value"]}
        if any(stamp(a) in old["rows"] and a["name"] in new for a in rows):                # справочник потребителей: исправлены отдельные строки
            rows = [new[a["name"]] if stamp(a) in old["rows"] and a["name"] in new else a for a in rows]
            mine["consumers"]["verified"] = False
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


def jets_by_norm(table: list[dict], cls: str, floors: int, area: float | None, corridor: bool, height: float | None = None, seats: int | None = None) -> int:
    """Число струй по табл. 7.1; 0 — не требуется или строки нет. По этажам и по высоте берётся большее."""
    out = 0
    for t in table:
        if cls not in t["cls"]:
            continue
        v = {"floors": floors, "area": area, "seats": seats or 0}[t["by"]]
        pick = [b if cond == "corr" and corridor else a for lo, hi, cond, a, b in t["rows"] if v is not None and lo <= v <= hi][:1]
        if height and t.get("h"):
            pick += [b if cond == "corr" and corridor else a for (lo, hi), (_, _, cond, a, b) in zip(t["h"], t["rows"], strict=True) if lo <= height <= hi][:1]
        out = max([out, *pick])
    return out


def fire_height(bld: dict[str, Any]) -> float:
    """Пожарно-техническая высота; если не задана — низ окна верхнего этажа по числу этажей."""
    return bld["height"] or (bld["floors"] - 1) * bld["floor_h"] + 1.5


def jet_height(table: list[list[float]], cls: str, height: float) -> float:
    """Наименьшая высота компактной струи для здания."""
    row = next((a for a in table if height <= a[0]), table[-1])
    return row[1] if cls in ("Ф1.3", "Ф1.4") else row[2]
