"""Обзор: что за проект, главные числа, что осталось сделать. На пустом проекте — с чего начать."""
from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from vkcore import docs, paths
from vkcore.units import LS, M3H, fmt
from vkcore.why import lead, of_element

from .nav import left, mark
from .pages_in import clear
from .state import State
from .widgets import Page, RowButton, button, label

SHOW = 9


class HomePage(Page):
    go = Signal(str)
    act = Signal(str, object)                   # "new" | "open" | "example", путь
    confirm = Signal()                          # подтвердить все допущения
    explain = Signal(str)                       # откуда взялось число

    def __init__(self, st: State):
        super().__init__("Обзор", "")
        self.st = st
        self.shape: object = None
        self.body = QVBoxLayout()
        self.body.setSpacing(12)
        self.box.addLayout(self.body)
        self.box.addStretch(1)
        self.live(st, self.refresh)

    def card(self, title: str) -> QVBoxLayout:
        f = QFrame()
        f.setObjectName("card")
        v = QVBoxLayout(f)
        v.setContentsMargins(16, 12, 16, 14)
        v.setSpacing(4)
        v.addWidget(label(title, "h2"))
        self.body.addWidget(f)
        return v

    def refresh(self) -> None:
        p, r = self.st.project, self.st.result
        todo = left(p, r)
        nums = self.numbers() if r.ok and not r.missing else []          # по условным данным числа не показываем
        shape = (todo, nums, len(p.assumed()), p.path, self.st.dirty, p.data["obj"]["name"], len(p.issues), self.st.style)
        if shape == self.shape:
            return
        self.shape = shape
        clear(self.body)
        blank = not p.path and not self.st.history and not p.data["obj"]["name"]
        if blank:
            self.start()
            return
        if nums:
            v = self.card("Главное")
            g = QGridLayout()
            g.setHorizontalSpacing(22)
            for i, (t, val, sub, key) in enumerate(nums):
                w = QVBoxLayout()
                w.setSpacing(0)
                w.addWidget(label(t, "sub", True))
                if key:
                    b = button(val, lambda key=key: self.explain.emit(key), "num")
                    b.setToolTip("Щёлкните, чтобы увидеть, откуда взялось число")
                    w.addWidget(b, alignment=Qt.AlignmentFlag.AlignLeft)
                else:
                    w.addWidget(label(val, "big", True))
                w.addWidget(label(sub, "sub", True))
                w.addStretch(1)
                g.addLayout(w, i // 3, i % 3)
                g.setColumnStretch(i % 3, 1)
            v.addLayout(g)
        n = len(p.assumed())
        if n:
            v = self.card(f"Допущений в проекте: {n}")
            v.addWidget(label("Значения по умолчанию, которые вы ещё не подтвердили. Выпуску не мешают, в отчёте отмечены.", "sub", True))
            h = QHBoxLayout()
            b = button("Проверить важные", lambda: self.go.emit("journal"))
            b.setToolTip("Программа меняет каждое число и смотрит, сдвинется ли подбор насосов: важные допущения окажутся сверху")
            h.addWidget(b)
            h.addWidget(button("Подтвердить все", self.confirm.emit, "link"))
            h.addStretch(1)
            v.addLayout(h)
        v = self.card(f"Осталось сделать: {len(todo)}" if todo else "Всё готово")
        for s, t, page in todo[:SHOW]:
            v.addWidget(RowButton(t, lambda page=page: self.go.emit(page), mark(s)))
        if len(todo) > SHOW:
            v.addWidget(button(f"Все замечания: ещё {len(todo) - SHOW}", lambda: self.go.emit("journal"), "link"))
        if not todo:
            v.addWidget(label("Ошибок и вопросов нет, комплект выпущен по текущим данным.", "sub", True))
        if p.issues:
            a = p.issues[-1]
            v = self.card(f"Последний выпуск: № {a['n']} от {a['date']}")
            v.addWidget(label(f"Файлов: {len(a['files'])}. " + ("Данные с тех пор изменились." if docs.outdated(p, a) else "Соответствует текущим данным."), "sub", True))
            v.addWidget(button("К документам", lambda: self.go.emit("docs"), "link"), alignment=Qt.AlignmentFlag.AlignLeft)

    def numbers(self) -> list[tuple[str, str, str, str]]:
        r = self.st.result
        x, m = r.x, r.positions["meter"].chosen
        out = [("Расход на вводе", f"{fmt(x['q_in'] / LS)} л/с", f"{fmt(x['q_in_hr'] / M3H)} м³/ч в наибольший час", "q_s_tot" if r.data["gvs"]["scheme"] != "open" else "q_s_c")]
        if m:
            out.append(("Счётчик", m.rec["model"], f"{m.rec['maker']}, потери {fmt(m.metrics['dh'])} м", "dh_m"))
        out.append(("Требуемый напор", f"{fmt(max(z.h_req for z in r.zones), 1)} м", f"гарантированный {fmt(r.data['tu']['h_gar'], 1)} м", lead(r)))
        for g in r.groups:
            q = r.positions[g.key].chosen
            out.append((g.title.replace("Насосная установка ", "Насосы "), q.rec["model"] if q else "не подобраны", f"{g.n_work} + {g.n_res} шт., {fmt(g.q / M3H, 1)} м³/ч, {fmt(g.h, 1)} м", of_element(type("E", (), {"params": {"position": g.key}})(), "Нужно на насос")))
        return [(a, re.sub(r"(?<=\d) (?=[а-я])", "\u00a0", b), re.sub(r"(?<=\d) (?=[а-я])", "\u00a0", c), k) for a, b, c, k in out]      # число не отрывается от единицы

    def start(self) -> None:
        v = self.card("Начало работы")
        v.addWidget(label("Схема уже справа, пока условная. Впишите недостающее в красную полосу над ней или заполняйте данные по этапам слева: схема меняется сразу после каждой правки.", "sub", True))
        row = QHBoxLayout()
        row.addWidget(button("Начать новый объект", lambda: self.go.emit("quick"), "pri"))
        row.addWidget(button("Открыть проект…", lambda: self.act.emit("open", None)))
        row.addStretch(1)
        v.addLayout(row)
        rec = [Path(f) for f in self.st.cfg.get("recent", []) if Path(f).exists()]
        if len(self.st.cfg.get("objects", [])) > 6:
            row.insertWidget(2, button("Все мои объекты", lambda: self.go.emit("objects")))
        for title, kind, files in (("Последние проекты", "open", rec[:6]), ("Примеры", "example", sorted(paths.examples_dir().glob("*.vkproj")))):
            if files:
                v = self.card(title)
                for f in files:
                    b = RowButton(f.stem, lambda kind=kind, f=f: self.act.emit(kind, f))
                    b.setToolTip(str(f))
                    v.addWidget(b)


__all__ = ["HomePage", "QWidget"]
