"""Страницы результата: расчёт, подбор, схема, журнал, документы."""
from __future__ import annotations

import html
import logging
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QScrollArea, QSplitter, QTextBrowser, QVBoxLayout, QWidget

from vkcore import docs, gaps
from vkcore.result import ERROR, INFO, WARN
from vkcore.ugo import SYMS
from vkcore.units import UNITS, fmt, parse

from .fix import QuickEdit, busy, focused, refocus
from .state import State
from .style import C
from .widgets import Combo, Page, Table, button, label, set_st

log = logging.getLogger("vk")


def level_color(level: str) -> str:
    return {ERROR: C.ERR, WARN: C.WRN}.get(level, C.MUT)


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
            out.append(f"<p style='margin:5px 0'><b>{e(s.title)}</b><br><span style='color:{C.MUT}'>{e(s.formula)}</span><br>{e(s.subst)} = <b style='color:{C.ACC_INK}'>{e(s.result)}</b>"
                       + (f" <span style='color:{C.MUT}'>[{e(s.ref)}]</span>" if s.ref else "") + (f"<br><i style='color:{C.MUT}'>{e(s.note)}</i>" if s.note else "") + "</p>")
        pos = self.text.verticalScrollBar().value()
        self.text.setHtml("".join(out) or "Расчёт не выполнен. Причина — на странице «Журнал проверок».")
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


class SchemePage(Page):
    """Всё, что инженер изменил на схеме руками."""

    def __init__(self, st: State):
        super().__init__("Правки схемы", "Щёлкните элемент на схеме: в карточке его можно убрать, заменить марку или добавить элемент после него. Кнопка «Двигать» переносит узлы и подписи. Здесь — всё, что изменено руками.", False)
        self.st = st
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.box.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.b_one = button("Отменить выбранную правку", self.restore)
        self.b_all = button("Вернуть всё, что сдвинуто мышью", lambda: st.unshift())
        row.addWidget(self.b_one)
        row.addWidget(self.b_all)
        row.addStretch(1)
        self.box.addLayout(row)
        st.changed.connect(self.refresh)

    def refresh(self) -> None:
        p, s = self.st.project, self.st.result.scheme
        titles = {m.id: m.title for m in s.movs} if s else {}
        cur = self.list.currentRow()
        self.list.clear()

        def put(t: str, *data: str) -> None:
            it = QListWidgetItem(t)
            it.setData(Qt.ItemDataRole.UserRole, data)
            self.list.addItem(it)
        # одинаковая правка у нескольких элементов позиции — одна строка
        groups: dict[tuple[str, str], list[str]] = {}
        for k, v in p.elements.items():
            what = "убран" if v.get("removed") else ", ".join(str(v[a]) for a in ("maker", "model", "note") if v.get(a)) or "масса"
            groups.setdefault((str(v.get("title") or k), what), []).append(k)
        for (t, what), keys in groups.items():
            put(f"{t}: {what}" + (f" ({len(keys)} шт.)" if len(keys) > 1 else ""), "e", *keys)
        for a in p.added:
            put(f"Добавлен: {SYMS[a['block']].title}", "a", a["key"])
        for k, (dx, dy) in p.shifts.items():
            t = titles.get(k) or {"s:ind": "Основные показатели", "s:notes": "Примечания"}.get(k, k)
            put(f"Сдвинуто: {t} — {fmt(dx, 1, True)}; {fmt(dy, 1, True)} мм", "s", k)
        self.list.setCurrentRow(min(max(cur, 0), self.list.count() - 1))
        self.b_one.setEnabled(self.list.count() > 0)
        self.b_all.setEnabled(bool(p.shifts))

    def restore(self) -> None:
        it = self.list.currentItem()
        if it:
            kind, *keys = it.data(Qt.ItemDataRole.UserRole)
            p = self.st.project
            for k in keys:
                if kind == "e":
                    p.elements.pop(k, None)
                elif kind == "s":
                    p.shifts.pop(k, None)
                else:
                    p.added = [a for a in p.added if a["key"] != k and a["after"] != k]
            self.st.touch()


