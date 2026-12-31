"""База оборудования (SQLite) и обмен с Excel. Общие поля — колонки, поля вида — JSON в extra."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .motor import settle

KINDS = {"pump": "Насосы", "meter": "Счётчики воды", "filter": "Фильтры", "valve": "Запорная арматура",
         "evalve": "Электрозатворы", "check": "Обратные клапаны", "flex": "Гибкие вставки", "prv": "Регуляторы давления", "tank": "Баки",
         "wt": "Водоподготовка", "pipe": "Трубы", "kip": "КИП", "drain": "Дренажные насосы", "fire": "Пожарное оборудование"}
COMMON = [("maker", "Производитель"), ("model", "Марка"), ("article", "Артикул"), ("name", "Наименование для спецификации"),
          ("doc", "Документ (ГОСТ/ТУ)"), ("dn", "DN"), ("pn", "PN, бар"), ("conn", "Присоединение"), ("size", "Габариты"),
          ("mass", "Масса, кг"), ("url", "Ссылка"), ("source", "Источник"), ("date", "Дата каталога"),
          ("verified", "Проверено (да/нет)")]
MOTOR = [("u", "Напряжение, В"), ("ph", "Фаз"), ("f", "Частота сети, Гц"), ("i", "Ток номинальный, А"), ("p1", "Мощность из сети P1, кВт"), ("cos", "cos φ"), ("eff", "КПД двигателя, %"),
         ("ik", "Пусковой ток, раз к номинальному"), ("rpm", "Обороты, 1/мин"), ("ip", "Степень защиты IP"), ("ins", "Класс изоляции"), ("ie", "Класс энергоэффективности"), ("starts", "Пусков в час, не больше"),
         ("est", "Оценка, не данные изготовителя (поля: i cos eff ik rpm)"), ("msrc", "Источник данных двигателя")]
EXTRA: dict[str, list[tuple[str, str]]] = {
    "pump": [("series", "Серия"), ("q", "Q номинальная, м³/ч"), ("h", "H номинальный, м"), ("n", "P2, кВт"),
             ("qh", "Кривая Q–H: Q;H через |"), ("qn", "Кривая Q–N: Q;кВт через |"), ("qnpsh", "Кривая Q–NPSH: Q;м через |"),
             *MOTOR, ("noise", "Шум, дБА"),
             ("t_max", "Температура до, °C"), ("qlow", "Наименьшая подача, м³/ч"), ("approx", "Кривая приближённая (да/пусто)")],
    "meter": [("mtype", "Тип: vane / turbine"), ("qmin", "Qmin, м³/ч"), ("qexp", "Эксплуатационный, м³/ч"),
              ("qn", "Qном, м³/ч"), ("qmax", "Qmax, м³/ч"), ("thr", "Порог, м³/ч"), ("s", "S, м/(л/с)²"),
              ("pulse", "Импульс, л/имп"), ("s_note", "Откуда S")],
    "filter": [("ftype", "Тип"), ("cell", "Ячейка, мм"), ("kv", "Kv, м³/ч")],
    "valve": [("vtype", "Тип"), ("drive", "Привод"), ("mat", "Материал"), ("kv", "Kv, м³/ч")],
    "flex": [("t_max", "Температура до, °C")],
    "evalve": [("n", "Мощность, кВт"), *(a for a in MOTOR if a[0] in ("u", "ph", "f", "i", "ip", "msrc")), ("t_open", "Время открытия, с"), ("fail", "При отключении")],
    "check": [("kv", "Kv, м³/ч"), ("p_open", "Давление открытия, бар")],
    "prv": [("kv", "Kv, м³/ч"), ("pmin", "Настройка от, бар"), ("pmax", "Настройка до, бар"),
            ("qmin", "Расход от, м³/ч"), ("qmax", "Расход до, м³/ч")],
    "tank": [("v", "Объём, л"), ("p0", "Давление газа, бар")],
    "wt": [("q", "Производительность, м³/ч"), ("dh", "Потери, м"), ("qw", "Промывка, м³/ч"), ("n", "Мощность, кВт")],
    "pipe": [("mat", "Материал"), ("d", "Наружный диаметр, мм"), ("s", "Стенка, мм"), ("ke", "Шероховатость, мм"),
             ("method", "steel / polymer"), ("m1", "Масса 1 м, кг")],
    "kip": [("itype", "Прибор"), ("range", "Диапазон"), ("cls", "Класс точности"), ("out", "Сигнал"), ("diff", "Дифференциал, бар"),
            ("pmin", "Предел от, бар"), ("pmax", "Предел до, бар"), ("qmin", "Расход от, м³/ч"), ("qmax", "Расход до, м³/ч"), ("t_max", "Среда до, °C")],
    "drain": [("q", "Q номинальная, м³/ч"), ("h", "H номинальный, м"), ("n", "P2, кВт"), ("qh", "Кривая Q–H: Q;H через |"), *MOTOR,
              ("free", "Проход частиц, мм"), ("t_max", "Температура до, °C")],
    "fire": [("ftype", "Изделие"), ("xi", "Коэффициент потерь ξ·10⁷")],
}
MOTORS = 4                       # выпуск каталога, где у насосов появились данные двигателей
CURVES = {"qh", "qn", "qnpsh"}
TEXTS = {"series", "mtype", "s_note", "ftype", "vtype", "drive", "mat", "fail", "method", "range", "cls", "out", "approx", "itype", "diff", "ip", "ins", "ie", "est", "msrc"}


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
        self._cache: dict[str, tuple[tuple[int, int], list[dict[str, Any]]]] = {}
        self.con.execute("CREATE TABLE IF NOT EXISTS equipment(id INTEGER PRIMARY KEY, kind TEXT NOT NULL, maker TEXT, "
                         "model TEXT, article TEXT, name TEXT, doc TEXT, dn REAL, pn REAL, conn TEXT, size TEXT, mass REAL, "
                         "url TEXT, source TEXT, date TEXT, verified INTEGER DEFAULT 0, extra TEXT DEFAULT '{}')")

    # ------------------------------------------------------------------ обновление каталога
    def mark_since(self, after: int, ver: int) -> None:
        """Для сборки поставки: записи с номером больше after появились в выпуске каталога ver."""
        self.con.execute("CREATE TABLE IF NOT EXISTS since(rid INTEGER PRIMARY KEY, ver INTEGER)")
        self.con.execute("INSERT INTO since SELECT id, ? FROM equipment WHERE id > ?", (ver, after))
        self.con.execute(f"PRAGMA user_version = {ver:d}")

    def update_from(self, shipped: Path) -> int:
        """Дописывает записи, которых не было в прежней поставке, и пустые поля двигателей. Свои записи, правки и удаления пользователя не трогает."""
        src = sqlite3.connect(shipped)
        try:
            have, new = (c.execute("PRAGMA user_version").fetchone()[0] for c in (self.con, src))
            if have >= new:
                return 0
            cols = "kind, " + ", ".join(k for k, _ in COMMON) + ", extra"
            rows = src.execute(f"SELECT {cols} FROM equipment WHERE id IN (SELECT rid FROM since WHERE ver > ?) ORDER BY id", (have,)).fetchall()
            motors = src.execute("SELECT kind, maker, model, extra FROM equipment WHERE kind IN ('pump', 'drain', 'evalve')").fetchall() if have < MOTORS else []
        finally:
            src.close()
        with self.con:                               # общая база: второй запуск ждёт первого и видит уже новый номер
            self.con.execute("BEGIN IMMEDIATE")
            if self.con.execute("PRAGMA user_version").fetchone()[0] != have:
                return 0
            mine = {tuple(r) for r in self.con.execute("SELECT kind, maker, model FROM equipment")}
            add = [r for r in rows if (r[0], r[1], r[2]) not in mine]
            self.con.executemany(f"INSERT INTO equipment({cols}) VALUES({','.join('?' * (len(COMMON) + 2))})", add)
            fixed = self.motors(motors)
            self.con.execute(f"PRAGMA user_version = {new:d}")
        return len(add) + fixed

    def motors(self, rows: list[Any]) -> int:
        """Данные двигателей к записям, которые были у пользователя раньше. Мощность он поменял — двигатель другой, запись не трогаем."""
        ship = {(k, a, b): json.loads(x) for k, a, b, x in rows}
        n = 0
        for rid, kind, maker, model, x in self.con.execute("SELECT id, kind, maker, model, extra FROM equipment WHERE kind IN ('pump', 'drain', 'evalve')").fetchall() if ship else []:
            mine, s = json.loads(x or "{}"), ship.get((kind, maker, model))
            if s is None or mine.get("n") != s.get("n") or mine.get("msrc"):
                continue
            new = {k: s[k] for k, _ in MOTOR if s.get(k) is not None and mine.get(k) in (None, "")}
            if s.get("u") == 400 and mine.get("u") == 380:             # было общее 380, ток изготовитель даёт при 400
                new["u"] = 400
            if new.get("est"):
                new["est"] = " ".join(k for k in new["est"].split() if k in new)
            if new:
                self.con.execute("UPDATE equipment SET extra = ? WHERE id = ?", (json.dumps({**mine, **new}, ensure_ascii=False), rid))
                n += 1
        return n

    def close(self) -> None:
        self.con.close()

    @staticmethod
    def _rec(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d.update(json.loads(d.pop("extra") or "{}"))
        d["verified"] = bool(d["verified"])
        return d

    def items(self, kind: str) -> list[dict[str, Any]]:
        """Записи вида. Разбор нескольких сотен кривых заметен при пересчёте на каждую правку, поэтому держится в памяти."""
        now = (self.con.total_changes, self.con.execute("PRAGMA data_version").fetchone()[0])      # своя правка и правка соседа по сети
        if self._cache.get(kind, (None,))[0] != now:
            q = "SELECT * FROM equipment WHERE kind=? ORDER BY maker, dn, model"
            self._cache[kind] = (now, [self._rec(r) for r in self.con.execute(q, (kind,))])
        return [dict(r) for r in self._cache[kind][1]]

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
        old = {r["id"]: r for r in self.items(kind)}
        have = {(r["maker"], r["model"]): i for i, r in old.items()}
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
                    settle(old[rid], rec)
                self.put(kind, rec, commit=False)
                add, upd = (add, upd + 1) if rid else (add + 1, upd)
            except (EquipError, ValueError) as e:
                errors.append(f"строка {n}: {e}")
        self.con.commit()
        return add, upd, errors
