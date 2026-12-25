"""Правка поля там, где о нём написано: в журнале и над схемой."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QApplication, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from vkcore import gaps
from vkcore.schema import F

from .state import State
from .widgets import Edit, button, label

SHOW = 6


def options(st: State, key: str, f: F) -> F:
    """Списки, которых нет в описании полей: потребители — из норм, зоны и материалы — из проекта и базы."""
    if key.startswith("cons") and f.key == "type":
        return replace(f, options=[(a["name"], a["name"]) for a in st.norms.data["consumers"]["value"]])
    if key.startswith("cons") and f.key == "zone":
        return replace(f, kind="choice", options=[(z["n"], str(z["n"])) for z in st.project.data["zones"]])
    return f


class QuickEdit(QWidget):
    """Редактор одного поля проекта. Текст записывается по Enter или при уходе из поля, список и галочка — сразу."""

    def __init__(self, st: State, key: str, hint: str = ""):
        super().__init__()
        self.st, self.key, self.dirty = st, key, False
        at = gaps.resolve(st.project.data, key)
        assert at is not None
        f, box, k = at
        self.e = Edit(options(st, key, f), plain=True)
        self.e.mark = key                               # подсветка на схеме; Enter здесь ведёт к следующей строке списка
        self.e.put(box.get(k))
        if isinstance(self.e.w, QLineEdit):
            self.e.w.setPlaceholderText(hint)
            self.e.w.editingFinished.connect(self.commit)
        self.e.changed.connect(self.change)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(self.e)
        self.setFocusProxy(self.e.w)

    def change(self, _: Any) -> None:
        self.dirty = True
        if not isinstance(self.e.w, QLineEdit):
            self.commit()

    def commit(self) -> None:
        if self.dirty:
            self.dirty = False
            gaps.put(self.st.project, self.key, self.e.value)
            self.st.touch()


def busy(w: QWidget) -> bool:
    """В одном из редакторов набран, но ещё не записан текст: перестраивать список нельзя."""
    return any(q.dirty for q in w.findChildren(QuickEdit))


def focused(w: QWidget) -> int:
    """Номер редактора, в котором стоит курсор; −1 — ни в одном."""
    f = QApplication.focusWidget()
    return next((i for i, q in enumerate(w.findChildren(QuickEdit)) if q.e.w is f), -1)


def refocus(w: QWidget, i: int) -> None:
    """После записи поле ушло из списка — курсор встаёт в следующее, которое заняло его место."""
    qs = w.findChildren(QuickEdit)
    if i >= 0 and qs:
        q = qs[min(i, len(qs) - 1)]
        QTimer.singleShot(0, q, lambda: q.setFocus() if q.isVisible() else None)          # страницу могли уже сменить


class NeedBar(QFrame):
    """Красная полоса над схемой: каких данных не хватает и какие числа вне пределов. Их можно вписать прямо здесь."""
    go = Signal(str)

    def __init__(self, st: State):
        super().__init__()
        self.st, self.open, self.shape = st, True, None
        self.mute = False                               # на «Быстром старте» те же поля уже слева
        self.setObjectName("need")
        v = QVBoxLayout(self)
        v.setContentsMargins(12, 6, 12, 8)
        v.setSpacing(4)
        top = QHBoxLayout()
        self.head = button("", self.toggle, "needh")
        self.head.setToolTip("Показать или свернуть список")
        self.more = button("", lambda: self.go.emit("journal"), "link")
        top.addWidget(self.head)
        top.addStretch(1)
        top.addWidget(self.more)
        v.addLayout(top)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.addWidget(self.area)
        self.hide()

    def toggle(self) -> None:
        self.open = not self.open
        self.refresh()

    def refresh(self) -> None:
        r = self.st.result
        lost, wrong = r.missing, r.wrong
        need = [*wrong, *lost]
        soft = len(r.gaps) - len(lost)
        self.setVisible(bool(need) and not self.mute)
        if not need or self.mute:
            self.shape = None
            return
        self.head.setText(("▾ " if self.open else "▸ ") + " ".join([f"Значений вне пределов: {len(wrong)}. Схема построена по ближайшему допустимому." if wrong else "", f"Не хватает данных: {len(lost)}. Схема условная" if lost else ""]).strip())
        self.more.setText(f"Ещё пусто: {soft}, расчёту не мешает" if soft else "")
        self.area.setVisible(self.open)
        shape = [(g.key, g.title, g.used) for g in need]
        if shape == self.shape or busy(self):
            return
        i = focused(self)
        self.shape = shape
        body = QWidget()
        body.setObjectName("needb")
        g = QGridLayout(body)
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(4)
        g.setColumnStretch(0, 3)
        g.setColumnStretch(1, 2)
        for n, a in enumerate(need):
            t = button(a.title + (f": {a.used}" if a in wrong else ""), lambda a=a: self.go.emit(f"{gaps.page_of(a.key)}#{a.key}"), "link")
            t.setToolTip((a.hint + "\n" if a.hint else "") + "Щёлкните, чтобы открыть поле на странице")
            g.addWidget(t, n, 0)
            if gaps.resolve(self.st.project.data, a.key):
                g.addWidget(QuickEdit(self.st, a.key, "сейчас " + a.used), n, 1)
            else:
                g.addWidget(label(a.used, "sub"), n, 1)
        old = self.area.takeWidget()
        if old:
            old.deleteLater()
        self.area.setWidget(body)
        self.area.setFixedHeight(min(body.sizeHint().height(), SHOW * 36))
        refocus(body, i)
