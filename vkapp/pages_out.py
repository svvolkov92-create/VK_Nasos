"""Страницы результата: расчёт, подбор, схема, журнал, документы."""
from __future__ import annotations

import html
import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QApplication, QCheckBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QScrollArea, QSplitter, QTextBrowser, QVBoxLayout, QWidget

from vkcore import docs, gaps, papers, remarks
from vkcore.answers import AS_IS, Answer, act, answers, question, scale
from vkcore.result import ERROR, INFO, WARN, Check
from vkcore.schema import GROUPS
from vkcore.ugo import SYMS
from vkcore.units import UNITS, fmt, parse
from vkcore.why import lead, why

from . import pdf
from .assumed import AssumedPanel, Probe, ScaleBar
from .fix import QuickEdit, busy, focused, refocus
from .pages_in import clear
from .papers_ui import download, summary
from .state import State
from .style import C
from .why import WhyView
from .widgets import Combo, Page, Table, button, label, set_st, tool

log = logging.getLogger("vk")
PAGE_NAMES = {**{g.key: g.title for g in GROUPS}, "zones": "Зоны и сеть дома"}


class CalcPage(Page):
    """Сверху — из чего сложилось выбранное число, ниже все величины, под ними протокол с формулами."""
    go = Signal(str)

    def __init__(self, st: State):
        super().__init__("Расчёт", "Щёлкните число — сверху видно, из чего оно сложилось, в протоколе внизу — формула. Любую величину можно заменить в столбце «Принято»; пустое поле возвращает расчёт.", False)
        self.st = st
        self.key = ""
        self.why = WhyView(False)
        self.why.go.connect(self.go)
        self.box.addWidget(self.why)
        sp = QSplitter(Qt.Orientation.Vertical)
        sp.setChildrenCollapsible(False)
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
        sp.setSizes([260, 260])
        self.box.addWidget(sp, 1)
        self.keys: list[str] = []
        self.rows: dict[str, tuple[QPushButton, QLineEdit]] = {}
        self.live(st, self.refresh)

    def refresh(self) -> None:
        r = self.st.result
        keys = [v.key for v in r.vals]
        if keys != self.keys:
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
                a, e = button("", lambda k=v.key: self.explain(k), "link"), QLineEdit()
                a.setToolTip("Показать, откуда взялось число")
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
            out.append(f"<p style='margin:5px 0'><a name='s{r.steps.index(s)}'></a><b>{e(s.title)}</b><br><span style='color:{C.MUT}'>{e(s.formula)}</span><br>{e(s.subst)} = <b style='color:{C.ACC_INK}'>{e(s.result)}</b>"
                       + (f" <span style='color:{C.MUT}'>[{e(s.ref)}]</span>" if s.ref else "") + (f"<br><i style='color:{C.MUT}'>{e(s.note)}</i>" if s.note else "") + "</p>")
        pos = self.text.verticalScrollBar().value()
        self.text.setHtml("".join(out) or "Расчёт не выполнен. Причина — на странице «Журнал проверок».")
        self.text.verticalScrollBar().setValue(pos)
        if not any(v.key == self.key for v in r.vals):
            self.key = lead(r)
        self.why.fill(why(r, self.key) if self.key else None)

    def explain(self, key: str) -> None:
        """Разобрать число и прокрутить протокол к его формуле."""
        self.key = key
        w = why(self.st.result, key)
        self.why.fill(w)
        if w and w.step:
            self.text.scrollToAnchor(f"s{self.st.result.steps.index(w.step)}")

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
    """Замечания проверяющего и всё, что инженер изменил на схеме руками."""
    pin = Signal(int)                          # показать метку на схеме

    def __init__(self, st: State):
        super().__init__("Правки и замечания", "Замечание ставится правой кнопкой по схеме или из карточки элемента. Там же элемент можно убрать, заменить марку, добавить следующий.", False)
        self.st = st
        self.box.addWidget(label("Замечания на схеме", "h2"))
        self.rem = Table(["№", "Замечание", "Место", "Состояние"], [36, 200, 150, 90], 1)
        self.rem.itemSelectionChanged.connect(self.turn)
        self.box.addWidget(self.rem, 1)
        r0 = QHBoxLayout()
        self.b_ans, self.b_done, self.b_drop = button("Ответить…", self.reply), button("Закрыть", self.finish), button("Удалить", self.drop)
        for b in (self.b_ans, self.b_done, self.b_drop):
            r0.addWidget(b)
        r0.addStretch(1)
        self.box.addLayout(r0)
        self.box.addWidget(label("Изменено руками", "h2"))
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
        self.live(st, self.refresh)

    # ------------------------------------------------------------ замечания
    def fill(self, keep: int = 0) -> None:
        p, s = self.st.project, self.st.result.scheme
        cur = keep or self.rem.current() or 0
        order = {"open": 0, "answered": 1, "closed": 2}
        rows = sorted(p.remarks, key=lambda a: (order[a["state"]], a["n"]))
        self.rem.fill([[a["n"], a["text"] + (f"\nОтвет: {a['answer']}" if a["answer"] else "") + f"\n{a['who']}, {a['date']}", remarks.where(s, a), remarks.STATE[a["state"]]] for a in rows],
                      {i: {"open": C.ERR, "answered": C.WRN}.get(a["state"], C.MUT) for i, a in enumerate(rows)}, [a["n"] for a in rows], keep=False)
        i = next((i for i, a in enumerate(rows) if a["n"] == cur), -1)
        self.rem.blockSignals(True)
        if i >= 0:
            self.rem.selectRow(i)
        self.rem.blockSignals(False)
        self.buttons()

    def cur(self) -> dict[str, Any] | None:
        """Выбранное замечание — из проекта: таблица хранит только его номер."""
        n = self.rem.current()
        return next((a for a in self.st.project.remarks if a["n"] == n), None)

    def buttons(self) -> None:
        a = self.cur()
        for b in (self.b_ans, self.b_done, self.b_drop):
            b.setEnabled(a is not None)
        self.b_done.setText("Открыть снова" if a and a["state"] == "closed" else "Закрыть")

    def turn(self) -> None:
        self.buttons()
        a = self.cur()
        if a:
            self.pin.emit(a["n"])

    def show_remark(self, n: int) -> None:
        self.fill(n)
        self.turn()

    def change(self, state: str, answer: str | None = None) -> None:
        a = self.cur()
        if a:
            remarks.move(a, state, answer)
            self.st.touch()
            self.st.flush()

    def reply(self) -> None:
        a = self.cur()
        if a:
            t, ok = QInputDialog.getMultiLineText(self, f"Ответ на замечание {a['n']}", a["text"], a["answer"])
            if ok:
                self.change("answered" if t.strip() else "open", t)

    def finish(self) -> None:
        a = self.cur()
        if a:
            self.change("open" if a["state"] == "closed" else "closed")

    def drop(self) -> None:
        a = self.cur()
        if a:
            self.st.project.remarks = [b for b in self.st.project.remarks if b["n"] != a["n"]]
            self.st.touch()
            self.st.flush()

    # ------------------------------------------------------------ правки
    def refresh(self) -> None:
        self.fill()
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
    """Замечания вопросами: ответ кнопкой меняет проект или записывает решение."""
    go = Signal(str)

    def __init__(self, st: State):
        super().__init__("Журнал проверок", "Красное закрывает выпуск. На остальное можно ответить кнопкой, а можно выпустить документы и без ответа: замечание попадёт в отчёт с отметкой.")
        self.st = st
        self.shape: Any = None
        self.open: set[str] = {"info"}
        self.undone: tuple[str, str] | None = None        # что подтвердили последним и состояние проекта после этого
        self.probe = Probe(st)
        self.probe.moved.connect(self.refresh)
        self.body = QVBoxLayout()
        self.body.setSpacing(6)
        self.box.addLayout(self.body)
        self.box.addStretch(1)
        self.live(st, self.refresh)

    def refresh(self) -> None:
        p, r = self.st.project, self.st.result
        com = p.comments
        errs = [c for c in r.journal if c.level == ERROR]
        ask = r.open_warnings(com)
        done = [c for c in r.journal if c.level == WARN and not c.soft and com.get(c.code, "").strip()]
        soft = [c for c in r.journal if c.soft]
        info = [c for c in r.journal if c.level == INFO and not c.code.startswith("as:")]
        mine = p.assumed()
        if mine and self.isVisible():
            self.probe.start()
        s = self.probe.study
        shape = (mine, s and (s.done, s.total), bool(self.undone and self.undone[1] == self.st.current), [(c.code, c.title, c.actual, com.get(c.code)) for c in r.journal], sorted(self.open), self.st.style)
        if shape == self.shape or busy(self):
            return
        at = focused(self)
        self.shape = shape
        clear(self.body)
        if errs:
            self.body.addWidget(label(f"Исправить: {len(errs)}", "h2"))
            for c in errs:
                self.card(c, "err")
        if ask:
            row = QHBoxLayout()
            row.addWidget(label(f"Ответить: {len(ask)}", "h2"), 1)
            row.addWidget(button("Принять все как есть", self.accept_all, "link"))
            self.body.addLayout(row)
            for c in ask:
                self.card(c, "ask")
        if not errs and not ask:
            self.body.addWidget(label("Вопросов нет, документы можно выпускать.", "h2"))
        if mine:
            self.assumed(mine)
        for key, t, items in (("done", "Решено", done), ("soft", "Не заполнено, расчёту не мешает", soft), ("info", "К сведению", info)):
            if items:
                on = key in self.open
                self.body.addWidget(button(("▾  " if on else "▸  ") + f"{t}: {len(items)}", lambda key=key: self.toggle(key), "more"))
                for c in items if on else []:
                    self.card(c, key)
        refocus(self, at)

    def assumed(self, keys: list[str]) -> None:
        p = AssumedPanel(self.st, self.probe, keys, self.open, self.confirm, self.toggle, PAGE_NAMES)
        p.go.connect(self.go)
        self.body.addSpacing(6)
        if self.undone and self.undone[1] == self.st.current:
            h = QHBoxLayout()
            h.addWidget(label(self.undone[0], "sub"))
            h.addWidget(button("Отменить", self.st.undo, "link"))
            h.addStretch(1)
            self.body.addLayout(h)
        self.body.addWidget(p)
        self.body.addSpacing(6)

    def confirm(self, keys: list[str]) -> None:
        self.st.project.confirm(keys)
        self.st.touch()
        self.undone = f"Подтверждено допущений: {len(keys)}.", self.st.current
        self.st.flush()

    def hideEvent(self, e: Any) -> None:
        super().hideEvent(e)
        self.probe.stop()

    def showEvent(self, e: Any) -> None:
        super().showEvent(e)
        self.refresh()

    def toggle(self, key: str) -> None:
        self.open ^= {key}
        self.refresh()

    def card(self, c: Check, kind: str) -> None:
        """Коротко: вопрос, шкала, кнопки. Почему спрашивает — по щелчку."""
        f = QFrame()
        f.setObjectName("card")
        f.setProperty("code", c.code)                      # по нему карточку находят тесты
        v = QVBoxLayout(f)
        v.setContentsMargins(12, 8, 12, 9)
        v.setSpacing(3)
        h = QHBoxLayout()
        h.setSpacing(6)
        ask = question(c) if kind == "ask" else ""
        t = label(ask or c.title.removeprefix("Не хватает: ").removeprefix("Не заполнено: "), "", True)
        t.setStyleSheet("font-weight: 600" + (f"; color: {C.ERR}" if kind == "err" else ""))
        why, short = f"why:{c.code}", kind == "ask"
        on = not short or why in self.open
        top = QHBoxLayout()
        top.addWidget(t, 1)
        if short:
            b = button("Скрыть" if on else "Почему спрашивает", lambda: self.toggle(why), "link")
            b.setAccessibleName(f"Почему спрашивает: {ask or c.title}")
            top.addWidget(b, 0, Qt.AlignmentFlag.AlignTop)
        v.addLayout(top)
        if self.st.project.comments.get(c.code) and kind == "done":
            v.addWidget(label("Решение: " + self.st.project.comments[c.code], "", True))
        bar = scale(c) if kind in ("err", "ask") else None
        facts = f"{c.actual}, допустимо {c.limit}" if c.actual and c.limit else c.actual or c.limit
        if bar:
            v.addWidget(ScaleBar(*bar))
        lines = [t for t in (c.title if ask else "", "" if bar and not short else facts, c.hint if kind in ("err", "ask", "info") else "", c.ref) if t]
        if lines and on:
            v.addWidget(label(". ".join(a.rstrip(".") for a in lines) + ".", "sub", True))
        if kind == "done":
            h.addWidget(button("Вернуть", lambda: self.reopen(c)))
        else:
            ans = answers(c, self.st.result) if kind == "ask" else []
            at = gaps.resolve(self.st.project.data, c.fix) if c.fix else None
            if at and not (at[0].kind in ("bool", "choice") and any(a.kind == "set" for a in ans)):
                e = QuickEdit(self.st, c.fix, c.actual if c.level == ERROR and c.code.startswith("in:") else "")
                e.setFixedWidth(170 if at[0].kind in ("choice", "text") else 126)
                h.addWidget(e)
            if kind == "ask":
                for a in ans:
                    h.addWidget(button(a.text, lambda a=a: self.answer(c, a)))
                m = QMenu(f)
                m.addAction("Свой ответ…", lambda: self.own(c))
                if c.page:
                    m.addAction("Открыть страницу", lambda: self.jump(c))
                b = tool("⋯", menu=m, tip="Свой ответ, открыть страницу")
                h.addWidget(b)
            elif c.page and kind != "info":
                h.addWidget(button("Открыть", lambda: self.jump(c)))
        if h.count():
            h.addStretch(1)
            v.addSpacing(3)
            v.addLayout(h)
        self.body.addWidget(f)

    def jump(self, c: Check) -> None:
        self.go.emit(f"{c.page}#{c.fix}" if c.fix else c.page)

    def answer(self, c: Check, a: Answer) -> None:
        if act(self.st.project, c, a):
            self.st.touch()
            self.st.flush()
        else:
            self.go.emit(a.key)

    def own(self, c: Check) -> None:
        t, ok = QInputDialog.getText(self, "Свой ответ", c.title + "\nТекст попадёт в отчёт:", text=self.st.project.comments.get(c.code, ""))
        if ok and t.strip():
            self.answer(c, Answer("", "note", value=t.strip()))

    def reopen(self, c: Check) -> None:
        self.st.project.comments.pop(c.code, None)
        self.st.touch()
        self.st.flush()

    def accept_all(self) -> None:
        for c in self.st.result.open_warnings(self.st.project.comments):
            self.st.project.comments[c.code] = AS_IS
        self.st.touch()
        self.st.flush()


