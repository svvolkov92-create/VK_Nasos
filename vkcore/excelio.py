"""Шаблон Excel исходных данных: те же поля, что в форме. Импорт сообщает номер строки с ошибкой (ТЗ, раздел 3)."""
from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from .norms import Norms
from .project import Project
from .schema import CONS, FIELDS, GROUPS, ZONE, F, get, new_zone
from .units import UNITS, parse

HEAD = ["Группа", "Поле", "Значение", "Единица", "Источник", "Обязательное", "Допустимые значения", "Ключ"]


def shown(f: F, v: Any) -> Any:
    if v in (None, ""):
        return None
    if f.kind == "bool":
        return "да" if v else "нет"
    if f.kind == "choice":
        return next((t for o, t in f.options if o == v), v)
    if f.kind == "num":
        return round(v / next(iter(UNITS[f.unit].values())), 6)
    return v


def read(f: F, v: Any, unit: str | None = None) -> Any:
    """Значение ячейки → СИ. ValueError с понятным текстом."""
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        v = v.strftime("%d.%m.%Y")
    s = str(v).strip()
    if f.kind in ("text", "date"):
        return s[:-2] if f.kind == "text" and isinstance(v, float) and s.endswith(".0") else s
    if f.kind == "bool":
        if s.lower() in ("да", "1", "true", "+"):
            return True
        if s.lower() in ("нет", "0", "false", "-"):
            return False
        raise ValueError(f"«{s}»: нужно «да» или «нет»")
    if f.kind == "choice":
        s2 = s[:-2] if s.endswith(".0") else s
        for o, t in f.options:
            if s2.lower() in (str(t).lower(), str(o).lower()):
                return o
        raise ValueError(f"«{s}» нет в списке: {', '.join(t for _, t in f.options)}")
    try:
        x = parse(s)
    except ValueError:
        raise ValueError(f"«{s}» — не число") from None
    if f.kind == "int":
        if x != int(x):
            raise ValueError(f"«{s}» — нужно целое число")
        return int(x)
    fam = UNITS[f.unit]
    u = (unit or "").strip() or next(iter(fam))
    if u not in fam:
        raise ValueError(f"единица «{u}» не подходит: {', '.join(k or 'без единицы' for k in fam)}")
    return x * fam[u]


def export(path: Path, p: Project | None = None) -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    p = p or Project()
    wb = Workbook()
    ws = wb.active
    ws.title = "Данные"
    ws.append(HEAD)
    for g in GROUPS:
        for f in g.fields:
            unit = next(iter(UNITS[f.unit])) if f.kind == "num" else ""
            opts = "; ".join(t for _, t in f.options) if f.kind == "choice" else "да; нет" if f.kind == "bool" else ", ".join(UNITS[f.unit]) if f.kind == "num" and len(UNITS[f.unit]) > 1 else ""
            ws.append([g.title, f.title, shown(f, get(p.data, f.key)), unit, p.meta.get(f.key, {}).get("source", ""), "да" if f.required else "", opts, f.key])
    for name, fs, rows in (("Зоны", ZONE, p.data["zones"]), ("Потребители", CONS, p.data["consumers"])):
        w = wb.create_sheet(name)
        w.append([f.title + (f", {next(iter(UNITS[f.unit]))}" if f.kind == "num" and f.unit != "num" else "") for f in fs])
        w.append([f.key for f in fs])
        for r in rows:
            w.append([shown(f, r.get(f.key)) for f in fs])
        w.row_dimensions[2].hidden = True
        for c in w[1]:
            w.column_dimensions[c.column_letter].width = 24
    for w in wb:
        for c in w[1]:
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="FDF0E6")
        w.freeze_panes = "A2"
    for col, n in zip("ABCDEFGH", (22, 46, 26, 10, 26, 13, 50, 16), strict=True):
        ws.column_dimensions[col].width = n
    wb.save(path)


def load(path: Path, p: Project, norms: Norms) -> tuple[int, list[str]]:
    """Читает шаблон в проект. (принято значений, ошибки «лист, строка N: …»). Строки с ошибками пропускаются."""
    from openpyxl import load_workbook
    wb = load_workbook(path, data_only=True)
    if "Данные" not in wb.sheetnames:
        raise ValueError("в файле нет листа «Данные» — возьмите шаблон из программы")
    errors, n = [], 0
    ws = wb["Данные"]
    head = [c.value for c in ws[1]]
    if "Ключ" not in head or "Значение" not in head:
        raise ValueError("на листе «Данные» нет столбцов «Значение» и «Ключ»")
    ix = {h: i for i, h in enumerate(head)}
    for i, row in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
        key, v = row[ix["Ключ"]], row[ix["Значение"]]
        if not key:
            continue
        f = FIELDS.get(str(key))
        if f is None:
            errors.append(f"Данные, строка {i}: неизвестный ключ «{key}»")
            continue
        try:
            val = read(f, v, row[ix["Единица"]] if "Единица" in ix else None)
        except ValueError as e:
            errors.append(f"Данные, строка {i} «{f.title}»: {e}")
            continue
        g, k = f.key.split(".")
        if val is not None and val != p.data[g][k]:
            p.set(f.key, val, str(row[ix["Источник"]] or "") if "Источник" in ix else "")
            n += 1
    types = {c["name"].lower(): c["name"] for c in norms.data["consumers"]["value"]}
    for name, fs, dest in (("Зоны", ZONE, "zones"), ("Потребители", CONS, "consumers")):
        if name not in wb.sheetnames:
            continue
        w = wb[name]
        keys = [c.value for c in w[2]]
        by = {f.key: f for f in fs}
        out = []
        for i, row in enumerate(w.iter_rows(min_row=3, values_only=True), 3):
            if not any(c not in (None, "") for c in row):
                continue
            rec: dict[str, Any] = new_zone() if dest == "zones" else {}
            good = True
            for k, v in zip(keys, row, strict=False):
                if k not in by:
                    continue
                try:
                    if k == "type":
                        rec[k] = types.get(str(v or "").strip().lower())
                        if rec[k] is None:
                            raise ValueError(f"«{v}» нет в справочнике потребителей")
                    elif v not in (None, ""):
                        rec[k] = read(by[k], v)
                except ValueError as e:
                    errors.append(f"{name}, строка {i} «{by[k].title}»: {e}")
                    good = False
            if good:
                out.append(rec)
                n += 1
        if out:
            p.data[dest] = out
    return n, errors
