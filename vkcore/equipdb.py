"""База оборудования (SQLite) и обмен с Excel. Общие поля — колонки, поля вида — JSON в extra."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

KINDS = {"pump": "Насосы", "meter": "Счётчики воды", "filter": "Фильтры", "valve": "Запорная арматура",
         "evalve": "Электрозатворы", "check": "Обратные клапаны", "prv": "Регуляторы давления", "tank": "Баки",
         "wt": "Водоподготовка", "pipe": "Трубы", "kip": "КИП"}
COMMON = [("maker", "Производитель"), ("model", "Марка"), ("article", "Артикул"), ("name", "Наименование для спецификации"),
          ("doc", "Документ (ГОСТ/ТУ)"), ("dn", "DN"), ("pn", "PN, бар"), ("conn", "Присоединение"), ("size", "Габариты"),
          ("mass", "Масса, кг"), ("url", "Ссылка"), ("source", "Источник"), ("date", "Дата каталога"),
          ("verified", "Проверено (да/нет)")]
EXTRA: dict[str, list[tuple[str, str]]] = {
    "pump": [("series", "Серия"), ("q", "Q номинальная, м³/ч"), ("h", "H номинальный, м"), ("n", "P2, кВт"),
             ("qh", "Кривая Q–H: Q;H через |"), ("qn", "Кривая Q–N: Q;кВт через |"), ("qnpsh", "Кривая Q–NPSH: Q;м через |"),
             ("rpm", "Обороты, 1/мин"), ("u", "Напряжение, В"), ("i", "Ток, А"), ("noise", "Шум, дБА"),
             ("t_max", "Температура до, °C")],
    "meter": [("mtype", "Тип: vane / turbine"), ("qmin", "Qmin, м³/ч"), ("qexp", "Эксплуатационный, м³/ч"),
              ("qn", "Qном, м³/ч"), ("qmax", "Qmax, м³/ч"), ("thr", "Порог, м³/ч"), ("s", "S, м/(л/с)²"),
              ("pulse", "Импульс, л/имп"), ("s_note", "Откуда S")],
    "filter": [("ftype", "Тип"), ("cell", "Ячейка, мм"), ("kv", "Kv, м³/ч")],
    "valve": [("vtype", "Тип"), ("drive", "Привод"), ("mat", "Материал")],
    "evalve": [("n", "Мощность, кВт"), ("u", "Напряжение, В"), ("t_open", "Время открытия, с"), ("fail", "При отключении")],
    "check": [("kv", "Kv, м³/ч"), ("p_open", "Давление открытия, бар")],
    "prv": [("kv", "Kv, м³/ч"), ("pmin", "Настройка от, бар"), ("pmax", "Настройка до, бар")],
    "tank": [("v", "Объём, л"), ("p0", "Давление газа, бар")],
    "wt": [("q", "Производительность, м³/ч"), ("dh", "Потери, м"), ("qw", "Промывка, м³/ч"), ("n", "Мощность, кВт")],
    "pipe": [("mat", "Материал"), ("d", "Наружный диаметр, мм"), ("s", "Стенка, мм"), ("ke", "Шероховатость, мм"),
             ("method", "steel / polymer"), ("m1", "Масса 1 м, кг")],
    "kip": [("range", "Диапазон"), ("cls", "Класс точности"), ("out", "Сигнал")],
}
CURVES = {"qh", "qn", "qnpsh"}
TEXTS = {"series", "mtype", "s_note", "ftype", "vtype", "drive", "mat", "fail", "method", "range", "cls", "out"}


class EquipError(ValueError):
    pass


def parse_curve(text: str) -> list[list[float]]:
    pts = []
    for part in str(text).split("|"):
        if part.strip():
            a, b = part.split(";")
            pts.append([float(a.replace(",", ".")), float(b.replace(",", "."))])
    if any(b[0] <= a[0] for a, b in zip(pts, pts[1:], strict=False)):
        raise EquipError("подачи в кривой должны возрастать")
    return pts


def curve_text(pts: list[list[float]] | None) -> str:
    return "|".join(f"{q:g};{h:g}" for q, h in pts or [])


class EquipDB:
    def __init__(self, path: Path | str):
        self.path = str(path)
        self.con = sqlite3.connect(self.path)
        self.con.row_factory = sqlite3.Row
        self.con.execute("CREATE TABLE IF NOT EXISTS equipment(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, maker TEXT, "
                         "model TEXT, article TEXT, name TEXT, doc TEXT, dn REAL, pn REAL, conn TEXT, size TEXT, mass REAL, "
                         "url TEXT, source TEXT, date TEXT, verified INTEGER DEFAULT 0, extra TEXT DEFAULT '{}')")

    def close(self) -> None:
        self.con.close()

    @staticmethod
    def _rec(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d.update(json.loads(d.pop("extra") or "{}"))
        d["verified"] = bool(d["verified"])
        return d

    def items(self, kind: str) -> list[dict[str, Any]]:
        q = "SELECT * FROM equipment WHERE kind=? ORDER BY maker, dn, model"
        return [self._rec(r) for r in self.con.execute(q, (kind,))]

    def get(self, rid: int) -> dict[str, Any] | None:
        r = self.con.execute("SELECT * FROM equipment WHERE id=?", (rid,)).fetchone()
        return self._rec(r) if r else None

    def put(self, kind: str, rec: dict[str, Any], commit: bool = True) -> int:
        if kind not in KINDS:
            raise EquipError(f"неизвестный вид оборудования: {kind}")
        if not rec.get("model"):
            raise EquipError("не заполнена марка")
        cols = [k for k, _ in COMMON]
        vals = [int(bool(rec.get(c))) if c == "verified" else rec.get(c) for c in cols]
        extra = json.dumps({k: rec[k] for k, _ in EXTRA[kind] if rec.get(k) not in (None, "")}, ensure_ascii=False)
        if rec.get("id"):
            self.con.execute(f"UPDATE equipment SET {','.join(c + '=?' for c in cols)}, extra=? WHERE id=?",
                             (*vals, extra, rec["id"]))
            rid = int(rec["id"])
        else:
            cur = self.con.execute(f"INSERT INTO equipment(kind,{','.join(cols)},extra) VALUES({','.join('?' * (len(cols) + 2))})",
                                   (kind, *vals, extra))
            rid = int(cur.lastrowid or 0)
        if commit:
            self.con.commit()
        return rid

    def delete(self, rid: int) -> None:
        self.con.execute("DELETE FROM equipment WHERE id=?", (rid,))
        self.con.commit()

    # ------------------------------------------------------------------ Excel
    def export_xlsx(self, kind: str, path: Path, empty: bool = False) -> None:
        from openpyxl import Workbook
        from openpyxl.styles import Font, PatternFill
        wb = Workbook()
        ws = wb.active
        ws.title = KINDS[kind][:31]
        fields = COMMON + EXTRA[kind]
        ws.append([t for _, t in fields])
        ws.append([k for k, _ in fields])
        for c in ws[1]:
            c.font, c.fill = Font(bold=True), PatternFill("solid", fgColor="FDF0E6")
        for r in [] if empty else self.items(kind):
            ws.append([curve_text(r.get(k)) if k in CURVES else ("да" if r[k] else "нет") if k == "verified" else r.get(k)
                       for k, _ in fields])
        ws.row_dimensions[2].hidden = True
        ws.freeze_panes = "C3"
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = 18
        wb.save(path)

    def import_xlsx(self, kind: str, path: Path) -> tuple[int, int, list[str]]:
        """(добавлено, обновлено, ошибки со строками). Запись с той же маркой и производителем обновляется."""
        from openpyxl import load_workbook
        ws = load_workbook(path, data_only=True).active
        keys = [c.value for c in ws[2]]
        known = {k for k, _ in COMMON + EXTRA[kind]}
        if "model" not in keys or not set(keys) - {None} <= known:
            raise EquipError(f"строка 2 должна содержать служебные имена полей — возьмите шаблон «{KINDS[kind]}» из программы")
        have = {(r["maker"], r["model"]): r["id"] for r in self.items(kind)}
        num = known - TEXTS - CURVES - {"maker", "model", "article", "name", "doc", "conn", "size", "url", "source", "date",
                                        "verified"}
        add = upd = 0
        errors: list[str] = []
        for n, row in enumerate(ws.iter_rows(min_row=3, values_only=True), 3):
            if not any(v not in (None, "") for v in row):
                continue
            rec: dict[str, Any] = {}
            try:
                for k, v in zip(keys, row, strict=False):
                    if k is None or v in (None, ""):
                        continue
                    if k in CURVES:
                        rec[k] = parse_curve(v)
                    elif k == "verified":
                        rec[k] = str(v).strip().lower() in ("да", "1", "true")
                    elif k in num:
                        try:
                            rec[k] = float(str(v).replace(",", "."))
                        except ValueError:
                            raise EquipError(f"поле «{dict(COMMON + EXTRA[kind])[k]}»: «{v}» — не число") from None
                    else:
                        rec[k] = str(v).strip()
                if kind == "pump" and rec.get("qh") and len(rec["qh"]) < 5:
                    raise EquipError("в кривой Q–H меньше 5 точек")
                rid = have.get((rec.get("maker"), rec.get("model")))
                if rid:
                    rec["id"] = rid
                self.put(kind, rec, commit=False)
                add, upd = (add, upd + 1) if rid else (add + 1, upd)
            except (EquipError, ValueError) as e:
                errors.append(f"строка {n}: {e}")
        self.con.commit()
        return add, upd, errors
