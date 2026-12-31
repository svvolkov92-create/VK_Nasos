"""Допущения по важности: программа сама проверяет, от каких чисел зависит подбор, и показывает их первыми."""
from __future__ import annotations

import copy
import logging
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPaintEvent
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from vkcore import gaps
from vkcore.engine import compute, rough
from vkcore.influence import FEEL, Effect, Study
from vkcore.project import Project
from vkcore.result import Result
from vkcore.schema import FIELDS
from vkcore.units import fmt

from .state import State
from .style import C
from .widgets import button, label

SHOW = 8
log = logging.getLogger("vk")


def stamp(p: Project) -> str:
    """Отпечаток данных без отметок «допущение»: подтверждение проверку не обнуляет."""
    q = copy.copy(p)
    q.meta = {}
    return q.input_hash()


class Probe(QObject):
    """Проверка в перерывах между делами окна: по одной пробе за раз."""
    moved = Signal()                       # очередная порция посчитана

    def __init__(self, st: State):
        super().__init__()
        self.st = st
        self.study: Study | None = None
        self.of = ""
        self.t = QTimer(self, interval=0)
        self.t.timeout.connect(self.step)

    @property
    def ready(self) -> bool:
        return self.study is not None and not self.study.todo and self.of == stamp(self.st.project)

    def start(self) -> None:
        st = self.st
        now = stamp(st.project)
        if self.of != now:
            self.t.stop()
            self.study, self.of = None, now
        if self.study is None and st.result.ok and not st.result.missing:
            base = st.result
            self.study = Study(st.project, base, lambda q: self.safe(rough, q, base), lambda q: self.safe(compute, q))
        if self.study and self.study.todo:
            self.t.start()

    def safe(self, fn: Any, p: Project, *a: Any) -> Result:
        """Проба с крайним значением может не посчитаться: это повод записать в журнал программы, но не бросать остальные."""
        st = self.st
        try:
            return fn(p, st.norms, st.db, st.rules, *a)
        except Exception:
            log.exception("проба допущения")
            return Result()

    def stop(self) -> None:
        self.t.stop()

    def step(self) -> None:
        if self.study is None or self.of != stamp(self.st.project):      # данные сменились на полпути
            self.t.stop()
            return
        if not self.study.step():
            self.t.stop()
        if not self.study.todo or self.study.done % 5 == 0:
            self.moved.emit()


class Bar(QWidget):
    """Полоска влияния: длина — насколько сдвигается напор."""

    def __init__(self, part: float):
        super().__init__()
        self.part = max(0.03, min(part, 1.0))
        self.setFixedSize(76, 8)

    def paintEvent(self, _: QPaintEvent) -> None:
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QColor(C.LINE))
        q.drawRoundedRect(self.rect(), 3, 3)
        q.setBrush(QColor(C.ACC))
        q.drawRoundedRect(0, 0, round(self.width() * self.part), self.height(), 3, 3)


def told(e: Effect) -> str:
    """«при 48 м напор насосов другой на 6,6 м; сменится состав насосов»."""
    out = [f"напор насосов сдвинется на {fmt(e.dh, 1)}\u00a0м"] if e.dh >= FEEL else []
    if e.what:
        out.append("сменится " + " и ".join(e.what))
    how = e.how.replace(" ", "\u00a0") if e.how[:1].isdigit() or e.how[:1] == "-" else f"«{e.how}»"
    return f"при {how} " + ", ".join(out)


