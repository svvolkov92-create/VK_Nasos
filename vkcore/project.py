"""Файл проекта: открытый JSON с номером версии. Значения — в СИ; у каждого поля есть источник и статус."""
from __future__ import annotations

import copy
import hashlib
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from . import FILE_FORMAT, FILE_VERSION, VERSION
from .schema import FIELDS, active, new_data, new_zone

SET, ASSUMED = "задано", "допущение"


def release(s: Any) -> tuple[int, ...]:
    """«0.12.0» → (0, 12, 0); номера нет — самая старая."""
    return tuple(int(a) for a in str(s or "0").split(".") if a.isdigit())


class ProjectError(ValueError):
    pass


class Project:
    def __init__(self) -> None:
        self.data = new_data()
        self.meta: dict[str, dict[str, str]] = {k: {"status": ASSUMED, "source": ""} for k, f in FIELDS.items()
                                                if f.default not in (None, "") and f.kind != "bool" and k.split(".")[0] not in ("obj", "pref") and k != "cons.mode"}
        self.over: dict[str, float] = {}             # ручная замена рассчитанных значений (СИ)
        self.selection: dict[str, dict] = {}         # выбранное оборудование: копия записи базы
        self.elements: dict[str, dict] = {}          # правки состава схемы: {ключ: {removed, model, maker, mass, note}}
        self.added: list[dict] = []                  # добавленные элементы: {key, chain, after, block, name}
        self.comments: dict[str, str] = {}           # комментарии инженера к предупреждениям
        self.shifts: dict[str, list[float]] = {}     # сдвиги, сделанные мышью: {что: [dx, dy] в мм листа}
        self.pipes: list[dict] = []                  # длины труб обвязки для спецификации
        self.issues: list[dict] = []                 # выпуски документов
        self.tasks: dict[str, dict] = {}             # последние редакции заданий смежникам
        self.norms: dict[str, Any] = {}              # копия использованных норм
        self.variants: list[dict] = []               # сравнения вариантов: что рассматривали, что выбрали и почему
        self.remarks: list[dict] = []                # замечания на схеме
        self.fills: dict[str, str] = {}              # пустые места документов, заполненные вручную: {документ|строка: значение}
        self.layout: dict[str, Any] = {}             # компоновка помещения: {"units": {ключ: место, поворот, размеры}, "ports": вводы и выводы, "door": дверь}
        self.papers: dict[str, Any] = {}             # документы изготовителей: {"done": решённые расхождения}
        self.summary: dict[str, str] = {}            # состояние для списка объектов: objects.summary()
        self.path: Path | None = None

    # --------------------------------------------------------------- поля
    def set(self, key: str, value: Any, source: str | None = None, status: str = SET) -> None:
        g, k = key.split(".")
        self.data[g][k] = value
        m = self.meta.setdefault(key, {"status": status, "source": ""})
        m["status"] = status if value not in (None, "") else ""
        if source is not None:
            m["source"] = source

    def on(self, data: dict) -> Project:
        """Тот же проект с данными без пустот: правки, выпуски и сдвиги — общие."""
        p = copy.copy(self)
        p.data = data or self.data
        return p

    def status(self, key: str) -> str:
        return self.meta.get(key, {}).get("status", "")

    def assumed(self, groups: set[str] | None = None) -> list[str]:
        """Поля с отметкой «допущение»: всего проекта или этих групп."""
        return [k for k, m in self.meta.items() if m.get("status") == ASSUMED and k in FIELDS and (groups is None or k.split(".")[0] in groups)
                and active(FIELDS[k], self.data) and self.data[k.split(".")[0]][k.split(".")[1]] not in (None, "")]

    def confirm(self, keys: list[str]) -> None:
        for k in keys:
            self.meta[k]["status"] = SET

    def input_hash(self) -> str:
        """Отпечаток всего, что влияет на документы: по нему выпуск помечается устаревшим."""
        data = self.data if self.data["pref"].get("aged") else {**self.data, "pref": {k: v for k, v in self.data["pref"].items() if k != "aged"}}      # выпуски до 0.16 не устаревают из-за нового поля
        keep = (data, self.meta, self.over, {k: v.get("model") for k, v in self.selection.items()}, self.elements,
                self.added, self.comments, self.pipes, *([self.shifts] if self.shifts else []), *([self.variants] if self.variants else []), *([self.fills] if self.fills else []), *([self.layout] if self.layout and (self.data["room"].get("sheet") or self.data["room"].get("l") and self.data["room"].get("w")) else []))
        raw = json.dumps(keep, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(raw.encode()).hexdigest()[:16]

    def as_new_base(self) -> Project:
        """Копия как основа нового объекта: без шифра, ТУ, выпусков и комментариев."""
        p = Project.from_dict(self.to_dict())
        for k in ("obj.code", "obj.name", "obj.address", "tu.number", "tu.date"):
            p.set(k, None)
        p.comments, p.issues, p.tasks, p.path, p.variants, p.remarks, p.fills, p.summary, p.layout, p.papers = {}, [], {}, None, [], [], {}, {}, {}, {}
        return p

    # --------------------------------------------------------------- файл
    def to_dict(self) -> dict:
        return {"format": FILE_FORMAT, "version": FILE_VERSION, "program": VERSION, "saved": datetime.now().isoformat(timespec="seconds"),
                "data": copy.deepcopy(self.data), "meta": copy.deepcopy(self.meta), "overrides": dict(self.over),
                "selection": copy.deepcopy(self.selection), "elements": copy.deepcopy(self.elements), "added": copy.deepcopy(self.added), "shifts": copy.deepcopy(self.shifts),
                "comments": dict(self.comments), "pipes": copy.deepcopy(self.pipes), "issues": copy.deepcopy(self.issues),
                "tasks": copy.deepcopy(self.tasks), "norms": copy.deepcopy(self.norms), "variants": copy.deepcopy(self.variants), "remarks": copy.deepcopy(self.remarks), "fills": dict(self.fills), "layout": copy.deepcopy(self.layout), "papers": copy.deepcopy(self.papers), "summary": dict(self.summary)}

    @classmethod
    def from_dict(cls, raw: dict) -> Project:
        if not isinstance(raw, dict) or raw.get("format") != FILE_FORMAT:
            raise ProjectError("это не проект ВК-Конструктора")
        if raw.get("version", 0) > FILE_VERSION:
            raise ProjectError(f"проект сохранён в более новой программе ({raw.get('program', '?')}). Обновите ВК-Конструктор")
        p = cls()
        for g, vals in raw.get("data", {}).items():      # новых полей в старом файле нет — остаются значения по умолчанию
            if isinstance(vals, dict):
                p.data.setdefault(g, {}).update(copy.deepcopy(vals))
        p.data["zones"] = [{**new_zone(), **copy.deepcopy(z)} for z in raw.get("data", {}).get("zones", [])]
        p.data["consumers"] = copy.deepcopy(raw.get("data", {}).get("consumers", []))
        p.meta.update(copy.deepcopy(raw.get("meta", {})))
        for key, was in (("fire.jet_h", 6.0), ("fire.q_jet", 0.0026), ("ps.h_int", 2.0)):      # прежние значения по умолчанию; теперь пусто — «по норме» или «по плану помещения»
            g, k = key.split(".")
            if p.meta.get(key, {}).get("status") == ASSUMED and p.data[g].get(k) == was:
                p.data[g][k] = None
                del p.meta[key]
        p.over = dict(raw.get("overrides", {}))
        if release(raw.get("program")) < (0, 13):              # до 0.13 схема строилась рядами вниз, обводных линий вокруг насосов по умолчанию не было
            raw = {**raw, "shifts": {k: v for k, v in raw.get("shifts", {}).items() if k.startswith("s:")}}
            p.data["ps"]["bypass"] = True
        for attr in ("selection", "elements", "added", "shifts", "comments", "pipes", "issues", "tasks", "norms", "variants", "remarks", "fills", "layout", "papers", "summary"):
            setattr(p, attr, copy.deepcopy(raw.get(attr, getattr(p, attr))))
        return p

    def save(self, path: Path) -> None:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)

    @classmethod
    def load(cls, path: Path) -> Project:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise ProjectError(f"файл повреждён или это не проект: {e}") from e
        p = cls.from_dict(raw)
        p.path = path
        return p


def today() -> str:
    return date.today().strftime("%d.%m.%Y")
