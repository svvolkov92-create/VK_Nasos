"""Сравнение вариантов: тот же проект с разным числом насосов, изготовителем или регулированием — и готовые числа рядом."""
from __future__ import annotations

from typing import Any

from .engine import compute
from .project import Project, today
from .result import ERROR, WARN, Result
from .schema import FIELDS
from .units import M3H, fmt

BY = {"ps.n_work": "Рабочих насосов в группе зоны", "pref.pump": "Изготовитель насосов", "ps.control": "Регулирование", "inlet.count": "Число вводов"}


def choices(key: str, db: Any) -> list[tuple[Any, str]]:
    if key == "ps.n_work":
        return [(i, f"{i} раб.") for i in (1, 2, 3, 4)]
    if key == "pref.pump":
        used = sorted({a["maker"] for a in db.items("pump") if a["maker"] and a.get("series") != "RW"})
        return [("", "любой"), *((m, m) for m in used)]
    return [(v, t) for v, t in FIELDS[key].options]


def one(src: Project, key: str, value: Any, norms: Any, db: Any, rules: Any) -> Result:
    """Расчёт варианта на копии проекта. Ручной выбор насосов мешал бы сравнению — он снимается."""
    p = Project.from_dict(src.to_dict())
    p.set(key, value)
    for k in list(p.selection):
        if k.startswith(("zone", "fire", "jockey")) and "." not in k:
            del p.selection[k]
    return compute(p, norms, db, rules)


def table(r: Result) -> list[tuple[str, str]]:
    """Показатели одного варианта: названия у всех вариантов одни и те же."""
    out: list[tuple[str, str]] = []
    if not r.ok:
        return [("Расчёт", "не выполнен")]
    total = 0.0
    for z in r.zones:
        g = z.group
        q = r.positions[g.key].chosen if g else None
        n = f"Насосы зоны {z.n}"
        if g is None:
            out += [(n, "не нужны"), (f"Зона {z.n}: доля номинальной подачи", "—"), (f"Зона {z.n}: КПД", "—")]
            continue
        total += (g.p_motor or 0) * (g.n_work + g.n_res)
        out.append((n, (f"{q.rec['maker']} {q.rec['model']}, {fmt(g.p_motor, 2, True)} кВт × {g.n_work + g.n_res}" if q else "не подобраны") + ("" if q and q.ok else "" if not q else " — не проходит")))
        m = q.metrics if q else {}
        out += [(f"Зона {z.n}: доля номинальной подачи", f"{fmt(m['zone'] * 100, 0)} %" if m.get("zone") else "—"), (f"Зона {z.n}: КПД", f"{fmt(m['eta'] * 100, 0)} %" if m.get("eta") else "—")]
    f = r.x.get("fire_group")
    if f:
        total += (f.p_motor or 0) * (f.n_work + f.n_res)
        q = r.positions[f.key].chosen
        out.append(("Пожарные насосы", f"{q.rec['maker']} {q.rec['model']}, {fmt(f.p_motor, 2, True)} кВт × {f.n_work + f.n_res}" if q else "не подобраны"))
    s = r.scheme
    out += [("Мощность всех двигателей", f"{fmt(total, 1)} кВт"), ("Позиций арматуры на схеме", str(sum(1 for e in s.els if e.kind in ("valve", "check", "flex", "filter", "evalve")))), ("Счётчик", r.x["meter"]["model"]),
            ("Подача на один насос", "; ".join(f"{fmt(g.q / g.n_work / M3H, 1)}" for g in r.groups if g.key.startswith("zone")) + " м³/ч" if any(g.key.startswith("zone") for g in r.groups) else "—"), ("Ошибок и замечаний", f"{r.count(ERROR)} и {r.count(WARN)}")]
    return out


def compare(p: Project, key: str, norms: Any, db: Any, rules: Any) -> dict[str, Any]:
    """{"by", "title", "heads", "values", "rows": [[показатель, вариант 1, …]], "now"}"""
    cs = choices(key, db)
    if key == "pref.pump":                                     # у кого подходящего нет, того в сравнении нет
        cs = [c for c in cs if c[0]]
    rs = [(v, t, one(p, key, v, norms, db, rules)) for v, t in cs]
    if key == "pref.pump":
        rs = [(v, t, r) for v, t, r in rs if r.ok and any(g.key.startswith(("zone", "fire")) and (q := r.positions[g.key].chosen) and q.rec["maker"] == v for g in r.groups)] or rs[:1]
    cols = [dict(table(r)) for _, _, r in rs]
    names = list(dict.fromkeys(k for c in cols for k in c))
    now = p.data[key.split(".")[0]][key.split(".")[1]]
    return {"by": key, "title": BY[key], "heads": [t for _, t, _ in rs], "values": [v for v, _, _ in rs], "rows": [[n, *(c.get(n, "—") for c in cols)] for n in names], "now": next((i for i, (v, _, _) in enumerate(rs) if v == now), -1)}


def take(p: Project, c: dict[str, Any], i: int, why: str) -> None:
    """Поставить вариант в проект и сохранить сравнение — оно попадёт в протокол подбора."""
    p.set(c["by"], c["values"][i])
    p.variants = [a for a in p.variants if a["by"] != c["by"]]
    p.variants.append({"by": c["by"], "title": c["title"], "heads": c["heads"], "rows": c["rows"], "chosen": i, "why": why.strip(), "date": today()})
