"""Замечания на схеме: метка держится за элемент или за место узла и переживает перекладку листа."""
from __future__ import annotations

from datetime import datetime
from typing import Any

STATE = {"open": "открыто", "answered": "ответ дан", "closed": "закрыто"}


def add(p: Any, s: Any, text: str, who: str, key: str = "", at: tuple[float, float] | None = None) -> dict[str, Any]:
    """key — элемент; at — точка схемы, если щёлкнули мимо элементов: запоминается место внутри узла."""
    n = max([a["n"] for a in p.remarks], default=0) + 1
    rec: dict[str, Any] = {"n": n, "text": text.strip(), "who": who, "date": f"{datetime.now():%d.%m.%Y}", "state": "open", "answer": "", "key": key, "mod": "", "dx": 0.0, "dy": 0.0}
    if not key and at:
        near = min(s.mods, key=lambda m: max(m.rect[0] - at[0], at[0] - m.rect[2], 0) + max(m.rect[1] - at[1], at[1] - m.rect[3], 0))
        rec.update(mod=near.key, dx=round(at[0] - near.rect[0], 1), dy=round(at[1] - near.rect[1], 1))
    p.remarks.append(rec)
    return rec


def point(s: Any, a: dict[str, Any]) -> tuple[float, float] | None:
    """Где метка сейчас; None — элемента или узла на схеме больше нет."""
    if a["key"]:
        e = s.el(a["key"])
        if e is None:
            return None
        x0, _, x1, y1 = e.rect()
        return (x0 + x1) / 2, y1 + 3.2
    m = next((m for m in s.mods if m.key == a["mod"]), None)
    return (m.rect[0] + a["dx"], m.rect[1] + a["dy"]) if m else None


def where(s: Any, a: dict[str, Any]) -> str:
    if a["key"]:
        e = s.el(a["key"]) if s else None
        return f"поз. {e.pos}. {e.name}" if e else "элемента на схеме больше нет"
    m = next((m for m in s.mods if m.key == a["mod"]), None) if s else None
    return m.title if m else "узла на схеме больше нет"


def move(a: dict[str, Any], state: str, answer: str | None = None) -> None:
    a["state"] = state
    if answer is not None:
        a["answer"] = answer.strip()
