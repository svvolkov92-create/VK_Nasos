"""Страницы исходных данных: потребители и зоны (остальные — просто формы по описанию)."""
from __future__ import annotations

import re
from dataclasses import replace
from math import ceil
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QVBoxLayout, QWidget

from vkcore import docs, gaps, paste, water, water_forms, zoning
from vkcore.schema import CONS, CONS_NORM, FIRE_ZONE, GROUPS, READY_ZONE, SEG, ZONE, F, fire_by_zones, new_zone
from vkcore.units import LS, M3H, M_PER_MPA, elev, fmt

from .building import Building
from .panels import HousePanel
from .state import State
from .style import C
from .widgets import Edit, Form, IconButton, Page, Table, button, label, set_st

CONS_F = {f.key: f for f in CONS}
G = {g.key: g for g in GROUPS}


def clear(lay: Any) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout():
            clear(it.layout())


def fit(t: Table) -> None:
    """Таблица без своей прокрутки: высота по строкам."""
    t.setFixedHeight(t.horizontalHeader().height() + sum(t.rowHeight(i) for i in range(t.rowCount())) + 14)


class TypeBox:
    """Список потребителей: разделы — заголовками, начните печатать — останутся подходящие."""

    def __init__(self, e: Edit, rows: list[dict]):
        w = self.w = e.w
        cat, n = None, 0
        for a in rows:
            if a.get("cat") != cat:
                cat = a.get("cat")
                w.insertItem(n, cat or "Свои", "#")
                w.model().item(n).setEnabled(False)
                n += 1
            n += 1
        w.setEditable(True)
        w.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        c = w.completer()
        c.setFilterMode(Qt.MatchFlag.MatchContains)
        c.setCompletionMode(c.CompletionMode.PopupCompletion)
        w.lineEdit().editingFinished.connect(self.settle)
        w.currentIndexChanged.connect(lambda _: w.lineEdit().setCursorPosition(0))         # видно начало названия, а не конец
        w.setMinimumContentsLength(10)
        w.view().setMinimumWidth(430)
        w.setMaxVisibleItems(24)

    def settle(self) -> None:
        """Набрана часть названия — взять первое подходящее; ничего не подошло — вернуть прежнее."""
        t = self.w.lineEdit().text().strip()
        if t and t != self.w.itemText(self.w.currentIndex()):
            hit = next((i for i in range(self.w.count()) if self.w.itemData(i) != "#" and t.lower() in self.w.itemText(i).lower()), -1)
            if hit >= 0:
                self.w.setCurrentIndex(hit)
        self.w.setEditText(self.w.itemText(self.w.currentIndex()))
        self.w.lineEdit().setCursorPosition(0)


