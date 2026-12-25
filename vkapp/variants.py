"""Окно сравнения вариантов: столбец — вариант, числа посчитаны на копии проекта."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QScrollArea, QVBoxLayout, QWidget

from vkcore import variants

from .pages_in import clear
from .state import State
from .style import C, dress
from .widgets import Combo, button, label


class VariantsDialog(QDialog):
    def __init__(self, st: State, win: QWidget):
        super().__init__(win)
        self.st = st
        self.setWindowTitle("Сравнение вариантов")
        self.resize(1040, 560)
        v = QVBoxLayout(self)
        row = QHBoxLayout()
        row.addWidget(label("Сравнить по"))
        self.by = Combo()
        for k, t in variants.BY.items():
            self.by.addItem(t.lower(), k)
        self.by.setMinimumWidth(260)
        self.by.activated.connect(lambda _: self.run())
        row.addWidget(self.by)
        row.addWidget(label("Проект при сравнении не меняется. Ручной выбор насосов в вариантах снят: каждый подобран заново.", "sub", True), 1)
        v.addLayout(row)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        body = QWidget()
        body.setObjectName("body")
        self.g = QGridLayout(body)
        self.g.setHorizontalSpacing(8)
        self.g.setVerticalSpacing(0)
        self.area.setWidget(body)
        v.addWidget(self.area, 1)
        low = QHBoxLayout()
        self.why = QLineEdit()
        self.why.setPlaceholderText("Почему выбран этот вариант — попадёт в протокол подбора (можно не заполнять)")
        low.addWidget(self.why, 1)
        low.addWidget(button("Закрыть", self.reject))
        v.addLayout(low)
        dress(self)
        self.run()

    def run(self) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            self.st.flush()
            self.c = variants.compare(self.st.project, self.by.currentData(), self.st.norms, self.st.db, self.st.rules)
        finally:
            QApplication.restoreOverrideCursor()
        clear(self.g)
        self.g.setColumnStretch(0, 0)
        for i, t in enumerate(self.c["heads"]):
            self.cell(0, i + 1, t, i, True)
            self.g.setColumnStretch(i + 1, 1)
        for n, r in enumerate(self.c["rows"], 1):
            a = label(r[0], "sub", True)
            a.setMinimumWidth(190)
            self.g.addWidget(a, n, 0)
            for i, t in enumerate(r[1:]):
                self.cell(n, i + 1, t, i, len(set(r[1:])) > 1 and i == self.c["now"])
        n = len(self.c["rows"]) + 1
        for i in range(len(self.c["heads"])):
            if i == self.c["now"]:
                q = label("в проекте")
                q.setStyleSheet(f"color: {C.OK}; font-weight: 600; padding: 8px")
                self.g.addWidget(q, n, i + 1)
            else:
                self.g.addWidget(button("Взять", lambda i=i: self.take(i)), n, i + 1, Qt.AlignmentFlag.AlignLeft)
        self.g.setRowStretch(n + 1, 1)

    def cell(self, r: int, c: int, text: str, i: int, bold: bool) -> None:
        f = QFrame()
        f.setStyleSheet(f"QFrame {{ background: {C.ACC_BG if i == self.c['now'] else C.SF}; border: 0; border-bottom: 1px solid {C.GRID}; }}")
        v = QVBoxLayout(f)
        v.setContentsMargins(8, 6, 8, 6)
        q = label(text, "", True)
        q.setStyleSheet("border: 0;" + ("font-weight: 600;" if bold or r == 0 else ""))
        v.addWidget(q)
        self.g.addWidget(f, r, c)

    def take(self, i: int) -> None:
        variants.take(self.st.project, self.c, i, self.why.text())
        self.st.touch()
        self.st.flush()
        self.accept()


__all__ = ["VariantsDialog", "Any"]