class AssumedPanel(QFrame):
    go = Signal(str)

    def __init__(self, st: State, probe: Probe, keys: list[str], opened: set[str], confirm: Any, toggle: Any, names: dict[str, str]):
        super().__init__()
        self.st, self.probe, self.opened, self.confirm, self.toggle, self.names = st, probe, opened, confirm, toggle, names
        self.setObjectName("card")
        v = self.v = QVBoxLayout(self)
        v.setContentsMargins(12, 8, 12, 9)
        v.setSpacing(5)
        v.addWidget(label(f"Допущения: {len(keys)}", "h2"))
        s = probe.study if probe.ready else None
        if s:
            self.sorted(s, keys)
        elif probe.study:
            v.addWidget(label("Проверяю, от каких допущений зависит подбор: меняю каждое число и считаю проект заново.", "sub", True))
            b = QProgressBar()
            b.setTextVisible(False)
            b.setFixedHeight(6)
            b.setRange(0, probe.study.total)
            b.setValue(probe.study.done)
            v.addWidget(b)
        else:
            v.addWidget(label("Значения, которые программа поставила сама. В отчёте они перечислены все.", "sub", True))
        on = "as" in opened
        h = QHBoxLayout()
        h.addWidget(button(("▾  " if on else "▸  ") + f"Весь список: {len(keys)}", lambda: toggle("as"), "more"), 1)
        h.addWidget(button("Подтвердить все", lambda: confirm(keys), "link"))
        v.addLayout(h)
        if on:
            self.all(keys)

    def sorted(self, s: Study, keys: list[str]) -> None:
        have = set(keys)
        nums, picks = ([e for e in a if e.key in have] for a in s.important())
        rest = [k for k in keys if k not in {e.key for e in (*nums, *picks)}]
        for key, title, items in (("as:num", f"Числа, от которых зависит подбор: {len(nums)}", nums), ("as:pick", f"Решения, которые меняют подбор: {len(picks)}", picks)):
            if not items:
                continue
            on = (key in self.opened) != (key == "as:num")         # числа раскрыты сразу, решения — по щелчку
            self.v.addWidget(button(("▾  " if on else "▸  ") + title, lambda key=key: self.toggle(key), "more"))
            if on:
                self.rows(items, key, max(e.dh for e in items) or 1.0)
        if not nums and not picks:
            self.v.addWidget(label("Важных допущений не осталось.", "", True))
        if rest:
            h = QHBoxLayout()
            h.addWidget(label(f"Остальные {len(rest)} подбор почти не меняют: сдвиг напора меньше {fmt(FEEL, 1)} м при изменении на 20 %.", "sub", True), 1)
            b = button(f"Подтвердить остальные: {len(rest)}", lambda: self.confirm(rest))
            b.setToolTip("Снять отметку «допущение» с неважных значений. Важные останутся на проверку")
            h.addWidget(b)
            self.v.addLayout(h)

    def rows(self, items: list[Effect], key: str, top: float) -> None:
        full = key + ":all" in self.opened
        g = QGridLayout()
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(5)
        g.setColumnStretch(0, 1)
        for i, e in enumerate(items if full else items[:SHOW]):
            t = QVBoxLayout()
            t.setSpacing(0)
            t.addWidget(label(f"{FIELDS[e.key].title}: {self.st.result.x.get('show', {}).get(e.key, '')}", "", True))
            t.addWidget(label(told(e), "sub", True))
            g.addLayout(t, i, 0)
            g.addWidget(Bar(e.dh / top), i, 1)
            b = button("Изменить", lambda k=e.key: self.go.emit(f"{gaps.page_of(k)}#{k}"), "link")
            b.setAccessibleName(f"Изменить: {FIELDS[e.key].title}")
            g.addWidget(b, i, 2)
            b = button("Верно", lambda k=e.key: self.confirm([k]))
            b.setAccessibleName(f"Верно: {FIELDS[e.key].title}")
            g.addWidget(b, i, 3)
        self.v.addLayout(g)
        if len(items) > SHOW:
            self.v.addWidget(button("Свернуть" if full else f"Ещё {len(items) - SHOW}", lambda: self.toggle(key + ":all"), "link"), alignment=Qt.AlignmentFlag.AlignLeft)

    def all(self, keys: list[str]) -> None:
        """Все допущения по страницам, у каждой своя кнопка."""
        pages: dict[str, list[str]] = {}
        for k in keys:
            pages.setdefault(gaps.page_of(k), []).append(k)
        for page, ks in pages.items():
            h = QHBoxLayout()
            h.setContentsMargins(0, 8, 0, 0)
            h.addWidget(label(f"{self.names.get(page, page)}: {len(ks)}", "h2"), 1)
            h.addWidget(button("Открыть", lambda page=page: self.go.emit(page), "link"))
            h.addSpacing(10)
            h.addWidget(button("Подтвердить страницу", lambda ks=ks: self.confirm(ks), "link"))
            self.v.addLayout(h)
            for k in ks:
                h = QHBoxLayout()
                h.addWidget(label(FIELDS[k].title, "", True), 3)
                h.addWidget(label(self.st.result.x.get("show", {}).get(k, ""), "sub", True), 2)
                b = button("Верно", lambda k=k: self.confirm([k]))
                b.setAccessibleName(f"Верно: {FIELDS[k].title}")
                h.addWidget(b)
                self.v.addLayout(h)


class ScaleBar(QWidget):
    """Шкала замечания: сколько сейчас и где предел."""

    def __init__(self, now: float, lo: float, hi: float, unit: str):
        super().__init__()
        self.now, self.lo, self.hi, self.unit = now, lo, hi, unit
        self.setFixedHeight(self.fontMetrics().height() * 2 + 17)
        self.setMaximumWidth(420)
        self.setAccessibleName(f"сейчас {self.text(now)}, предел {self.edge()}")

    def text(self, v: float) -> str:
        return f"{fmt(v, 0 if v == int(v) else 2 if abs(v) < 2 else 1)} {self.unit}".strip()

    def edge(self) -> str:
        return self.text(self.hi) if self.lo == self.hi else f"{fmt(self.lo, 0)}…{self.text(self.hi)}"

    def paintEvent(self, _: QPaintEvent) -> None:
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        fh, w = self.fontMetrics().height(), self.width() - 2
        top = max(self.now, self.hi) * 1.15 or 1.0
        x, a, b = (round(max(v, 0) / top * w) for v in (self.now, self.lo, self.hi))
        y = fh + 2
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QColor(C.LINE))
        q.drawRoundedRect(0, y, w, 8, 3, 3)
        if b > a:                                       # разрешённый промежуток
            q.setBrush(QColor(C.OK_BG))
            q.drawRect(a, y, b - a, 8)
        q.setBrush(QColor(C.ACC))
        q.drawRoundedRect(0, y, max(x, 4), 8, 3, 3)
        q.setPen(QColor(C.INK))
        q.drawLine(b, y - 2, b, y + 10)
        fm = self.fontMetrics()
        t = f"сейчас {self.text(self.now)}"
        q.drawText(max(0, min(x - fm.horizontalAdvance(t) // 2, w - fm.horizontalAdvance(t))), fm.ascent(), t)
        t = f"предел {self.edge()}"
        q.setPen(QColor(C.MUT))
        q.drawText(max(0, min(b - fm.horizontalAdvance(t) // 2, w - fm.horizontalAdvance(t))), y + 11 + fm.ascent(), t)
