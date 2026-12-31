"""Справочники: база оборудования, нормы, правила. Меняет администратор."""
from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea, QTableWidgetItem, QVBoxLayout, QWidget

from vkcore import motor
from vkcore.equipdb import COMMON, CURVES, EXTRA, KINDS, TEXTS, EquipError, curve_text, parse_curve
from vkcore.units import fmt, parse

from .state import State
from .style import C
from .widgets import Combo, Page, Table, button, label, set_st

STR = TEXTS | CURVES | {"maker", "model", "article", "name", "doc", "conn", "size", "url", "source", "date"}


class DbPage(Page):
    def __init__(self, st: State):
        super().__init__("База оборудования", "Общая для всех проектов. В проект записывается копия выбранных записей. Проверенные записи отмечайте: непроверенные дают предупреждение.", False)
        self.st = st
        r = QHBoxLayout()
        self.kind = Combo()
        for k, t in KINDS.items():
            self.kind.addItem(t, k)
        self.kind.currentIndexChanged.connect(lambda _: self.refresh())
        self.find = QLineEdit()
        self.find.setPlaceholderText("Найти марку или изготовителя")
        self.find.textChanged.connect(lambda _: self.refresh())
        r.addWidget(self.kind)
        r.addWidget(self.find, 1)
        self.box.addLayout(r)
        r = QHBoxLayout()
        self.adm = [button("Добавить", lambda: self.edit(None)), button("Изменить", lambda: self.edit(self.t.current())), button("Удалить", self.drop), button("Отметить проверенной", self.verify), button("Загрузить из Excel…", self.load)]
        for b in self.adm:
            r.addWidget(b)
        r.addWidget(button("Выгрузить в Excel…", self.save))
        r.addStretch(1)
        self.box.addLayout(r)
        self.t = Table(["Изготовитель", "Марка", "DN", "PN", "Характеристика", "Масса, кг", "Проверено", "Источник"], [110, 150, 44, 44, 250, 84, 96, 220], 4)
        self.t.itemDoubleClicked.connect(lambda _: self.edit(self.t.current()))
        self.box.addWidget(self.t, 1)
        self.note = label("", "sub")
        self.box.addWidget(self.note)
        self.stale, self.fresh = True, self.refresh          # сотни строк базы заполняются, когда страницу откроют

    def text(self, k: str, r: dict) -> str:
        if k == "pump":
            return f"Q={fmt(r.get('q'), 1)} м³/ч, H={fmt(r.get('h'), 1)} м, N={fmt(r.get('n'), 2, True)} кВт, {motor.short(r)}; кривая: {len(r.get('qh') or [])} т., NPSH: {'есть' if r.get('qnpsh') else 'нет'}"
        if k == "meter":
            return f"{'крыльчатый' if r.get('mtype') == 'vane' else 'турбинный'}, Qmin {fmt(r.get('qmin'), 2)}, Qэкс {fmt(r.get('qexp'), 1)}, Qmax {fmt(r.get('qmax'), 0)} м³/ч, S={fmt(r.get('s'), 5, True)}"
        if k == "pipe":
            return f"{fmt(r.get('d'), 1, True)}×{fmt(r.get('s'), 1, True)} мм, {r.get('doc') or ''}"
        if k == "drain":
            return f"Q={fmt(r.get('q'), 1)} м³/ч, H={fmt(r.get('h'), 1)} м, N={fmt(r.get('n'), 2, True)} кВт, {motor.short(r)}"
        return "; ".join(f"{t}: {r[a]}" for a, t in EXTRA[k] if a != "msrc" and r.get(a) not in (None, ""))

    def refresh(self) -> None:
        assert self.st.db is not None
        for b in self.adm:
            b.setEnabled(self.st.admin)
        k, s = self.kind.currentData(), self.find.text().lower()
        items = [r for r in self.st.db.items(k) if s in f"{r['maker']} {r['model']}".lower()]
        self.t.fill([[r["maker"], r["model"], fmt(r["dn"], 0), fmt(r["pn"], 0), self.text(k, r), fmt(r["mass"], 1, True), "да" if r["verified"] else "нет", r["source"]] for r in items], {i: C.OK for i, r in enumerate(items) if r["verified"]}, items)
        self.note.setText(f"Записей: {len(items)}. Папка базы: {self.st.base}" + ("" if self.st.admin else ". Режим инженера: правка закрыта"))

    def done(self) -> None:
        self.refresh()
        self.st.recompute()

    def edit(self, rec: dict | None) -> None:
        assert self.st.db is not None
        if not self.st.admin:
            return
        k = self.kind.currentData()
        dlg = RecDialog(k, rec, self)
        while dlg.exec():
            try:
                new = dlg.value()
                motor.settle(rec or {}, new)
                self.st.db.put(k, new)
                self.done()
                return
            except (EquipError, ValueError) as e:
                QMessageBox.warning(self, "Запись не сохранена", str(e))

    def drop(self) -> None:
        r = self.t.current()
        assert self.st.db is not None
        if r and QMessageBox.question(self, "Удалить запись?", f"{r['maker']} {r['model']}\n\nПроекты, где она выбрана, сохранят свою копию.") == QMessageBox.StandardButton.Yes:
            self.st.db.delete(r["id"])
            self.done()

    def verify(self) -> None:
        r = self.t.current()
        assert self.st.db is not None
        if r:
            r["verified"] = not r["verified"]
            self.st.db.put(self.kind.currentData(), r)
            for s in self.st.project.selection.values():
                if s.get("id") == r["id"]:
                    s["verified"] = r["verified"]
            self.done()

    def load(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Загрузить записи", "", "Excel (*.xlsx)")
        if not f:
            return
        assert self.st.db is not None
        try:
            a, u, err = self.st.db.import_xlsx(self.kind.currentData(), Path(f))
        except Exception as e:
            QMessageBox.critical(self, "Файл не прочитан", str(e))
            return
        QMessageBox.information(self, "Загрузка", f"Добавлено: {a}, обновлено: {u}, с ошибками: {len(err)}." + ("\n\n" + "\n".join(err[:15]) if err else ""))
        self.done()

    def save(self) -> None:
        assert self.st.db is not None
        k = self.kind.currentData()
        f, _ = QFileDialog.getSaveFileName(self, "Выгрузить записи (это и шаблон для загрузки)", f"{KINDS[k]}.xlsx", "Excel (*.xlsx)")
        if f:
            self.st.db.export_xlsx(k, Path(f))


class RecDialog(QDialog):
    def __init__(self, kind: str, rec: dict | None, parent: QWidget):
        super().__init__(parent)
        self.kind, self.rec = kind, rec or {}
        self.setWindowTitle(KINDS[kind])
        self.resize(620, 640)
        v = QVBoxLayout(self)
        area = QScrollArea()
        area.setWidgetResizable(True)
        w = QWidget()
        w.setObjectName("body")
        f = QFormLayout(w)
        area.setWidget(w)
        v.addWidget(area, 1)
        self.eds: dict[str, Any] = {}
        for k, t in COMMON + EXTRA[kind]:
            x = self.rec.get(k)
            if k == "verified":
                e: Any = QCheckBox("сверено с каталогом")
                e.setChecked(bool(x))
            else:
                e = QLineEdit(curve_text(x) if k in CURVES else "" if x is None else str(x) if k in STR else fmt(x, 7, True))
            f.addRow(t.replace(" (да/нет)", ""), e)
            self.eds[k] = e
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def value(self) -> dict:
        out: dict[str, Any] = {"id": self.rec.get("id")}
        for k, t in COMMON + EXTRA[self.kind]:
            e = self.eds[k]
            if k == "verified":
                out[k] = e.isChecked()
                continue
            s = e.text().strip()
            if not s:
                out[k] = None
            elif k in CURVES:
                try:
                    out[k] = parse_curve(s)
                except ValueError as x:
                    raise EquipError(f"{t}: {x}. Образец: 2;55|5;54|8;52") from x
            elif k in STR:
                out[k] = s
            else:
                try:
                    out[k] = parse(s)
                except ValueError:
                    raise EquipError(f"{t}: «{s}» — не число") from None
        if self.kind == "pump" and out.get("qh") and len(out["qh"]) < 3:
            raise EquipError("в кривой Q–H меньше 3 точек")
        return out


class NormsPage(Page):
    def __init__(self, st: State):
        super().__init__("Справочник норм", "Числа взяты из копий СП в открытом доступе. Сверили число с действующей редакцией — поставьте галочку: она действует во всех объектах и у всех, кто работает с этой базой. Поменяли значение или редакцию — галочка снимется.", False)
        self.st = st
        self.every = False                     # весь справочник, а не только нужное этому объекту
        top = QHBoxLayout()
        self.b_mine, self.b_all = QPushButton(""), QPushButton("")
        for b, on in ((self.b_mine, False), (self.b_all, True)):
            b.setObjectName("seg")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, on=on: self.show_every(on))
            top.addWidget(b)
        top.setSpacing(0)
        top.addStretch(1)
        self.count = label("", "pill")
        top.addWidget(self.count)
        self.box.addLayout(top)
        self.t = Table(["Сверено", "Величина", "Значение", "Ед.", "Документ, пункт", "Редакция"], [78, 260, 90, 56, 190, 130], 1)
        self.t.itemSelectionChanged.connect(self.show_item)
        self.t.itemDoubleClicked.connect(lambda _: self.edit())
        self.t.itemChanged.connect(self.checked)
        self.box.addWidget(self.t, 1)
        self.hint = label("", "sub", True)
        self.box.addWidget(self.hint)
        r = QHBoxLayout()
        self.b = button("Изменить значение…", self.edit)
        r.addWidget(self.b)
        r.addStretch(1)
        self.box.addLayout(r)
        self.live(st, self.refresh)            # у каждого объекта свой набор норм
        self.refresh()

    def refresh(self) -> None:
        self.b.setEnabled(self.st.admin)
        every = {k: v for k, v in self.st.norms.data.items() if v["kind"] != "note"}
        mine = {k: v for k, v in every.items() if k in self.st.norms.used}
        d = every if self.every or not mine else mine
        self.b_mine.setText(f"Нужны этому объекту: {len(mine)}")
        self.b_all.setText(f"Все: {len(every)}")
        self.b_mine.setEnabled(bool(mine))
        self.b_mine.setChecked(d is not every)
        self.b_all.setChecked(d is every)
        n = sum(bool(v["verified"]) for v in d.values())
        self.count.setText(f"сверено {n} из {len(d)}")
        set_st(self.count, "ok" if n == len(d) else "pre")
        self.t.fill([["", v["title"], fmt(v["value"], 3, True) if v["kind"] == "number" else "таблица", v["unit"], f"{v['doc']}, {v['clause']}", v["edition"]] for v in d.values()], {i: C.OK for i, v in enumerate(d.values()) if v["verified"]}, list(d))
        self.t.blockSignals(True)
        for i, v in enumerate(d.values()):
            it = self.t.item(i, 0)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if v["verified"] else Qt.CheckState.Unchecked)
        self.t.blockSignals(False)
        self.show_item()

    def show_every(self, on: bool) -> None:
        self.every = on
        self.refresh()

    def show_item(self) -> None:
        k = self.t.current()
        self.hint.setText(("" if self.st.admin else "Галочки и значения меняет администратор базы: Настройки → База и шрифт.\n") + (self.st.norms.data[k]["note"] + "\n" if k and self.st.norms.data[k]["note"] else "") + self.st.norms.data["sources"]["note"])

    def write(self) -> None:
        self.st.norms.save(self.st.base / "norms.json")
        self.refresh()
        self.st.recompute()

    def checked(self, it: QTableWidgetItem) -> None:
        if it.column() == 0:
            if self.st.admin:
                self.st.norms.data[it.data(Qt.ItemDataRole.UserRole)]["verified"] = it.checkState() == Qt.CheckState.Checked
                self.write()
            else:
                self.refresh()

    def edit(self) -> None:
        k = self.t.current()
        if not k or not self.st.admin:
            return
        n = self.st.norms.data[k]
        dlg = QDialog(self)
        dlg.setWindowTitle(n["title"])
        dlg.resize(560, 420 if n["kind"] == "table" else 200)
        f = QFormLayout(dlg)
        num = n["kind"] == "number"
        e: Any = QLineEdit(fmt(n["value"], 6, True)) if num else QPlainTextEdit(json.dumps(n["value"], ensure_ascii=False, indent=1))
        f.addRow("Значение, " + n["unit"], e)
        cl, ed = QLineEdit(n["clause"]), QLineEdit(n["edition"])
        f.addRow("Пункт", cl)
        f.addRow("Редакция", ed)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        f.addRow(bb)
        while dlg.exec():
            try:
                v = parse(e.text()) if num else json.loads(e.toPlainText())
                if not num and type(v) is not type(n["value"]):
                    raise ValueError("изменилась структура таблицы")
            except ValueError as x:
                QMessageBox.warning(self, "Не сохранено", f"Значение не читается: {x}")
                continue
            new = {"value": v, "clause": cl.text().strip(), "edition": ed.text().strip()}
            if any(n[k] != a for k, a in new.items()):
                n.update(new, verified=False)              # сверяли прежнее число
            self.write()
            return


