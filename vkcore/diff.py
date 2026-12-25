"""Чем отличаются два состояния проекта — словами. Для журнала правок и подсказок «отменить»."""
from __future__ import annotations

from typing import Any

from .excelio import shown
from .schema import CONS, FIELDS, ZONE
from .units import UNITS, fmt

PARTS = {"overrides": "ручная замена расчёта", "comments": "комментарий", "pipes": "трубы обвязки", "issues": "выпуск документов", "tasks": "задания смежникам", "variants": "сравнение вариантов", "remarks": "замечание на схеме", "fills": "пустое место документа"}


def _v(f: Any, v: Any) -> str:
    a = shown(f, v)
    if a is None:
        return "пусто"
    return f"{fmt(a, 3, True)} {next(iter(UNITS[f.unit]))}".strip() if isinstance(a, (int, float)) and f.kind == "num" else str(a)


def changes(a: dict, b: dict) -> list[str]:
    """a, b — Project.to_dict()."""
    out: list[str] = []
    da, db = a["data"], b["data"]
    for key, f in FIELDS.items():
        g, k = key.split(".")
        x, y = da.get(g, {}).get(k), db.get(g, {}).get(k)
        if x != y:
            out.append(f"{f.title}: {_v(f, x)} → {_v(f, y)}")
    for name, title, fs in (("zones", "Зона", ZONE), ("consumers", "Потребители, строка", CONS)):
        ra, rb = da.get(name, []), db.get(name, [])
        if len(ra) != len(rb):
            out.append(f"{'Зоны' if name == 'zones' else 'Потребители'}: было {len(ra)}, стало {len(rb)}")
            continue
        for i, (x, y) in enumerate(zip(ra, rb, strict=True)):
            n = y.get("n") if name == "zones" else i + 1
            out += [f"{title} {n}, {f.title.lower()}: {_v(f, x.get(f.key))} → {_v(f, y.get(f.key))}" for f in fs if x.get(f.key) != y.get(f.key)]
            if x.get("segments") != y.get("segments"):
                out.append(f"{title} {n}: участки сети")
            if x.get("norm") != y.get("norm"):
                out.append(f"{title} {n}: свои нормы расхода")
    sa, sb = a.get("selection", {}), b.get("selection", {})
    for k in dict.fromkeys([*sa, *sb]):
        x, y = sa.get(k, {}).get("model"), sb.get(k, {}).get("model")
        if x != y:
            out.append(f"Подбор: {x or 'выбор программы'} → {y or 'выбор программы'}")
    ea, eb = a.get("elements", {}), b.get("elements", {})
    names: dict[str, int] = {}
    for k in dict.fromkeys([*ea, *eb]):
        x, y = ea.get(k, {}), eb.get(k, {})
        if x != y:
            t = str(y.get("title") or x.get("title") or k)
            what = "убран" if y.get("removed") and not x.get("removed") else "возвращён" if x.get("removed") and not y.get("removed") else f"марка {y['model']}" if y.get("model") and y.get("model") != x.get("model") else "правка"
            names[f"{t}: {what}"] = names.get(f"{t}: {what}", 0) + 1
    out += [t + (f" ×{n}" if n > 1 else "") for t, n in names.items()]
    na, nb = len(a.get("added", [])), len(b.get("added", []))
    if na != nb:
        out.append("Добавлен элемент" if nb > na else "Убран добавленный элемент")
    if a.get("shifts", {}) != b.get("shifts", {}):
        out.append("Сдвиг на схеме" if len(b.get("shifts", {})) >= len(a.get("shifts", {})) else "Возврат на место")
    out += [t[0].upper() + t[1:] for k, t in PARTS.items() if a.get(k) != b.get(k)]
    if not out and a.get("meta") != b.get("meta"):
        out.append("Статус или источник значения")
    return out