class ConsumersPage(Page):
    """Расчёт потребителей: строки, расходы здания и зон, баланс."""

    def __init__(self, st: State):
        super().__init__("Расчёт потребителей", "Нормы — СП 30.13330.2020, приложение А. Выберите потребителя и впишите количество: расходы и схема пересчитаются сразу.")
        self.st = st
        self.box.addWidget(Form(st, G["cons"], False))
        self.card = QFrame()
        self.card.setObjectName("card")
        self.grid = QGridLayout(self.card)
        self.grid.setContentsMargins(16, 12, 16, 14)
        self.grid.setHorizontalSpacing(8)
        self.box.addWidget(self.card)
        self.res = QFrame()
        self.res.setObjectName("card")
        v = QVBoxLayout(self.res)
        v.setContentsMargins(16, 12, 16, 14)
        top = QHBoxLayout()
        top.addWidget(label("Расчётные расходы воды", "h2"), 1)
        top.addWidget(button("Расчёт расходов, Word…", lambda: self.save("flows")))
        top.addWidget(button("Баланс, Word…", lambda: self.save("balance")))
        top.addWidget(button("Оба, Excel…", lambda: self.save("xlsx")))
        v.addLayout(top)
        self.warn = label("", "", True)
        v.addWidget(self.warn)
        self.t_flow = Table(water.FLOW_HEAD, [150, 76, 88, 88, 88, 84, 64, 64, 60, 64, 64, 60])
        self.t_bal = Table(water.BAL_HEAD, [250, 100, 56, 70, 76, 76, 86, 78, 122, 112])
        for t in (self.t_flow, self.t_bal):
            t.setSelectionMode(t.SelectionMode.NoSelection)
            h = t.horizontalHeader()
            h.setDefaultAlignment(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap)
            h.setFixedHeight(46)
            h.setSectionResizeMode(0, h.ResizeMode.Stretch)
            t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            t.verticalHeader().sectionResized.connect(lambda *_, t=t: QTimer.singleShot(0, t, lambda: fit(t)))          # строки растут, когда страницу показали и стала известна ширина столбцов
        v.addWidget(self.t_flow)
        v.addWidget(label("Баланс водопотребления и водоотведения", "h2"))
        v.addWidget(self.t_bal)
        self.notes = label("", "sub", True)
        v.addWidget(self.notes)
        self.box.addWidget(self.res)
        self.box.addStretch(1)
        self.eds: dict[tuple[int, str], Edit] = {}
        self.outs: list[list[QLabel]] = []
        st.replaced.connect(self.rebuild)
        st.changed.connect(self.sync)
        self.shape: Any = None
        self.rebuild()

    # ---------------------------------------------------------------- показать
    def _shape(self) -> Any:
        d = self.st.project.data
        return d["cons"]["mode"], len(d["consumers"]), [z["n"] for z in d["zones"]], [(c.get("type"), bool(c.get("norm"))) for c in d["consumers"]], len(self.ref())

    def ref(self) -> dict[str, dict]:
        return {a["name"]: a for a in self.st.norms.data["consumers"]["value"]}

    def edit_of(self, key: str) -> Edit | None:
        """Поле строки по ключу cons0.u; new0.u — строки ещё нет, она добавляется для этой зоны."""
        if key.startswith("new"):
            self.add(int(key[3:].split(".")[0]))
            return self.eds[(len(self.st.project.data["consumers"]) - 1, "u")]
        m = re.fullmatch(r"cons(\d+)\.(\w+)", key)
        return self.eds.get((int(m[1]), m[2])) if m else None

    def sync(self) -> None:
        if self.shape != self._shape():
            self.rebuild()
            return
        for (i, k), e in self.eds.items():                     # значение могли вписать в журнале или над схемой
            v = self.st.project.data["consumers"][i].get(k)
            if e.value != v and not e.w.hasFocus():
                e.put(v)
        self.results()

    def results(self) -> None:
        r = self.st.result
        t = r.x.get("water")
        self.res.setVisible(t is not None)
        if t is None:
            return
        used = {g.key: g for g in r.gaps}
        for (i, k), e in self.eds.items():
            g = used.get(f"cons{i}.{k}")
            if k != "type" and k != "zone":
                e.w.setPlaceholderText(g.used.split(" — ")[0] if g else "все" if k == "u_hr" else "")
            set_st(e.w, "miss" if g and g.hard else "")
        for a, row in zip(t.lines, self.outs, strict=False):
            f = a.flow["tot"]
            for w, s in zip(row, (fmt(f.q_s / LS, 3) if f.q_s else "—", fmt(f.q_hr / M3H) if f.q_hr else "—", fmt(f.q_day * 86400)), strict=True):
                w.setText(s)
        self.t_flow.fill(water.flow_rows(t))
        self.t_bal.fill(water.balance_rows(t))
        fit(self.t_flow)
        fit(self.t_bal)
        hard = [g for g in r.missing if gaps.page_of(g.key) == "cons"]
        self.warn.setVisible(bool(hard))
        self.warn.setText("Числа условные, не хватает: " + "; ".join(f"{g.title} ({g.used})" for g in hard[:4]))
        self.warn.setStyleSheet(f"color: {C.ERR}")
        self.notes.setText("\n".join("• " + s for s in water.notes(t)))

    def rebuild(self) -> None:
        self.shape = self._shape()
        d = self.st.project.data
        self.card.setVisible(d["cons"]["mode"] == "list")
        clear(self.grid)
        self.eds, self.outs = {}, []
        g = self.grid
        heads = [("Потребитель", ""), ("Зона", ""), ("Количество", ""), ("В час макс.", CONS_F["u_hr"].help), ("Приборов", CONS_F["n"].help), ("л/с", "Секундный расход строки"), ("м³/ч", "Наибольший часовой расход строки"), ("м³/сут", "Суточный расход строки")]
        for j, (t, tip) in enumerate(heads):
            q = label(t, "sub")
            q.setToolTip(tip)
            g.addWidget(q, 0, j)
        g.setColumnStretch(0, 1)
        ref = self.ref()
        for i, c in enumerate(d["consumers"]):
            a = ref.get(c.get("type"), {})
            day = bool(a.get("mode"))
            for j, (k, f) in enumerate((("type", F("type", "", "choice", options=[(n, n) for n in ref])), ("zone", F("zone", "", "choice", options=[(z["n"], str(z["n"])) for z in d["zones"]])), ("u", CONS_F["u"]), ("u_hr", CONS_F["u_hr"]), ("n", CONS_F["n"]))):
                e = Edit(f, key=f"cons{i}.{k}")
                if k == "type":
                    e.box = TypeBox(e, list(ref.values()))             # ссылка нужна: сигнал сам объект не удержит
                e.put(c.get(k))
                if k == "type":
                    e.setMinimumWidth(250)
                    e.w.lineEdit().setCursorPosition(0)
                else:
                    e.setFixedWidth(62 if k == "zone" else 78)
                if k in ("u_hr", "n") and day:                       # полив и бассейн — только сутки
                    e.w.setEnabled(False)
                e.changed.connect(lambda v, c=c, k=k: self.put(c, k, v))
                self.eds[(i, k)] = e
                if k == "u":
                    cell = QWidget()
                    h = QVBoxLayout(cell)
                    h.setContentsMargins(0, 0, 0, 0)
                    h.setSpacing(0)
                    h.addWidget(e)
                    h.addWidget(label(a.get("per", ""), "tiny"))
                    g.addWidget(cell, i + 1, j)
                else:
                    g.addWidget(e, i + 1, j, Qt.AlignmentFlag.AlignTop)
            row = [label("—"), label("—"), label("—")]
            for j, w in enumerate(row):
                w.setMinimumWidth(52)
                w.setFixedHeight(30)
                g.addWidget(w, i + 1, 5 + j, Qt.AlignmentFlag.AlignTop)
            self.outs.append(row)
            house = a.get("cat") == "Жильё"
            if house or "блюдо" in a.get("per", ""):
                g.addWidget(button("Посчитать…", lambda i=i, house=house: self.helper(i, not house)), i + 1, 8, Qt.AlignmentFlag.AlignTop)
            g.addWidget(button("Нормы" + (" ✎" if c.get("norm") else "…"), lambda c=c: self.norm(c)), i + 1, 9, Qt.AlignmentFlag.AlignTop)
            b = IconButton("x", "Убрать строку", lambda i=i: self.drop(i))
            g.addWidget(b, i + 1, 10, Qt.AlignmentFlag.AlignTop)
        low = QHBoxLayout()
        low.addWidget(button("Добавить потребителей", self.add))
        b = button("Вставить из Excel…", self.paste)
        b.setToolTip("Скопируйте в Excel столбцы «название» и «количество», нажмите сюда")
        low.addWidget(b)
        low.addStretch(1)
        g.addLayout(low, len(d["consumers"]) + 1, 0, 1, 8)
        self.results()

    # ---------------------------------------------------------------- правки
    def put(self, c: dict, k: str, v: Any) -> None:
        c[k] = v
        self.st.touch()

    def add(self, zone: int = 0) -> None:
        d = self.st.project.data
        last = d["consumers"][-1] if d["consumers"] else {"type": self.st.norms.data["consumers"]["value"][0]["name"]}
        d["consumers"].append({"type": last["type"], "zone": d["zones"][zone]["n"] if d["zones"] else 1, "u": None, "n": None})
        self.st.touch()
        self.rebuild()
        self.eds[(len(d["consumers"]) - 1, "type")].w.setFocus()

    def paste(self) -> None:
        """Строки таблицы из буфера обмена. Ничего не записывается, пока не нажато «Добавить»."""
        d = self.st.project.data
        items = paste.rows(QGuiApplication.clipboard().text(), list(self.ref()), [z["n"] for z in d["zones"]])
        dlg = PasteDialog(items, list(self.ref().values()), [z["n"] for z in d["zones"]], self)
        if dlg.exec() and dlg.items:
            paste.add(self.st.project, dlg.items)
            self.st.touch()
            self.rebuild()

    def drop(self, i: int) -> None:
        del self.st.project.data["consumers"][i]
        self.st.touch()
        self.rebuild()

    def helper(self, i: int, food: bool) -> None:
        dlg = (FoodDialog if food else HouseDialog)(self)
        if dlg.exec():
            self.st.project.data["consumers"][i].update(dlg.result_)
            self.st.touch()
            self.rebuild()

    def save(self, kind: str) -> None:
        self.st.flush()
        r, p = self.st.result, self.st.project.on(self.st.result.data)
        name, ext = docs.WATER_FILES.get(kind, "Расчёт расходов и баланс"), "xlsx" if kind == "xlsx" else "docx"
        s, _ = QFileDialog.getSaveFileName(self, name, f"{docs.safe(self.st.project.data['obj']['code'] or '')} {name}.{ext}".strip(), "Excel (*.xlsx)" if ext == "xlsx" else "Word (*.docx)")
        if not s:
            return
        try:
            if ext == "docx":
                water_forms.docx(water_forms.make(p, r.x["water"], kind), Path(s))
            else:
                water_forms.xlsx(p, r.x["water"], Path(s))
        except OSError as e:
            QMessageBox.critical(self, "Файл не записан", f"{s}: {e.strerror or e}")
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(s))

    def norm(self, c: dict) -> None:
        base = next((a for a in self.st.norms.data["consumers"]["value"] if a["name"] == c["type"]), {})
        dlg = QDialog(self)
        dlg.setWindowTitle("Нормы и название этой строки")
        v = QVBoxLayout(dlg)
        v.addWidget(label("Пусто — значение из справочника. Своё значение действует только в этом проекте.", "sub", True))
        g = QGridLayout()
        v.addLayout(g)
        eds = {}
        for i, (k, t) in enumerate(CONS_NORM):
            e = Edit(F(k, t))
            e.put((c.get("norm") or {}).get(k))
            g.addWidget(label(t), i, 0)
            g.addWidget(e, i, 1)
            g.addWidget(label(f"справочник: {fmt(base.get(k), 3, True)}", "sub"), i, 2)
            eds[k] = e
        own_name = Edit(CONS_F["name"])
        own_name.put(c.get("name"))
        g.addWidget(label("Название в документах"), len(CONS_NORM), 0)
        g.addWidget(own_name, len(CONS_NORM), 1, 1, 2)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec():
            own = {k: e.value for k, e in eds.items() if e.value is not None}
            c["norm"] = own
            c["name"] = own_name.value
            self.st.touch()
            self.rebuild()