class RulesPage(Page):
    def __init__(self, st: State):
        super().__init__("Правила состава схемы", "Условие — выражение над величинами расчёта: h_req > h_gar, n_inlets == 2, gvs == 'closed'. Галочка включает правило.", False)
        self.st = st
        self.t = Table(["Вкл.", "Условие по ТЗ", "Решение", "Выражение"], [46, 230, 240, 300], 3)
        self.t.itemDoubleClicked.connect(lambda _: self.edit())
        self.t.itemChanged.connect(self.tick)
        self.box.addWidget(self.t, 1)
        r = QHBoxLayout()
        self.b = button("Изменить выражение…", self.edit)
        r.addWidget(self.b)
        self.msg = label("", "sub")
        r.addWidget(self.msg, 1)
        self.box.addLayout(r)
        self.refresh()

    def refresh(self) -> None:
        self.b.setEnabled(self.st.admin)
        rows = self.st.rules.rows
        self.t.fill([["", a["title"], a["result"], a["when"]] for a in rows], {i: C.WRN for i, a in enumerate(rows) if not a.get("enabled", True)}, list(range(len(rows))))
        self.t.blockSignals(True)
        for i, a in enumerate(rows):
            it = self.t.item(i, 0)
            it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(Qt.CheckState.Checked if a.get("enabled", True) else Qt.CheckState.Unchecked)
        self.t.blockSignals(False)

    def write(self) -> None:
        (self.st.base / "rules.json").write_text(json.dumps(self.st.rules.rows, ensure_ascii=False, indent=1), "utf-8")
        self.refresh()
        self.st.recompute()

    def tick(self, it: QTableWidgetItem) -> None:
        if it.column() == 0 and self.st.admin:
            self.st.rules.rows[it.row()]["enabled"] = it.checkState() == Qt.CheckState.Checked
            self.write()

    def edit(self) -> None:
        i = self.t.current()
        if i is None or not self.st.admin:
            return
        from PySide6.QtWidgets import QInputDialog
        a = self.st.rules.rows[i]
        t, ok = QInputDialog.getText(self, a["title"], "Выражение:", text=a["when"])
        if ok and t.strip():
            try:
                ast.parse(t, mode="eval")
            except SyntaxError as e:
                QMessageBox.warning(self, "Не сохранено", f"Выражение записано с ошибкой: {e.msg}")
                return
            a["when"] = t.strip()
            self.write()