class DocsPage(Page):
    go = Signal(str)
    view = Signal()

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
            c.setChecked(k not in docs.ALONE)
            v.addWidget(c)
            self.ch[k] = c
        self.c_files = QCheckBox("Файлы изготовителей: скачать в папку «Паспорта» внутри выпуска")
        self.c_files.setToolTip("Нужен интернет. Что не скачалось, останется ссылкой в реестре")
        self.c_files.setChecked(st.cfg.get("issue_files", True))
        self.c_files.toggled.connect(lambda on: (st.cfg.__setitem__("issue_files", on), st.save_cfg()))
        v.addWidget(self.c_files)
        self.c_pdf = QCheckBox("Весь комплект ещё и одним файлом PDF")
        self.c_pdf.setToolTip("Содержание, чертежи и отмеченные документы с закладками. Правки, внесённые потом в Word или САПР, в этот файл не попадут")
        self.c_pdf.setChecked(st.cfg.get("issue_pdf", True))
        self.c_pdf.toggled.connect(lambda on: (st.cfg.__setitem__("issue_pdf", on), st.save_cfg()))
        v.addWidget(self.c_pdf)
        self.stop = label("", "", True)
        v.addWidget(self.stop)
        self.b_j = button("Открыть журнал проверок", lambda: self.go.emit("journal"))
        v.addWidget(self.b_j, alignment=Qt.AlignmentFlag.AlignLeft)
        r = QHBoxLayout()
        self.b_view = button("Просмотреть…", self.view.emit)
        self.b_view.setToolTip("Все документы комплекта на экране, без записи на диск. Пустые места можно заполнить")
        r.addWidget(self.b_view)
        self.b = button("Выпустить", self.issue, "pri")
        r.addWidget(self.b)
        self.where = label("", "sub", True)
        r.addWidget(self.where, 1)
        r.addWidget(button("Папка…", self.pick_folder))
        v.addLayout(r)
        self.box.addWidget(card)
        self.diff = QFrame()
        self.diff.setObjectName("card")
        self.dv = QVBoxLayout(self.diff)
        self.dv.setContentsMargins(16, 12, 16, 14)
        self.box.addWidget(self.diff)
        self.seen: Any = None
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
        self.live(st, self.refresh)

    def folder(self) -> Path:
        return self.st.out_dir()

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
        self.b_j.setVisible(bool(stop or left))
        self.b_j.setText("Открыть журнал проверок" if stop else "Ответить на вопросы")
        self.stop.setText(("Выпуск пока закрыт, исправьте:\n" + "\n".join("• " + s for s in stop[:8]) + (f"\n…и ещё {len(stop) - 8}" if len(stop) > 8 else "")) if stop else
                          f"Можно выпускать. Вопросов без ответа: {len(left)}. На схему они не влияют и попадут в отчёт с отметкой «не рассмотрено»." if left else "Замечаний нет, можно выпускать.")
        self.stop.setStyleSheet(f"color: {C.ERR if stop else C.WRN if left else C.OK}")
        self.where.setText(f"в папку {self.folder()}")
        self.changes()
        self.t.fill([[a["n"], a["date"], "устарел" if docs.outdated(p, a) else "актуален", len(a["files"]), len(a["missing"]), a["folder"]] for a in p.issues], {i: C.WRN if docs.outdated(p, a) else C.OK for i, a in enumerate(p.issues)}, p.issues)
        self.pt.fill([[a["name"], a.get("doc", ""), fmt(a["len"], 1, True)] for a in p.pipes])
        assert self.st.db is not None
        if not self.pipe.count():
            for a in self.st.db.items("pipe"):
                self.pipe.addItem(a["name"], a)

    def changes(self) -> None:
        """Чем текущие данные отличаются от последнего выпуска и что переделать."""
        p, r = self.st.project, self.st.result
        old = bool(p.issues) and docs.outdated(p, p.issues[-1]) and r.scheme is not None
        key = (old and p.input_hash(), len(p.issues), self.st.style)
        if key == self.seen:
            return
        self.seen = key
        clear(self.dv)
        self.c = docs.since(p, r, self.st.norms, self.st.base) if old else None
        self.diff.setVisible(self.c is not None and bool(self.c.docs or self.c.data))
        if self.c is None:
            return
        c = self.c
        self.dv.addWidget(label(f"Изменилось после выпуска № {p.issues[-1]['n']} от {p.issues[-1]['date']}", "h2"))
        if c.nums:
            g = QGridLayout()
            g.setHorizontalSpacing(12)
            g.setColumnStretch(1, 1)
            g.setColumnStretch(2, 1)
            for j, t in enumerate(("Показатель", "Было", "Стало")):
                g.addWidget(label(t, "sub"), 0, j)
            for i, row in enumerate(c.nums, 1):
                for j, t in enumerate(row):
                    q = label(t, "", True)
                    if j == 2:
                        q.setStyleSheet("font-weight: 600")
                    g.addWidget(q, i, j, Qt.AlignmentFlag.AlignTop)
            self.dv.addLayout(g)
        if c.data:
            self.dv.addWidget(label("Правки: " + "; ".join(c.data[:8]) + (f"; и ещё {len(c.data) - 8}" if len(c.data) > 8 else "") + ".", "sub", True))
        names = sorted(docs.doc_title(k) for k in c.docs)
        self.dv.addWidget(label(("Переделать: " + "; ".join(names) + ".") if names else "На документы правки не повлияли.", "", True))
        if names:
            row = QHBoxLayout()
            b = button("Выпустить изменённые", lambda: self.issue(self.c), "pri")
            b.setEnabled(self.b.isEnabled())
            row.addWidget(b)
            row.addWidget(button("Справка об изменениях…", self.note))
            row.addStretch(1)
            self.dv.addLayout(row)

    def note(self) -> None:
        """Справка для смежников отдельным файлом, без выпуска."""
        p, r = self.st.project.on(self.st.result.data), self.st.result
        s, _ = QFileDialog.getSaveFileName(self, "Справка об изменениях", str(self.folder() / f"{docs.safe(p.data['obj']['code'])} Справка об изменениях.docx"), "Word (*.docx)")
        if s:
            try:
                docs.changes_doc(p, r, self.c, self.st.base / "templates", Path(s))
            except OSError as e:
                QMessageBox.critical(self, "Файл не записан", f"{s}: {e.strerror or e}")
                return
            QDesktopServices.openUrl(QUrl.fromLocalFile(s))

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

    def issue(self, changed: Any = None) -> None:
        self.st.flush()
        kinds = {k for k, c in self.ch.items() if c.isChecked()}
        if not kinds:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            rec = docs.issue(self.st.project, self.st.result, self.st.norms, self.st.base, self.folder(), kinds, changed=changed)
            if self.c_pdf.isChecked():                     # и при выпуске изменённого — весь комплект: получателю нужен действующий целиком
                pdf.add(self.st.project, self.st.result, self.st.norms, self.st.base, rec, kinds)
        except Exception as e:
            log.exception("выпуск")
            QApplication.restoreOverrideCursor()
            QMessageBox.critical(self, "Выпуск не выполнен", f"{e}\n\nЕсли файл открыт в другой программе, закройте его и повторите.")
            return
        QApplication.restoreOverrideCursor()
        got = download(self.window(), self.st, papers.collect(self.st.result, self.st.shelf), Path(rec["folder"]) / "Паспорта", quiet=True) if self.c_files.isChecked() and "papers" in rec["kinds"] else None
        self.st.snap()
        self.st.set_dirty(True)
        self.refresh()
        if self.st.project.path:
            self.st.save(self.st.project.path)
        t = f"Выпуск {rec['n']}: файлов {len(rec['files'])}." + (f"\nПолей без данных: {len(rec['missing'])} — список в файле «Не заполнено.txt»." if rec["missing"] else "")
        if got:
            t += "\n\nДокументы изготовителей. " + summary(*got)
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
