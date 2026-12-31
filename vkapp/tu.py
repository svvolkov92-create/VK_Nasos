"""Вставить текст ТУ: слева письмо водоканала, справа — что в нём нашлось."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QCheckBox, QDialog, QGridLayout, QHBoxLayout, QPlainTextEdit, QScrollArea, QVBoxLayout, QWidget

from vkcore import tu_text
from vkcore.influence import shown
from vkcore.schema import FIELDS

from .state import State
from .style import dress
from .widgets import button, label

HINT = "Вставьте сюда текст технических условий целиком: Ctrl+V.\n\nПрограмма ищет номер и дату, напоры (МПа, кгс/см², бар, м), расходы, отметку и запрет прямого отбора."


class TuDialog(QDialog):
    def __init__(self, st: State, parent: QWidget | None = None):
        super().__init__(parent)
        self.st, self.n = st, 0
        self.found: list[tu_text.Found] = []
        self.boxes: dict[str, QCheckBox] = {}
        self.setWindowTitle("Текст технических условий")
        self.resize(980, 560)
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 14, 16, 14)
        h = QHBoxLayout()
        h.setSpacing(14)
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText(HINT)
        self.text.setAccessibleName("Текст технических условий")
        self.t = QTimer(self, singleShot=True, interval=250)
        self.t.timeout.connect(self.look)
        self.text.textChanged.connect(self.t.start)
        h.addWidget(self.text, 5)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        h.addWidget(self.area, 6)
        v.addLayout(h, 1)
        h = QHBoxLayout()
        h.addWidget(label("Скан сначала распознайте: программа читает текст, а не картинку. Проверьте находки по письму — отвечаете за них вы.", "sub", True), 1)
        h.addWidget(button("Отмена", self.reject))
        self.b = button("Заполнить", self.fill, "pri")
        h.addWidget(self.b)
        v.addLayout(h)
        self.look()
        dress(self)

    def look(self) -> None:
        self.t.stop()
        p = self.st.project
        self.found = tu_text.read(self.text.toPlainText(), p.data["bld"]["zero"])
        self.boxes = {}
        w = QWidget()
        g = QGridLayout(w)
        g.setContentsMargins(4, 0, 8, 0)
        g.setVerticalSpacing(9)
        g.setColumnStretch(1, 1)
        if not self.found:
            g.addWidget(label("Здесь появится найденное." if not self.text.toPlainText().strip() else "Ничего похожего на номер, напор или расход не нашлось. Впишите значения на странице вручную.", "sub", True), 0, 0, 1, 2)
        for i, f in enumerate(self.found):
            b = QCheckBox()
            b.setChecked(f.sure)
            b.toggled.connect(self.count)
            field = FIELDS[f.key]
            b.setAccessibleName(field.title)
            self.boxes[f.key] = b
            t = QVBoxLayout()
            t.setSpacing(1)
            line = label(f"{field.title}: {shown(field, f.value)}", "", True)
            line.setStyleSheet("font-weight: 600")
            t.addWidget(line)
            old: Any = p.data["tu"][f.key.split(".")[1]]
            if old not in (None, "", False) and old != f.value and p.status(f.key) != "":
                t.addWidget(label(f"Сейчас в проекте: {shown(field, old)}", "sub", True))
            if f.note:
                t.addWidget(label(f.note[0].upper() + f.note[1:] + ".", "bad", True))
            t.addWidget(label(f"«{f.quote}»", "sub", True))
            g.addWidget(b, i, 0)
            g.addLayout(t, i, 1)
        g.setRowStretch(len(self.found) + 1, 1)
        self.area.setWidget(w)
        self.count()

    def count(self) -> None:
        n = sum(b.isChecked() for b in self.boxes.values())
        self.b.setText(f"Заполнить: {n}" if n else "Заполнить")
        self.b.setEnabled(n > 0)

    def fill(self) -> None:
        if self.t.isActive():
            self.look()
        take = [f for f in self.found if self.boxes[f.key].isChecked()]
        if not take:
            return
        src = tu_text.source(self.found)
        for f in take:
            self.st.project.set(f.key, f.value, src)
        self.n = len(take)
        self.st.touch()
        self.st.flush()
        self.st.replaced.emit()                            # формы перечитать
        self.accept()


__all__ = ["TuDialog"]
