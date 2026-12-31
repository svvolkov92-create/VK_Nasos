"""Наборы марок мастерской: какие серии ставим обычно. Лежат в папке базы, поэтому общие для всех, кто с ней работает."""
from __future__ import annotations

import json
import logging
import os
from collections import Counter
from dataclasses import replace
from pathlib import Path
from typing import Any

from . import select
from .project import Project
from .result import Result

log = logging.getLogger("vk")
FILE = "sets.json"
MAKERS = ("pref.pump", "pref.meter")


def load(folder: Path) -> dict[str, dict[str, Any]]:
    """Читается каждый раз заново: набор мог добавить сосед по сети."""
    try:
        d = json.loads((folder / FILE).read_text("utf-8"))
        return {str(k): v for k, v in d.items() if isinstance(v, dict) and isinstance(v.get("series"), dict)}
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError):
        log.exception("наборы марок не прочитаны: %s", folder / FILE)
        return {}


def save(folder: Path, sets: dict[str, dict[str, Any]]) -> None:
    tmp = folder / (FILE + ".tmp")
    tmp.write_text(json.dumps(sets, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, folder / FILE)


def take(p: Project, r: Result) -> dict[str, Any]:
    """Набор из объекта: у каждой группы изделий — её серии, частая первой, у насосов и счётчиков — изготовитель."""
    out: dict[str, Any] = {"series": {}}
    for f in select.families(r):
        n = Counter((e.maker or "", select.series_of(e.model)) for e in f.els if e.model)
        if n:
            out["series"][f.key] = [list(k) for k, _ in n.most_common()]
    for key in MAKERS:
        kind = key.split(".")[1]
        n = Counter(q.chosen.rec.get("maker") for q in r.positions.values() if q.kind == kind and q.key != "circ" and q.chosen)
        m = p.data["pref"][kind] or (n.most_common(1)[0][0] if len(n) == 1 else "")
        if m:
            out[key] = m
    return out


def put(p: Project, r: Result, items: Any, s: dict[str, Any]) -> tuple[int, list[str]]:
    """Поставить набор на весь объект: (сколько изделий получили марку, каким группам в наборе ничего не нашлось)."""
    n, blank = 0, []
    for f in select.families(r):
        left = f.els
        rows = items(f.els[0].kind) if f.els[0].kind else []
        for maker, name in s["series"].get(f.key, []):
            part = replace(f, els=left)
            if known(rows, maker, name):                                # вторая серия закрывает диаметры, которых нет в первой
                found = select.cover(part, maker, name, items)
                for e, rec in found:
                    p.elements.setdefault(e.key, {}).update(select.element_edit(e, rec))
                have = {e.key for e, _ in found}
                left = [e for e in left if e.key not in have]
            else:                                                       # марку вписали руками, в базе её нет
                select.put_own(p.elements, part, maker, name)
                left = []
            if not left:
                break
        n += len(f.els) - len(left)
        if left:
            blank.append(f.title)
    for key in MAKERS:
        if s.get(key) and p.data["pref"][key.split(".")[1]] != s[key]:
            p.set(key, s[key], "набор марок")
    return n, blank


def known(rows: list[dict[str, Any]], maker: str, name: str) -> bool:
    return any((a.get("maker") or "", select.series_of(a["model"])) == (maker, name) for a in rows)


__all__ = ["load", "put", "save", "take"]
