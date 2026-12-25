"""Просмотр документов до выпуска: список слева, документ справа. Пустые места заполняются щелчком."""
from __future__ import annotations

from typing import Any
from urllib.parse import unquote

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtWidgets import QDialog, QHBoxLayout, QInputDialog, QListWidget, QListWidgetItem, QTextBrowser, QVBoxLayout, QWidget

from vkcore import docs

from .state import State
from .style import dress
from .widgets import button, label


class Viewer(QDialog):
    def __init__(self, st: State, win: QWidget, go: Any):
        super().__init__(win)
        self.st, self.go = st, go
        self.setWindowTitle("Просмотр документов до выпуска")
        self.resize(1180, 780)
        h = QHBoxLayout(self)
        left = QVBoxLayout()
        self.list = QListWidget()
        self.list.setFixedWidth(330)
        self.list.setWordWrap(True)
        self.list.currentRowChanged.connect(self.show_doc)
        left.addWidget(self.list, 1)
        left.addWidget(label("Чертёж со спецификацией — в окне схемы. Щёлкните выделенное место в документе, чтобы заполнить его: значение сохранится в проекте.", "sub", True))
        left.addWidget(button("Закрыть", self.accept))
        h.addLayout(left)
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.setStyleSheet("QTextBrowser { background: white; color: #1b1a18; padding: 14px; }")      # документ всегда на белом — как в Word
        self.text.anchorClicked.connect(self.click)
        h.addWidget(self.text, 1)
        dress(self)
        self.load()

    def load(self, keep: str = "") -> None:
        self.st.flush()
        self.docs = docs.preview(self.st.project, self.st.result, self.st.norms, self.st.base)
        self.list.blockSignals(True)
        self.list.clear()
        row = 0
        for i, d in enumerate(self.docs):
            it = QListWidgetItem(d.title + (f"\nпустых мест: {d.blanks}" if d.blanks else ""))
            it.setSizeHint(QSize(300, 46 if d.blanks else 32))
            self.list.addItem(it)
            row = i if d.key == keep else row
        self.list.blockSignals(False)
        self.list.setCurrentRow(row)
        self.show_doc(row)

    def show_doc(self, i: int) -> None:
        if 0 <= i < len(self.docs):
            self.cur = self.docs[i].key
            self.text.setHtml(self.docs[i].html())
            self.text.verticalScrollBar().setValue(0)

    def click(self, u: QUrl) -> None:
        kind, _, rest = unquote(u.toString()).partition(":")
        if kind == "go":
            self.accept()
            self.go(rest)
        elif kind == "fill":
            p = self.st.project
            t, ok = QInputDialog.getText(self, "Заполнить", "Значение для документа (пусто — оставить поставщику или исполнителю):", text=p.fills.get(rest, ""))
            if ok:
                self.fill(rest, t.strip())

    def fill(self, key: str, value: str) -> None:
        p = self.st.project
        if value:
            p.fills[key] = value
        else:
            p.fills.pop(key, None)
        self.st.touch()
        pos = self.text.verticalScrollBar().value()
        self.load(self.cur)
        self.text.verticalScrollBar().setValue(pos)


__all__ = ["Viewer", "Qt"]