class PasteDialog(QDialog):
    """Что нашлось в буфере: сомнительные строки подсвечены, тип и количество можно поправить."""

    def __init__(self, items: list[paste.Row], ref: list[dict], zones: list[Any], parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle("Вставка потребителей из Excel")
        self.items = items
        v = QVBoxLayout(self)
        bad = sum(not a.sure for a in items)
        v.addWidget(label((f"Найдено строк: {len(items)}." + (f" Проверьте выделенные: {bad}." if bad else " Все сопоставлены с нормами.")) if items else
                          "В буфере обмена нет таблицы. Скопируйте в Excel столбцы «название» и «количество» (можно ещё «зона» и «приборов») и нажмите кнопку снова.", "sub", True))
        g = QGridLayout()
        for j, t in enumerate(("В вашей таблице", "Норма в программе", "Количество", "Приборов", "Зона", "") if items else ()):
            g.addWidget(label(t, "sub"), 0, j)
        for i, a in enumerate(items, 1):
            g.addWidget(label(a.text, "", True), i, 0)
            e = Edit(F("type", "", "choice", options=[(c["name"], c["name"]) for c in ref]))
            e.box = TypeBox(e, ref)
            e.put(a.type)
            e.setMinimumWidth(320)
            set_st(e.w, "" if a.sure else "miss")
            e.changed.connect(lambda x, a=a, e=e: (setattr(a, "type", x), set_st(e.w, "")))
            g.addWidget(e, i, 1)
            for j, (k, f) in enumerate((("u", CONS_F["u"]), ("n", CONS_F["n"]), ("zone", F("zone", "", "choice", options=[(z, str(z)) for z in zones]))), 2):
                q = Edit(f)
                q.put(getattr(a, k))
                q.setFixedWidth(84)
                set_st(q.w, "miss" if k == "u" and a.u is None else "")
                q.changed.connect(lambda x, a=a, k=k: setattr(a, k, x))
                g.addWidget(q, i, j)
            b = QCheckBox("взять")
            b.setChecked(True)
            b.toggled.connect(lambda on, a=a: self.items.append(a) if on else self.items.remove(a))
            g.addWidget(b, i, 5)
        v.addLayout(g)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Добавить")
        bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(items))
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)


