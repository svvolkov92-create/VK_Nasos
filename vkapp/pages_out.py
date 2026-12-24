"""Страницы результата: расчёт, подбор, схема, журнал, документы."""
from __future__ import annotations

import html
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QScrollArea, QSplitter, QTabBar, QTextBrowser, QVBoxLayout, QWidget

from vkcore import docs
from vkcore.charts import pump_chart
from vkcore.result import ERROR, INFO, WARN, Option
from vkcore.scheme import El
from vkcore.ugo import SYMS
from vkcore.units import M3H, UNITS, fmt, parse

from .state import State
from .style import ACC_INK, ERR, MUT, OK, WRN
from .view import SchemeView
from .widgets import Combo, Page, Table, button, label, set_st

log = logging.getLogger("vk")
LEVEL = {ERROR: ERR, WARN: WRN, INFO: MUT}


class CalcPage(Page):
    def __init__(self, st: State):
        super().__init__("Расчёт", "Любое рассчитанное значение можно заменить: впишите число в столбец «Принято». Очистите поле, чтобы вернуть расчёт. Ручной ввод попадает в отчёт.", False)
        self.st = st
        sp = QSplitter(Qt.Orientation.Vertical)
        area = QScrollArea()
        area.setWidgetResizable(True)
        self.body = QWidget()
        self.body.setObjectName("body")
        self.grid = QGridLayout(self.body)
        self.grid.setHorizontalSpacing(14)
        self.grid.setVerticalSpacing(4)
        self.grid.setColumnStretch(4, 1)
        area.setWidget(self.body)
        sp.addWidget(area)
        self.text = QTextBrowser()
        sp.addWidget(self.text)
        sp.setSizes([330, 330])
        self.box.addWidget(sp, 1)
        self.keys: list[str] = []
        self.rows: dict[str, tuple[QLabel, QLineEdit]] = {}
        st.changed.connect(self.refresh)

    def refresh(self) -> None:
        r = self.st.result
        keys = [v.key for v in r.vals]
        if keys != self.keys:
            from .pages_in import clear
            clear(self.grid)
            self.keys, self.rows, sec, n = keys, {}, "", 1
            for j, t in enumerate(("", "По расчёту", "Принято")):
                self.grid.addWidget(label(t, "sub"), 0, j)
            for v in r.vals:
                if v.section != sec:
                    sec = v.section
                    self.grid.addWidget(label(sec, "h2"), n, 0, 1, 4)
                    n += 1
                unit = next(iter(UNITS[v.fam]))
                a, e = label("", "sub"), QLineEdit()
                e.setFixedWidth(110)
                e.editingFinished.connect(lambda k=v.key, e=e: self.put(k, e))
                self.grid.addWidget(label(v.title), n, 0)
                self.grid.addWidget(a, n, 1)
                self.grid.addWidget(e, n, 2)
                self.grid.addWidget(label(unit, "sub"), n, 3)
                self.rows[v.key] = (a, e)
                n += 1
            self.grid.setRowStretch(n, 1)
        for v in r.vals:
            k = next(iter(UNITS[v.fam].values()))
            a, e = self.rows[v.key]
            a.setText(fmt(v.computed / k, v.nd) if v.computed is not None else "—")
            if not e.hasFocus():
                e.setText(fmt(v.value / k, v.nd) if v.value is not None else "")
            set_st(e, "man" if v.manual else "")
        out, sec = [], ""
        for s in r.steps:
            if s.section != sec:
                sec = s.section
                out.append(f"<h3 style='margin:12px 0 4px'>{html.escape(sec)}</h3>")
            e = html.escape
            out.append(f"<p style='margin:5px 0'><b>{e(s.title)}</b><br><span style='color:{MUT}'>{e(s.formula)}</span><br>{e(s.subst)} = <b style='color:{ACC_INK}'>{e(s.result)}</b>"
                       + (f" <span style='color:{MUT}'>[{e(s.ref)}]</span>" if s.ref else "") + (f"<br><i style='color:{MUT}'>{e(s.note)}</i>" if s.note else "") + "</p>")
        pos = self.text.verticalScrollBar().value()
        self.text.setHtml("".join(out) or "Расчёт появится, когда будут заполнены обязательные поля. Чего не хватает — на странице «Журнал проверок».")
        self.text.verticalScrollBar().setValue(pos)

    def put(self, key: str, e: QLineEdit) -> None:
        v = next((a for a in self.st.result.vals if a.key == key), None)
        if v is None:
            return
        k = next(iter(UNITS[v.fam].values()))
        t = e.text().strip()
        p = self.st.project
        if not t:
            if p.over.pop(key, None) is not None:
                self.st.touch()
            else:
                e.setText(fmt((v.value or 0) / k, v.nd))
            return
        if t == fmt((v.value or 0) / k, v.nd):
            return
        try:
            p.over[key] = parse(t) * k
        except ValueError:
            e.setText(fmt((v.value or 0) / k, v.nd))
            return
        self.st.touch()