class JournalPage(Page):
    go = Signal(str)

    def __init__(self, st: State):
        super().__init__("Журнал проверок", "Красное закрывает выпуск. Впишите значение прямо в строку и нажмите Enter, двойной щелчок открывает поле на его странице. Предупреждению нужен комментарий, пустым полям — нет.", False)
        self.st = st
        row = QHBoxLayout()
        self.show_info = QCheckBox("показывать сообщения и допущения")
        self.show_info.toggled.connect(lambda _: self.refresh())
        row.addWidget(self.show_info)
        row.addStretch(1)
        row.addWidget(button("Открыть поле", self.jump))
        self.box.addLayout(row)
        self.t = Table(["Уровень", "Проверка", "Факт", "Исправить здесь", "Допустимо", "Норма", "Комментарий"], [142, 250, 170, 200, 120, 130, 150], 1)
        self.t.verticalHeader().setMinimumSectionSize(38)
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
        if busy(self.t):
            return
        cur, at = self.t.current(), focused(self.t)
        items = [c for c in self.st.result.journal if c.level != INFO or self.show_info.isChecked()]
        com = self.st.project.comments
        for i in range(self.t.rowCount()):
            w = self.t.cellWidget(i, 3)
            if w:
                w.hide()                                       # удаляется позже, а место занимает сразу
                self.t.removeCellWidget(i, 3)
        self.t.fill([["не хватает" if c.level == ERROR and c.code.startswith("in:") else "не заполнено" if c.soft else c.level, c.title.removeprefix("Не хватает: ").removeprefix("Не заполнено: "), c.actual, "", c.limit, c.ref, com.get(c.code, "")] for c in items],
                    {i: C.MUT if c.soft else level_color(c.level) for i, c in enumerate(items)}, items, keep=False)
        for i, c in enumerate(items):
            if c.fix and gaps.resolve(self.st.project.data, c.fix):
                w = QuickEdit(self.st, c.fix)
                w.layout().setContentsMargins(4, 2, 4, 2)
                self.t.setCellWidget(i, 3, w)
        self.t.resizeRowsToContents()
        refocus(self.t, at)
        i = next((i for i, c in enumerate(items) if cur is not None and c.code == cur.code), 0)
        if items:
            self.t.selectRow(i)
        self.show_item()

    def show_item(self) -> None:
        c = self.t.current()
        self.hint.setText(c.hint if c else "Замечаний нет.")
        self.edit.setEnabled(c is not None and c.level == WARN and not c.soft)
        self.edit.setText(self.st.project.comments.get(c.code, "") if c else "")

    def comment(self) -> None:
        c = self.t.current()
        if c and c.level == WARN and not c.soft and self.edit.text().strip() != self.st.project.comments.get(c.code, ""):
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
            self.go.emit(f"{c.page}#{c.fix}" if c.fix else c.page)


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
        stop = [s for s in stop if s.startswith(("Ошибка", "Не хватает")) or not left] + ([f"Предупреждений без комментария: {len(left)}"] if left else [])
        self.b_j.setVisible(bool(stop))
        self.stop.setText(("Выпуск пока запрещён:\n" + "\n".join("• " + s for s in stop[:8]) + (f"\n…и ещё {len(stop) - 8}" if len(stop) > 8 else "")) if stop else "Замечаний нет, можно выпускать.")
        self.stop.setStyleSheet(f"color: {C.ERR if stop else C.OK}")
        self.where.setText(f"в папку {self.folder()}")
        self.t.fill([[a["n"], a["date"], "устарел" if docs.outdated(p, a) else "актуален", len(a["files"]), len(a["missing"]), a["folder"]] for a in p.issues], {i: C.WRN if docs.outdated(p, a) else C.OK for i, a in enumerate(p.issues)}, p.issues)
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