class Ask(QDialog):
    """Маленький помощник: поля слева, итог внизу обновляется сразу."""

    def __init__(self, title: str, text: str, fields: list[tuple[F, Any]], parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.result_: dict[str, Any] = {}
        v = QVBoxLayout(self)
        v.addWidget(label(text, "sub", True))
        g = QGridLayout()
        v.addLayout(g)
        self.eds: dict[str, Edit] = {}
        for i, (f, val) in enumerate(fields):
            e = Edit(f)
            e.put(val)
            e.changed.connect(lambda _: self.count())
            g.addWidget(label(f.title), i, 0)
            g.addWidget(e, i, 1)
            self.eds[f.key] = e
        self.out = label("", "h2", True)
        v.addWidget(self.out)
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setText("Подставить")
        self.bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Отмена")
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        v.addWidget(self.bb)
        self.setMinimumWidth(430)
        self.count()

    def v(self, k: str) -> float:
        return self.eds[k].value or 0

    def count(self) -> None:
        self.result_, text = self.work()
        self.out.setText(text)
        self.bb.button(QDialogButtonBox.StandardButton.Ok).setEnabled(bool(self.result_))

    def work(self) -> tuple[dict[str, Any], str]:
        raise NotImplementedError


class HouseDialog(Ask):
    def __init__(self, parent: QWidget):
        super().__init__("Жители и приборы", "По квартирам: в квартире на одного жителя больше, чем комнат. Если известна площадь и норма на человека, впишите их — счёт пойдёт по площади.",
                         [*((F(f"k{i}", f"{i}-комнатных квартир" + (" и больше" if i == 4 else ""), "int"), None) for i in range(1, 5)), (F("area", "Общая площадь квартир, м²", nd=0), None), (F("per", "Площадь на человека, м²", nd=1), None),
                          (F("dev", "Приборов в квартире", "int"), 4)], parent)

    def work(self) -> tuple[dict[str, Any], str]:
        flats = [int(self.v(f"k{i}")) for i in range(1, 5)]
        u = ceil(self.v("area") / self.v("per")) if self.v("area") and self.v("per") else water.residents(flats)
        if not u:
            return {}, "Впишите число квартир или площадь"
        n = int(sum(flats) * self.v("dev"))
        return {"u": u, "n": n or None, "u_hr": None}, f"Жителей {u}" + (f", приборов {n}" if n else "")


class FoodDialog(Ask):
    def __init__(self, parent: QWidget):
        super().__init__("Условные блюда", "Блюд в час U = 2,2·n·m, в сутки U·T·ψ. Коэффициенты посадок m и неравномерности ψ — примечание к табл. А.2 СП 30.13330.2020.",
                         [(F("seats", "Посадочных мест", "int"), None), (F("kind", "Предприятие", "choice", options=[(k, k) for k in water.SEATS]), next(iter(water.SEATS))), (F("T", "Часов работы"), 12), (F("n", "Приборов", "int"), None)], parent)

    def work(self) -> tuple[dict[str, Any], str]:
        if not self.v("seats") or not self.v("T"):
            return {}, "Впишите число мест и часы работы"
        m, psi = water.SEATS[self.eds["kind"].value]
        day, hour = water.dishes(self.v("seats"), m, self.v("T"), psi)
        return {"u": day, "u_hr": hour, **({"n": int(self.v("n"))} if self.v("n") else {})}, f"Блюд в сутки {day}, в час {hour}"


TWO = 960                          # с этой ширины поля зоны стоят в два столбца


class ZonesPage(Page):
    def __init__(self, st: State):
        super().__init__("Зоны водоснабжения", "Щёлкните зону на доме — справа её поля; границу зон тяните мышью. Отметки — от 0,000.")
        self.st = st
        self.b_add = button("+", self.add)
        self.b_add.setToolTip("Добавить зону, всего до четырёх")
        self.b_add.setAccessibleName("Добавить зону")
        self.sel = 0                                           # зона, поля которой открыты
        self.card = QFrame()
        self.card.setObjectName("card")
        h = QHBoxLayout(self.card)
        h.setContentsMargins(10, 10, 16, 12)
        h.setSpacing(12)
        self.house = Building(st)
        self.house.moved.connect(self.bounds)
        self.house.picked.connect(self.pick)
        h.addWidget(self.house, 0, Qt.AlignmentFlag.AlignTop)
        v = QVBoxLayout()
        v.setSpacing(6)
        self.tabs = QHBoxLayout()
        self.tabs.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(4)
        top.addLayout(self.tabs)
        top.addWidget(self.b_add)
        top.addStretch(1)
        self.b_seg = button("", lambda: self.segments(self.st.project.data["zones"][self.sel]), "link")
        self.b_seg.setToolTip("Участки сети до диктующего прибора: длина, DN, местные сопротивления")
        self.b_del = button("Удалить", lambda: self.drop(self.sel))
        self.b_del.setToolTip("Удалить открытую зону")
        top.addWidget(self.b_del)
        v.addLayout(top)
        self.about = label("", "sub", True)
        v.addWidget(self.about)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        v.addLayout(self.grid)
        v.addWidget(self.b_seg, 0, Qt.AlignmentFlag.AlignLeft)
        v.addStretch(1)
        h.addLayout(v, 1)
        self.box.addWidget(self.card)
        self.regs = label("", "sub", True)
        self.box.addWidget(self.regs)
        self.net = HousePanel(st)
        self.box.addWidget(self.net)
        self.box.addStretch(1)
        self.live(st, self.net.fresh)
        st.replaced.connect(self.rebuild)
        st.changed.connect(self.sync)
        self.mode: Any = None
        self.two = False
        self.rebuild()

    def pick(self, i: int) -> None:
        """Открыть поля зоны."""
        self.sel = i
        self.rebuild()

    def resizeEvent(self, e: Any) -> None:
        super().resizeEvent(e)
        if self.two != (self.width() >= TWO):
            self.rebuild()

    def bounds(self, tops: list[int]) -> None:
        """Границу перетянули: этажи и отметки зон."""
        zoning.split(self.st.project, tops)
        self.st.touch()
        self.st.flush()
        self.rebuild()

    def _mode(self) -> Any:
        d = self.st.project.data
        return d["cons"]["mode"], d["gvs"]["scheme"], len(d["zones"]), fire_by_zones(d), d["net"]["on"], d["net"]["fire"]

    def sync(self) -> None:
        if self.mode != self._mode():
            self.rebuild()
            return
        for (j, k), e in self.eds.items():
            v = self.st.project.data["zones"][j].get(k)
            if e.value != v and not e.w.hasFocus():
                e.put(v)
        self.marks()

    def marks(self) -> None:
        """Что программа взяла вместо пустого, и чего не хватает."""
        self.house.refresh()
        r, d = self.st.result, self.st.project.data
        z = next((z for z in r.zones if z.idx == self.sel), None)
        a = r.data["zones"][self.sel] if z else {}
        out = [f"приборы от {elev(a['z_low'])} до {elev(a['z'])}"] if a.get("z") is not None and a.get("z_low") is not None else []
        if z:
            out += [f"нужно {fmt(z.h_req, 1)} м", f"насосы {fmt(z.group.h, 1)} м" if z.group else "насосы не нужны"]
        if z and z.h_low is not None:
            out.append(f"у нижнего прибора {fmt(z.h_low / M_PER_MPA)} МПа")
        self.about.setText("Этажи " + str(d["zones"][self.sel]["floors"] or "не заданы") + ("; " + "; ".join(out) if out else "") + ".")
        used = {g.key: g for g in r.gaps}
        out = [f"Зона {z.n}: на выходе регулятор, настройка {fmt(z.prv_set / M_PER_MPA)} МПа" for z in r.zones if z.prv] + [z.reg_text for z in r.zones if z.regs]
        self.regs.setText("Регуляторы давления (предел у прибора 0,45 МПа). " + "; ".join(out).rstrip(".") + ". Настройка и количество — на странице «Насосная»." if out else "")
        for (j, k), e in self.eds.items():
            g = used.get(f"zone{j}.{k}")
            if isinstance(e.w, QLineEdit) and e.w.isEnabled():
                e.w.setPlaceholderText(g.used.split(" — ")[0] if g else "")
                if e.w.property("st") != "bad":
                    set_st(e.w, "miss" if g and g.hard else "")

    def edit_of(self, key: str) -> Edit | None:
        m = re.fullmatch(r"zone(\d+)\.(\w+)", key)
        if m and int(m[1]) != self.sel and int(m[1]) < len(self.st.project.data["zones"]):
            self.pick(int(m[1]))
        return self.eds.get((int(m[1]), m[2])) if m else None

    def rebuild(self) -> None:
        d = self.st.project.data
        self.mode = self._mode()
        self.eds: dict[tuple[int, str], Edit] = {}
        ready, closed, fire = d["cons"]["mode"] == "ready", d["gvs"]["scheme"] == "closed", fire_by_zones(d)
        clear(self.grid)
        clear(self.tabs)
        self.two = self.width() >= TWO
        j = self.sel = min(self.sel, len(d["zones"]) - 1)
        self.house.sel = j
        for i, z in enumerate(d["zones"]):
            b = QPushButton(f"Зона {z['n']}" if self.two or len(d["zones"]) < 3 else str(z["n"]))
            b.setAccessibleName(f"Зона {z['n']}")
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setChecked(i == j)
            b.clicked.connect(lambda _, i=i: self.pick(i))
            self.tabs.addWidget(b)
        z = d["zones"][j]
        self.b_seg.setText(f"Потери по участкам сети: {len(z['segments']) or 'не заданы'}…")
        self.b_del.setVisible(len(d["zones"]) > 1)
        g = self.grid
        shown = [f for f in ZONE if not (f.key in READY_ZONE and not ready or f.key == "h_h" and not closed or f.key in FIRE_ZONE and not fire)]
        half = -(-len(shown) // 2) if self.two else len(shown)
        for r, f in enumerate(shown):
            must = f.required or f.key == "q_s" and len(d["zones"]) > 1
            auto = bool(d["net"]["on"] and (f.key in ("h_c", "h_h") or f.key == "h_pk_net" and d["net"]["fire"]))          # потери даст схема дома
            need = must and not auto
            t = label(f.title + (" *" if need else ""))
            t.setToolTip(f.help)
            t.setWordWrap(True)
            e = Edit(f if self.two or f.unit != "head" else replace(f, unit="len"), key=f"zone{j}.{f.key}")          # в узкой карточке — только метры
            e.put(z.get(f.key))
            e.setMinimumWidth(110)
            self.eds[(j, f.key)] = e
            why = "по участкам" if f.key in ("h_c", "h_h") and any(s["sys"] == ("c" if f.key == "h_c" else "h") for s in z["segments"]) else "по схеме" if auto else ""
            if why:
                e.w.setEnabled(False)
                e.w.setText("")
                e.w.setPlaceholderText(why)
                need = False
            set_st(e.w, "miss" if need and z.get(f.key) in (None, "") else "")
            e.changed.connect(lambda v, k=f.key, e=e, need=need: self.put(z, k, v, e, need))
            c = 2 * (r // half)
            g.addWidget(t, r % half, c)
            g.addWidget(e, r % half, c + 1)
        g.setColumnStretch(0, int(not self.two))
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, int(self.two))
        self.b_add.setEnabled(len(d["zones"]) < 4)
        self.marks()

    def put(self, z: dict, k: str, v: Any, e: Edit, need: bool) -> None:
        if k == "n":
            for c in self.st.project.data["consumers"]:
                if c["zone"] == z["n"]:
                    c["zone"] = v
        z[k] = v
        set_st(e.w, "miss" if need and v in (None, "") else "")
        self.st.touch()

    def add(self) -> None:
        zs = self.st.project.data["zones"]
        zs.append(new_zone(max((z["n"] or 0) for z in zs) + 1))
        self.sel = len(zs) - 1
        self.st.touch()
        self.rebuild()

    def drop(self, j: int) -> None:
        p = self.st.project
        del p.data["zones"][j]
        for box in (p.over, p.selection, p.elements, p.shifts):          # ключи следующих зон сдвигаются — ручные правки зон сбрасываем
            for k in list(box):
                m = re.search(r"(?:^|:)zone(\d+)", k)
                if m and int(m[1]) >= j:
                    del box[k]
        self.st.touch()
        self.rebuild()

    def segments(self, z: dict) -> None:
        dlg = SegDialog(z, self)
        if dlg.exec():
            z["segments"] = dlg.rows
            self.st.touch()
            self.rebuild()


class SegDialog(QDialog):
    def __init__(self, z: dict, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(f"Зона {z['n']}: участки до диктующего прибора")
        self.resize(860, 380)
        self.rows = [dict(s) for s in z["segments"]]
        v = QVBoxLayout(self)
        v.addWidget(label("Δh = (λ·L/d + Σζ)·v²/2g. Если участки заданы, потери числом для этой сети не используются.", "sub", True))
        self.g = QGridLayout()
        v.addLayout(self.g)
        v.addStretch(1)
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        v.addWidget(self.bb)
        self.draw()

    def draw(self) -> None:
        clear(self.g)
        for j, f in enumerate(SEG):
            self.g.addWidget(label(f.title, "sub"), 0, j)
        for i, s in enumerate(self.rows):
            for j, f in enumerate(SEG):
                e = Edit(f)
                e.put(s.get(f.key))
                e.changed.connect(lambda v, s=s, k=f.key: s.__setitem__(k, v))
                self.g.addWidget(e, i + 1, j)
            self.g.addWidget(button("Убрать", lambda i=i: self.drop(i)), i + 1, len(SEG))
        b = QPushButton("Добавить участок")
        b.clicked.connect(self.add)
        self.g.addWidget(b, len(self.rows) + 1, 0, 1, 2)

    def add(self) -> None:
        last = self.rows[-1] if self.rows else {}
        self.rows.append({"l": None, "dn": None, "mat": last.get("mat", "Сталь оцинкованная"), "zeta": 0.0, "q": None, "sys": last.get("sys", "c")})
        self.draw()

    def drop(self, i: int) -> None:
        del self.rows[i]
        self.draw()
