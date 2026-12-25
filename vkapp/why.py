"""Разбор числа на экране: слагаемые полосами, формула, норма, переход к полю. Во всплывающем окне и на странице «Расчёт»."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from vkcore.units import M_PER_MPA, fmt
from vkcore.why import Why, why

from .state import State
from .style import C, dress
from .widgets import IconButton, button, label

PAGES = {"zones": "Зоны", "inlet": "Вводы", "select": "Подбор", "wt": "Водоподготовка", "ps": "Насосная", "gvs": "ГВС", "tu": "ТУ", "fire": "Пожаротушение", "cons": "Потребители"}


class Bar(QWidget):
    """Полоса: доля слагаемого. Отрицательное — то, что вычитается."""

    def __init__(self, share: float, minus: bool):
        super().__init__()
        self.share, self.minus = share, minus
        self.setMinimumWidth(50)
        self.setFixedHeight(16)

    def paintEvent(self, _: Any) -> None:
        q = QPainter(self)
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        q.setPen(Qt.PenStyle.NoPen)
        r = QRectF(0, 3, self.width(), 10)
        q.setBrush(QColor(C.GRID))
        q.drawRoundedRect(r, 3, 3)
        q.setBrush(QColor(C.OK if self.minus else C.ACC))
        q.setOpacity(.75)
        q.drawRoundedRect(QRectF(0, 3, max(self.width() * self.share, 3), 10), 3, 3)


class WhyView(QFrame):
    go = Signal(str)
    step = Signal(str)                          # показать в протоколе: ключ числа

    def __init__(self, proto: bool = True):
        super().__init__()
        self.setObjectName("card")
        self.proto = proto
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(14, 10, 14, 10)
        self.v.setSpacing(6)
        self.w: Why | None = None

    def fill(self, w: Why | None) -> None:
        from .pages_in import clear
        clear(self.v)
        self.w = w
        self.setVisible(w is not None)
        if w is None:
            return
        top = QHBoxLayout()
        top.addWidget(label(w.title, "h2", True), 1)
        top.addWidget(label(w.value, "big"))
        self.v.addLayout(top)
        if w.manual:
            self.v.addWidget(label(f"Введено вручную. По расчёту — {w.manual}.", "sub", True))
        if w.parts:
            g = QGridLayout()
            g.setHorizontalSpacing(10)
            g.setVerticalSpacing(3)
            g.setColumnStretch(1, 1)
            big = max(abs(p[1]) for p in w.parts)
            for i, (t, m, page) in enumerate(w.parts):
                g.addWidget(label(t), i, 0)
                g.addWidget(Bar(abs(m) / big, m < 0), i, 1)
                n = label(("−" if m < 0 else "") + f"{fmt(abs(m), 1 if abs(m) >= 2 else 2)} м")
                n.setToolTip(f"{fmt(m / M_PER_MPA, 3)} МПа")
                g.addWidget(n, i, 2, Qt.AlignmentFlag.AlignRight)
                g.addWidget(button(PAGES.get(page.split("#")[0], "Открыть"), lambda page=page: self.go.emit(page), "link"), i, 3)
            self.v.addLayout(g)
        s = w.step
        if s and not w.parts:
            self.v.addWidget(label(s.formula, "sub", True))
            self.v.addWidget(label(f"{s.subst} = {s.result}", "", True))
        for t in (w.note, s.note if s else ""):
            if t:
                self.v.addWidget(label(t, "sub", True))
        low = QHBoxLayout()
        low.addWidget(label(s.ref if s and s.ref else "", "tiny", True), 1)
        if w.go:
            low.addWidget(button("Где изменить", lambda: self.go.emit(w.go), "link"))
        if self.proto and s:
            low.addWidget(button("Формула в протоколе", lambda: self.step.emit(w.key), "link"))
        self.v.addLayout(low)


class WhyPopup(QFrame):
    """Окошко у курсора; закрывается щелчком мимо."""

    def __init__(self, st: State, key: str, parent: QWidget, go: Any, step: Any):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setObjectName("float")
        v = QVBoxLayout(self)
        v.setContentsMargins(2, 2, 2, 2)
        self.view = WhyView()
        self.view.setObjectName("plain")
        self.view.go.connect(lambda t: (self.close(), go(t)))
        self.view.step.connect(lambda k: (self.close(), step(k)))
        v.addWidget(self.view)
        self.view.fill(why(st.result, key))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dress(self)
        self.setFixedWidth(500)

    def open_at(self, p: QPoint) -> None:
        self.adjustSize()
        s = QGuiApplication.screenAt(p) or QGuiApplication.primaryScreen()
        a = s.availableGeometry()
        self.move(max(min(p.x(), a.right() - self.width() - 8), a.left() + 8), max(min(p.y() + 10, a.bottom() - self.height() - 8), a.top() + 8))
        self.show()


__all__ = ["WhyView", "WhyPopup", "IconButton"]
