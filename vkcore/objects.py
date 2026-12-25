"""Список объектов: что за проект, в каком он состоянии. Читается из файлов проектов без расчёта."""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from .project import Project, ProjectError
from .result import ERROR, Result


@dataclass
class Card:
    path: Path
    code: str
    name: str
    address: str
    stage: str
    state: str                     # ok | warn | err | "" — неизвестно
    left: str
    issue: str
    changed: datetime

    def text(self) -> str:
        return f"{self.code} {self.name} {self.address} {self.path.stem}".lower().replace("ё", "е")


def summary(p: Project, r: Result) -> dict[str, Any]:
    """Состояние объекта: пишется в файл при сохранении, чтобы список открывался без расчёта."""
    e, w = len(r.missing) or r.count(ERROR), len(r.open_warnings(p.comments))
    rem = sum(1 for a in p.remarks if a["state"] != "closed")
    if r.missing:
        return {"state": "err", "left": "не хватает: " + r.missing[0].title.lower() + (f" и ещё {e - 1}" if e > 1 else "")}
    if e:
        return {"state": "err", "left": f"ошибок: {e}"}
    t = [f"вопросов: {w}"] * bool(w) + [f"замечаний: {rem}"] * bool(rem)
    return {"state": "warn" if t else "ok", "left": ", ".join(t) or "готов"}


def read(path: Path) -> Card | None:
    """None — файл не прочитан или это не проект."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        p = Project.from_dict(raw)
        when = datetime.fromtimestamp(path.stat().st_mtime)
    except (OSError, ValueError, ProjectError, KeyError, TypeError, AttributeError):
        return None
    o, s = p.data["obj"], raw.get("summary") or {}
    issue = ""
    if p.issues:
        a = p.issues[-1]
        issue = f"№ {a['n']} от {a['date']}" + ("" if a["hash"] == p.input_hash() else ", устарел")
    return Card(path, o["code"] or "", o["name"] or "", o["address"] or "", o["stage"] or "", s.get("state", ""), s.get("left", "откройте, чтобы увидеть"), issue, when)


def scan(paths: list[Path]) -> list[Card]:
    out = [c for c in (read(p) for p in dict.fromkeys(paths)) if c]
    return sorted(out, key=lambda c: c.changed, reverse=True)


def folder(d: Path, limit: int = 500) -> list[Path]:
    """Проекты папки и её подпапок. limit — чтобы случайно выбранный диск не читался весь."""
    out = []
    try:
        for f in d.rglob("*.vkproj"):
            out.append(f)
            if len(out) >= limit:
                break
    except OSError:
        pass
    return out
