"""Потребители из буфера обмена: строки таблицы Excel → строки проекта. Название сопоставляется со справочником норм."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .units import parse

# обиходное слово → часть названия в справочнике
WORDS = [("квартир", "Жилой дом с ваннами длиной от 1500"), ("жил", "Жилой дом с ваннами длиной от 1500"), ("офис", "Административное здание"), ("администра", "Административное здание"), ("контор", "Административное здание"), ("продукт", "Магазин продовольственный"), ("продовольств", "Магазин продовольственный"),
         ("промтовар", "Магазин промтоварный"), ("магазин", "Магазин"), ("кафе", "блюда в зале"), ("столов", "блюда в зале"), ("ресторан", "блюда в зале"), ("садик", "Детский сад дневной, кухня на полуфабрикатах"), ("детский сад", "Детский сад дневной, кухня на полуфабрикатах"), ("доу", "Детский сад дневной, кухня на полуфабрикатах"),
         ("школ", "Школа с душами"), ("парикмахер", "Парикмахерская"), ("салон красоты", "Парикмахерская"), ("аптек", "Аптека, торговый зал"), ("поликлиник", "Поликлиника"), ("гостиниц", "Гостиница с душами во всех"), ("отел", "Гостиница с душами во всех"), ("общежит", "Общежитие с душами"), ("полив газон", "Полив зелёных"), ("газон", "Полив зелёных"), ("тротуар", "Полив тротуаров"),
         ("фитнес", "Спортзал с душем"), ("спортзал", "Спортзал с душем"), ("кинотеатр", "Кинотеатр"), ("клуб", "Клуб"), ("цех", "Цех прочий"), ("душев", "Душевая бытовых")]
HEAD = [("zone", ("зона",)), ("n", ("прибор", "n")), ("u_hr", ("час",)), ("u", ("кол", "жител", "чел", "u", "мест"))]


@dataclass
class Row:
    text: str                      # как в таблице пользователя
    type: str                      # что найдено в справочнике
    sure: bool
    u: float | None
    n: int | None = None
    u_hr: float | None = None
    zone: Any = None


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().replace("ё", "е")).strip()


def match(text: str, names: list[str]) -> tuple[str, bool]:
    """(потребитель справочника, уверенно ли)."""
    t = norm(text)
    hit = next((a for a in names if norm(a) == t), None)
    if hit:
        return hit, True
    for w, part in WORDS:
        if w in t:
            got = [a for a in names if norm(part) in norm(a)]
            if got:
                return got[0], len(got) == 1
    words = {w[:5] for w in re.findall(r"[а-я]{4,}", t)}
    best = max(names, key=lambda a: len(words & {w[:5] for w in re.findall(r"[а-я]{4,}", norm(a))}))
    k = len(words & {w[:5] for w in re.findall(r"[а-я]{4,}", norm(best))})
    return best, bool(words) and k == len(words)


def number(s: str) -> float | None:
    try:
        return parse(s) if s.strip() else None
    except ValueError:
        return None


def rows(text: str, names: list[str], zones: list[Any]) -> list[Row]:
    """Строки таблицы: первый текстовый столбец — название, числа — по заголовку, а без него — количество, затем приборы."""
    table = [[c.strip() for c in ln.split("\t")] for ln in text.replace("\r", "").split("\n") if ln.strip()]
    if not table:
        return []
    cols: dict[str, int] = {}
    first = table[0]
    if len(first) > 1 and all(number(c) is None for c in first[1:] if c) and any(first[1:]):
        for i, c in enumerate(first):
            for k, keys in HEAD:
                t = norm(c)
                if k not in cols and any(t == a if len(a) == 1 else a in t for a in keys):
                    cols[k] = i
                    break
        table = table[1:]
    out = []
    for r in table:
        name = next((c for i, c in enumerate(r) if c and number(c) is None and i not in cols.values()), "")
        if not name or norm(name).startswith(("итого", "всего")):
            continue
        val = {k: number(r[i]) for k, i in cols.items() if i < len(r)}
        if "u" not in cols:
            nums = [number(c) for i, c in enumerate(r) if c and i not in cols.values() and number(c) is not None]
            val["u"] = nums[0] if nums else None
            if "n" not in cols and len(nums) > 1:
                val["n"] = nums[1]
        kind, sure = match(name, names)
        z = val.get("zone")
        out.append(Row(name, kind, sure and val.get("u") is not None, val.get("u"), int(val["n"]) if val.get("n") else None, val.get("u_hr"), int(z) if z in zones else zones[0]))
    return out


def add(p: Any, items: list[Row]) -> None:
    """Дописать строки. Пустая строка, с которой начинается проект, заменяется."""
    d = p.data
    d["consumers"] = [c for c in d["consumers"] if c.get("u") or c.get("norm")]
    for a in items:
        c = {"type": a.type, "zone": a.zone, "u": a.u, "n": a.n}
        if a.u_hr:
            c["u_hr"] = a.u_hr
        if norm(a.text) != norm(a.type):
            c["name"] = a.text
        d["consumers"].append(c)