class SelectPage(Page):
    def __init__(self, st: State):
        super().__init__("Подбор оборудования", "Сверху — подходящие варианты, ниже — отклонённые с причиной. Насосы без кривой Q–H проверяйте по графику изготовителя.", False)
        self.st = st
        sp = QSplitter()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(lambda _: self.show_pos())
        sp.addWidget(self.list)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 0, 0, 0)
        self.head = label("", "h2", True)
        v.addWidget(self.head)
        self.need = label("", "sub", True)
        v.addWidget(self.need)
        row = QHBoxLayout()
        self.b_pick = button("Выбрать этот вариант", self.pick, "pri")
        self.b_auto = button("Вернуть выбор программы", self.auto)
        self.only = QCheckBox("только подходящие")
        self.only.toggled.connect(lambda _: self.show_pos())
        for a in (self.b_pick, self.b_auto, self.only):
            row.addWidget(a)
        row.addStretch(1)
        v.addLayout(row)
        self.t = Table(["", "Изготовитель", "Марка", "DN", "Рабочая точка", "Запас", "N, кВт", "Вывод"], [26, 105, 135, 44, 150, 64, 60, 200], 7)
        self.t.itemSelectionChanged.connect(self.chart)
        self.t.itemDoubleClicked.connect(lambda _: self.pick())
        v.addWidget(self.t, 1)
        self.pic = QLabel()
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.pic)
        sp.addWidget(w)
        sp.setSizes([230, 800])
        self.box.addWidget(sp, 1)
        self.shown: list[Option] = []
        st.changed.connect(self.refresh)

    def go(self, key: str) -> None:
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == key:
                self.list.setCurrentRow(i)

    def refresh(self) -> None:
        cur = self.key()
        self.list.blockSignals(True)
        self.list.clear()
        for q in self.st.result.positions.values():
            c = q.chosen
            it = QListWidgetItem(f"{q.title}\n{(c.rec['maker'] + ' ' + c.rec['model']) if c else 'не подобрано'}{' · выбор инженера' if q.by_user else ''}")
            it.setData(Qt.ItemDataRole.UserRole, q.key)
            self.list.addItem(it)
        self.list.blockSignals(False)
        if self.list.count():
            self.list.setCurrentRow(0)
            if cur:
                self.go(cur)
        self.show_pos()

    def key(self) -> str | None:
        it = self.list.currentItem()
        return it.data(Qt.ItemDataRole.UserRole) if it else None

    def show_pos(self) -> None:
        q = self.st.result.positions.get(self.key() or "")
        for a in (self.b_pick, self.b_auto, self.only):
            a.setEnabled(q is not None)
        if q is None:
            self.head.setText("Подбор появится после расчёта")
            self.need.setText("")
            self.t.setRowCount(0)
            self.pic.clear()
            return
        self.head.setText(q.title)
        n = q.need
        pump = q.kind == "pump"
        self.need.setText(f"Требуется на группу: {fmt(n['q'] / M3H, 1)} м³/ч ({fmt(n['q'] * 1e3)} л/с), {fmt(n['h'], 1)} м. На один насос: {fmt(n['q'] / n['n_work'] / M3H, 1)} м³/ч" if pump else
                          f"Среднечасовой {fmt(n['q_avg'] / M3H)} м³/ч, секундный {fmt(n['q_max'] * 1e3)} л/с, при пожаре {fmt(n['q_fire'] * 1e3)} л/с, минимальный {fmt(n['q_min'] / M3H, 3)} м³/ч")
        ch = q.chosen
        self.shown = [o for o in q.options if o.ok or not self.only.isChecked()]
        if ch and not any(o.rec.get("id") == ch.rec.get("id") for o in self.shown):
            self.shown.insert(0, ch)
        rows, colors, cur = [], {}, 0
        for i, o in enumerate(self.shown):
            m, r = o.metrics, o.rec
            sel = ch is not None and r.get("id") == ch.rec.get("id") and r["model"] == ch.rec["model"]
            if sel:
                cur = i
            if pump:
                pt = m.get("point")
                point = f"{fmt(pt[0] / M3H, 1)} м³/ч; {fmt(pt[1], 1)} м" + (f"; {fmt(m['ratio'] * 100, 0)} %" if m.get("ratio") else "") if pt else ("номинал " + fmt(r.get("q"), 1) + "; " + fmt(r.get("h"), 1) if not r.get("qh") else "—")
                mar = fmt(m["margin"] * 100, 0) + " %" if m.get("margin") is not None else "—"
                z = m.get("zone")
                verdict = "; ".join(o.reasons) if not o.ok else ("подходит" if r.get("qh") else "проверить по графику изготовителя") + (f"; вне рекомендуемой зоны: {fmt(z * 100, 0)} % номинала" if z and not 0.5 <= z <= 1.15 else "")
            else:
                point, mar = f"потери {fmt(m['dh'])} м; пожар {fmt(m['dh_fire'])} м", "—"
                verdict = "; ".join(o.reasons) if not o.ok else "; ".join(["подходит"] + (["пожарный расход — через обводную линию"] if not m["fire_ok"] else []) + (["мин. расход ниже Qmin"] if m["low"] else []))
            rows.append(["●" if sel else "", r["maker"], r["model"] + ("" if r.get("verified") else " *"), fmt(r.get("dn"), 0), point, mar, fmt(r.get("n"), 2, True) if pump else "", verdict])
            colors[i] = OK if sel else "#1b1a18" if o.ok else "#8f8a82"
        self.t.fill(rows, colors, list(range(len(rows))), keep=False)
        self.t.horizontalHeaderItem(2).setToolTip("* — запись базы не проверена")
        if rows:
            self.t.selectRow(cur)
        self.chart()

    def chart(self) -> None:
        q, i = self.st.result.positions.get(self.key() or ""), self.t.current()
        g = next((a for a in self.st.result.groups if q and a.key == q.key), None)
        if g is None or i is None or i >= len(self.shown) or not self.shown[i].rec.get("qh"):
            self.pic.clear()
            self.pic.setText("" if g is None else "Кривой Q–H в базе нет")
            return
        from dataclasses import replace
        o = self.shown[i]
        px = QPixmap()
        px.loadFromData(pump_chart(replace(g, point=o.metrics.get("point"), ratio=o.metrics.get("ratio")), o.rec, 1))
        self.pic.setPixmap(px.scaledToHeight(min(270, max(180, self.height() // 3)), Qt.TransformationMode.SmoothTransformation))

    def pick(self) -> None:
        k, i = self.key(), self.t.current()
        if k is not None and i is not None:
            self.st.project.selection[k] = dict(self.shown[i].rec)
            self.st.touch()

    def auto(self) -> None:
        if self.st.project.selection.pop(self.key() or "", None):
            self.st.touch()


class SchemePage(Page):
    ask_select = Signal(str)

    def __init__(self, st: State):
        super().__init__("Состав схемы", "Щёлкните элемент на чертеже справа: его можно убрать, заменить марку или добавить элемент после него. Схема и спецификация меняются вместе.", False)
        self.st, self.el = st, None
        card = QFrame()
        card.setObjectName("card")
        g = QGridLayout(card)
        g.setContentsMargins(16, 12, 16, 14)
        self.head = label("Элемент не выбран", "h2", True)
        g.addWidget(self.head, 0, 0, 1, 3)
        self.eds: dict[str, QLineEdit] = {}
        for i, (k, t) in enumerate((("model", "Марка"), ("maker", "Изготовитель"), ("mass", "Масса, кг"), ("note", "Примечание")), 1):
            e = QLineEdit()
            e.editingFinished.connect(lambda k=k: self.put(k))
            g.addWidget(label(t), i, 0)
            g.addWidget(e, i, 1, 1, 2)
            self.eds[k] = e
        self.all = QCheckBox("применить ко всем элементам этой позиции")
        self.all.setChecked(True)
        g.addWidget(self.all, 5, 1, 1, 2)
        self.b_del, self.b_sel = button("Убрать из схемы", self.remove), button("Открыть подбор", self.to_select)
        g.addWidget(self.b_del, 6, 1)
        g.addWidget(self.b_sel, 6, 2)
        self.add_kind = Combo()
        for n in ("KRAN", "ZATVOR", "ZADVIZHKA", "KLAPAN_OBR", "FILTR", "SCHETCHIK", "REG_DAVL", "VSTAVKA", "MANOMETR", "DATCHIK"):
            self.add_kind.addItem(SYMS[n].title, n)
        self.b_add = button("Добавить после", self.add)
        g.addWidget(self.add_kind, 7, 1)
        g.addWidget(self.b_add, 7, 2)
        self.box.addWidget(card)
        self.box.addWidget(label("Правки состава", "h2"))
        self.list = QListWidget()
        self.box.addWidget(self.list, 1)
        self.box.addWidget(button("Отменить выбранную правку", self.restore), alignment=Qt.AlignmentFlag.AlignLeft)
        self.box.addWidget(label("Спецификация", "h2"))
        self.spec = Table(["Поз.", "Наименование", "Марка", "Кол."], [40, 260, 110, 44], 1)
        self.box.addWidget(self.spec, 2)
        st.changed.connect(self.refresh)
        self.pick(None)

    def pick(self, e: El | None) -> None:
        self.el = e
        on = e is not None and bool(e.name)
        for w in (*self.eds.values(), self.all, self.b_del, self.add_kind, self.b_add):
            w.setEnabled(on)
        self.b_sel.setVisible(on and bool(e.params.get("position") in self.st.result.positions))
        if not on:
            self.head.setText("Элемент не выбран")
            for w in self.eds.values():
                w.clear()
            return
        assert e is not None
        self.head.setText(f"Поз. {e.pos}. {e.name}")
        for k, w in self.eds.items():
            v = getattr(e, k)
            w.setText(fmt(v, 2, True) if isinstance(v, (int, float)) else v or "")
        locked = bool(e.params.get("position") in self.st.result.positions)
        for k in ("model", "maker"):
            self.eds[k].setEnabled(not locked)
            self.eds[k].setToolTip("Марка меняется на странице «Подбор»" if locked else "")

    def refresh(self) -> None:
        s = self.st.result.scheme
        self.pick(s.el(self.el.key) if s and self.el else None)
        p = self.st.project
        self.list.clear()
        for k, v in p.elements.items():
            what = "убран" if v.get("removed") else ", ".join(str(a) for a in v.values() if a not in (None, ""))
            it = QListWidgetItem(f"{v.get('title') or k}: {what}")
            it.setData(Qt.ItemDataRole.UserRole, ("e", k))
            self.list.addItem(it)
        for a in p.added:
            it = QListWidgetItem(f"Добавлен: {SYMS[a['block']].title}")
            it.setData(Qt.ItemDataRole.UserRole, ("a", a["key"]))
            self.list.addItem(it)
        self.spec.fill([[a.pos, a.name, f"{a.maker} {a.model}".strip(), fmt(a.qty, 0)] for a in s.spec] if s else [])

    def put(self, k: str) -> None:
        e, w = self.el, self.eds[k]
        if e is None:
            return
        v: Any = w.text().strip()
        old = getattr(e, k)
        if k == "mass":
            try:
                v = parse(v) if v else None
            except ValueError:
                w.setText(fmt(old, 2, True) if old else "")
                return
        if (v or None) == (old or None) or (k == "mass" and v and old and abs(v - old) < 0.005):
            return
        assert self.st.result.scheme is not None
        keys = next((r.keys for r in self.st.result.scheme.spec if e.key in r.keys), [e.key]) if self.all.isChecked() else [e.key]
        for key in keys:
            self.st.project.elements.setdefault(key, {"title": e.name})[k] = v
        self.st.touch()

    def remove(self) -> None:
        if self.el:
            p = self.st.project
            if self.el.added:
                p.added = [a for a in p.added if a["key"] != self.el.key]
            else:
                p.elements.setdefault(self.el.key, {})["removed"] = True
                p.elements[self.el.key]["title"] = self.el.name
            self.st.touch()

    def add(self) -> None:
        if self.el:
            p = self.st.project
            n = max([int(a["key"][3:]) for a in p.added], default=0) + 1
            p.added.append({"key": f"add{n}", "after": self.el.key, "block": self.add_kind.currentData(), "name": ""})
            self.st.touch()

    def restore(self) -> None:
        it = self.list.currentItem()
        if it:
            kind, k = it.data(Qt.ItemDataRole.UserRole)
            p = self.st.project
            if kind == "e":
                p.elements.pop(k, None)
            else:
                p.added = [a for a in p.added if a["key"] != k and a["after"] != k]
            self.st.touch()

    def to_select(self) -> None:
        if self.el:
            self.ask_select.emit(self.el.params["position"])


class JournalPage(Page):
    go = Signal(str)

    def __init__(self, st: State):
        super().__init__("Журнал проверок", "Ошибки запрещают выпуск. К каждому предупреждению нужен комментарий инженера — он попадёт в отчёт.", False)
        self.st = st
        row = QHBoxLayout()
        self.show_info = QCheckBox("показывать сообщения и допущения")
        self.show_info.toggled.connect(lambda _: self.refresh())
        row.addWidget(self.show_info)
        row.addStretch(1)
        row.addWidget(button("Перейти к полю", self.jump))
        self.box.addLayout(row)
        self.t = Table(["Уровень", "Проверка", "Факт", "Допустимо", "Норма", "Комментарий"], [124, 250, 170, 130, 150, 190], 1)
        self.t.itemSelectionChanged.connect(self.show_item)
        self.t.itemDoubleClicked.connect(lambda _: self.jump())
        self.box.addWidget(self.t, 1)
        self.hint = label("", "sub", True)
        self.box.addWidget(self.hint)
        r2 = QHBoxLayout()
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Комментарий к выбранному предупреждению")
        self.edit.returnPressed.connect(self.comment)
        r2.addWidget(self.edit, 1)
        r2.addWidget(button("Записать", self.comment, "pri"))
        r2.addWidget(button("Ко всем без комментария", self.comment_all))
        self.box.addLayout(r2)
        st.changed.connect(self.refresh)

    def refresh(self) -> None:
        cur = self.t.current()
        items = [c for c in self.st.result.journal if c.level != INFO or self.show_info.isChecked()]
        com = self.st.project.comments
        self.t.fill([[c.level, c.title, c.actual, c.limit, c.ref, com.get(c.code, "")] for c in items], {i: LEVEL[c.level] for i, c in enumerate(items)}, items, keep=False)
        i = next((i for i, c in enumerate(items) if cur is not None and c.code == cur.code), 0)
        if items:
            self.t.selectRow(i)
        self.show_item()

    def show_item(self) -> None:
        c = self.t.current()
        self.hint.setText(c.hint if c else "Замечаний нет.")
        self.edit.setEnabled(c is not None and c.level == WARN)
        self.edit.setText(self.st.project.comments.get(c.code, "") if c else "")

    def comment(self) -> None:
        c = self.t.current()
        if c and c.level == WARN and self.edit.text().strip() != self.st.project.comments.get(c.code, ""):
            self.st.project.comments[c.code] = self.edit.text().strip()
            self.st.touch()
            self.st.flush()
            left = self.st.result.open_warnings(self.st.project.comments)
            for i in range(self.t.rowCount()):
                it = self.t.item(i, 0).data(Qt.ItemDataRole.UserRole)
                if left and it.code == left[0].code:
                    self.t.selectRow(i)

    def comment_all(self) -> None:
        left = self.st.result.open_warnings(self.st.project.comments)
        if not left:
            return
        t, ok = QInputDialog.getMultiLineText(self, "Комментарий ко всем", f"Без комментария: {len(left)}. Текст попадёт в отчёт у каждого:\n" + "\n".join("• " + c.title for c in left[:12]))
        if ok and t.strip():
            for c in left:
                self.st.project.comments[c.code] = t.strip()
            self.st.touch()

    def jump(self) -> None:
        c = self.t.current()
        if c and c.page:
            self.go.emit(c.page)


class DocsPage(Page):
    go = Signal(str)

    def __init__(self, st: State):
        super().__init__("Документы", "Каждый выпуск — новая папка: исправленные вручную файлы не затираются. Если данные изменились, прежний выпуск помечается устаревшим.")
        self.st = st
        card = QFrame()
        card.setObjectName("card")
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 12, 16, 14)
        v.addWidget(label("Состав выпуска", "h2"))
        self.ch = {}
        for k, t in docs.KINDS.items():
            c = QCheckBox(t)
            c.setChecked(True)
            v.addWidget(c)
            self.ch[k] = c
        self.stop = label("", "", True)
        v.addWidget(self.stop)
        self.b_j = button("Открыть журнал проверок", lambda: self.go.emit("journal"))
        v.addWidget(self.b_j, alignment=Qt.AlignmentFlag.AlignLeft)
        r = QHBoxLayout()
        self.b = button("Выпустить", self.issue, "pri")
        r.addWidget(self.b)
        self.where = label("", "sub", True)
        r.addWidget(self.where, 1)
        r.addWidget(button("Папка…", self.pick_folder))
        v.addLayout(r)
        self.box.addWidget(card)
        c2 = QFrame()
        c2.setObjectName("card")
        v2 = QVBoxLayout(c2)
        v2.setContentsMargins(16, 12, 16, 14)
        v2.addWidget(label("Трубы обвязки для спецификации", "h2"))
        v2.addWidget(label("Принципиальная схема длин не содержит — впишите их сами.", "sub"))
        r = QHBoxLayout()
        self.pipe, self.len = Combo(), QLineEdit()
        self.len.setPlaceholderText("длина, м")
        self.len.setFixedWidth(100)
        r.addWidget(self.pipe, 1)
        r.addWidget(self.len)
        r.addWidget(button("Добавить", self.add_pipe))
        r.addWidget(button("Убрать", self.drop_pipe))
        v2.addLayout(r)
        self.pt = Table(["Труба", "Документ", "Длина, м"], [260, 150, 90], 0)
        self.pt.setFixedHeight(130)
        v2.addWidget(self.pt)
        self.box.addWidget(c2)
        self.box.addWidget(label("Выпуски", "h2"))
        self.t = Table(["№", "Дата", "Состояние", "Файлов", "Не заполнено", "Папка"], [36, 90, 100, 70, 100, 300], 5)
        self.t.setMinimumHeight(150)
        self.t.itemDoubleClicked.connect(lambda _: self.open())
        self.box.addWidget(self.t, 1)
        self.box.addWidget(button("Открыть папку выпуска", self.open), alignment=Qt.AlignmentFlag.AlignLeft)
        st.changed.connect(self.refresh)

    def folder(self) -> Path:
        p = self.st.project
        if self.st.cfg.get("out"):
            return Path(self.st.cfg["out"])
        return p.path.parent if p.path else Path.home() / "Documents"

    def pick_folder(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Куда выпускать документы", str(self.folder()))
        if d:
            self.st.cfg["out"] = d
            self.st.save_cfg()
            self.refresh()

    def refresh(self) -> None:
        p, r = self.st.project, self.st.result
        stop = docs.blockers(p, r)
        self.b.setEnabled(not stop)
        left = r.open_warnings(p.comments)
        stop = [s for s in stop if s.startswith("Ошибка") or not left] + ([f"Предупреждений без комментария: {len(left)}"] if left else [])
        self.b_j.setVisible(bool(stop))
        self.stop.setText(("Выпуск пока запрещён:\n" + "\n".join("• " + s for s in stop[:8]) + (f"\n…и ещё {len(stop) - 8}" if len(stop) > 8 else "")) if stop else "Замечаний нет, можно выпускать.")
        self.stop.setStyleSheet(f"color: {ERR if stop else OK}")
        self.where.setText(f"в папку {self.folder()}")
        self.t.fill([[a["n"], a["date"], "устарел" if docs.outdated(p, a) else "актуален", len(a["files"]), len(a["missing"]), a["folder"]] for a in p.issues], {i: WRN if docs.outdated(p, a) else OK for i, a in enumerate(p.issues)}, p.issues)
        self.pt.fill([[a["name"], a.get("doc", ""), fmt(a["len"], 1, True)] for a in p.pipes])
        assert self.st.db is not None
        if not self.pipe.count():
            for a in self.st.db.items("pipe"):
                self.pipe.addItem(a["name"], a)

    def add_pipe(self) -> None:
        try:
            n = parse(self.len.text())
        except ValueError:
            self.len.setFocus()
            return
        a = self.pipe.currentData()
        if n > 0 and a:
            self.st.project.pipes.append({"name": a["name"], "doc": a.get("doc") or "", "m1": a.get("m1"), "len": n})
            self.len.clear()
            self.st.touch()

    def drop_pipe(self) -> None:
        if self.st.project.pipes:
            i = self.pt.currentRow()
            del self.st.project.pipes[i if i >= 0 else -1]
            self.st.touch()

    def issue(self) -> None:
        self.st.flush()
        kinds = {k for k, c in self.ch.items() if c.isChecked()}
        if not kinds:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rec = docs.issue(self.st.project, self.st.result, self.st.norms, self.st.base, self.folder(), kinds)
        except Exception as e:
            log.exception("выпуск")
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Выпуск не выполнен", f"{e}\n\nЕсли файл открыт в другой программе, закройте его и повторите.")
            return
        QApplication.restoreOverrideCursor()
        self.st.snap()
        self.st.set_dirty(True)
        self.refresh()
        if self.st.project.path:
            self.st.save(self.st.project.path)
        t = f"Выпуск {rec['n']}: файлов {len(rec['files'])}." + (f"\nПолей без данных: {len(rec['missing'])} — список в файле «Не заполнено.txt»." if rec["missing"] else "")
        m = QMessageBox(QMessageBox.Icon.Information, "Документы выпущены", t, parent=self)
        b = m.addButton("Открыть папку", QMessageBox.ButtonRole.AcceptRole)
        m.addButton("Закрыть", QMessageBox.ButtonRole.RejectRole)
        m.exec()
        if m.clickedButton() == b:
            QDesktopServices.openUrl(QUrl.fromLocalFile(rec["folder"]))

    def open(self) -> None:
        a = self.t.current() or (self.st.project.issues[-1] if self.st.project.issues else None)
        if a:
            QDesktopServices.openUrl(QUrl.fromLocalFile(a["folder"]))


class Preview(QWidget):
    """Правая панель: живой лист и вкладки листов спецификации."""

    def __init__(self, st: State):
        super().__init__()
        self.st = st
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(8, 4, 8, 4)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.currentChanged.connect(lambda _: self.draw())
        top.addWidget(self.tabs, 1)
        self.fmt = Combo()
        for t in ("auto", "А3", "А2", "А1", "А2×3", "А0"):
            self.fmt.addItem("Формат: авто" if t == "auto" else "От " + t, t)
        self.fmt.currentIndexChanged.connect(lambda _: self.refresh())
        self.fmt.setFixedWidth(138)
        top.addWidget(self.fmt)
        self.view = SchemeView()
        top.addWidget(button("Весь лист", self.view.whole))
        v.addLayout(top)
        v.addWidget(self.view, 1)
        self.pages: list[Any] = []
        self.msg = ""
        st.changed.connect(self.refresh)

    def refresh(self) -> None:
        from vkcore import sheet
        r = self.st.result
        self.pages, self.msg = [], "Схема появится, когда будут заполнены обязательные поля.\nОсталось ошибок: " + str(r.count(ERROR))
        if r.scheme:
            try:
                self.pages = sheet.compose(self.st.project, r, self.fmt.currentData())
            except ValueError as e:
                self.msg = str(e)
        names = [("Схема " + a.fmt if a.scheme else f"Спец. {i}") for i, a in enumerate(self.pages)]
        cur = self.tabs.currentIndex()
        self.tabs.blockSignals(True)
        while self.tabs.count() > len(names):
            self.tabs.removeTab(self.tabs.count() - 1)
        for i, n in enumerate(names):
            self.tabs.setTabText(i, n) if i < self.tabs.count() else self.tabs.addTab(n)
        if 0 <= cur < len(names):
            self.tabs.setCurrentIndex(cur)
        self.tabs.blockSignals(False)
        self.draw()

    def draw(self) -> None:
        i = max(self.tabs.currentIndex(), 0)
        self.view.show_page(self.pages[i] if i < len(self.pages) else None, self.msg)
