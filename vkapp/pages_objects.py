"""Мои объекты: шифр, стадия, что осталось, последний выпуск. Свои — которые открывали здесь, все — из общей папки."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QButtonGroup, QFileDialog, QHBoxLayout, QLineEdit, QPushButton

from vkcore import objects

from .state import State
from .style import C
from .widgets import Page, Table, button, label


class ObjectsPage(Page):
    open = Signal(object)
    new = Signal()

    def __init__(self, st: State):
        super().__init__("Мои объекты", "Двойной щелчок открывает проект. Состояние записывается при сохранении.", False)
        self.st = st
        self.cards: list[objects.Card] = []
        row = QHBoxLayout()
        self.find = QLineEdit()
        self.find.setPlaceholderText("Найти по шифру, названию или адресу")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda _: self.fill())
        row.addWidget(self.find, 1)
        self.grp = QButtonGroup(self)
        two = QHBoxLayout()
        two.setSpacing(0)
        self.seg: dict[str, QPushButton] = {}
        for k, t, tip in (("mine", "Мои", "Проекты, которые открывали или сохраняли на этом компьютере"), ("all", "Все", "Все проекты выбранной папки, например общей на сервере")):
            b = QPushButton(t)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=k: self.turn(k))
            self.grp.addButton(b)
            two.addWidget(b)
            self.seg[k] = b
        row.addLayout(two)
        self.b_dir = button("Папка…", self.pick)
        row.addWidget(self.b_dir)
        row.addWidget(button("Новый объект", self.new.emit, "pri"))
        self.box.addLayout(row)
        self.t = Table(["Шифр", "Объект", "Стадия", "Осталось", "Последний выпуск", "Изменён", "Файл"], [130, 240, 66, 190, 170, 92, 150], 1)
        self.t.itemDoubleClicked.connect(lambda _: self.go())
        self.box.addWidget(self.t, 1)
        self.where = label("", "sub", True)
        self.box.addWidget(self.where)
        self.kind = "mine"
        self.seg["mine"].setChecked(True)

    def wake(self) -> None:
        self.load()

    def turn(self, k: str) -> None:
        self.kind = k
        if k == "all" and not self.st.cfg.get("objects_dir"):
            self.pick()
            return
        self.load()

    def pick(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка с проектами, можно сетевую", self.st.cfg.get("objects_dir") or str(Path.home()))
        if d:
            self.st.cfg["objects_dir"] = d
            self.st.save_cfg()
            self.kind = "all"
        elif not self.st.cfg.get("objects_dir"):
            self.kind = "mine"
        self.seg[self.kind].setChecked(True)
        self.load()

    def load(self) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            d = self.st.cfg.get("objects_dir")
            files = objects.folder(Path(d)) if self.kind == "all" and d else [Path(a) for a in self.st.cfg.get("objects") or self.st.cfg.get("recent", [])]
            self.cards = objects.scan(files)
        finally:
            QApplication.restoreOverrideCursor()
        self.where.setText(f"Папка: {d}" if self.kind == "all" and d else "")
        self.fill()

    def fill(self) -> None:
        words = self.find.text().lower().replace("ё", "е").split()
        got = [c for c in self.cards if all(w in c.text() for w in words)]
        self.t.fill([[c.code or "—", ", ".join(a for a in (c.name, c.address) if a) or "без названия", c.stage, c.left, c.issue or "не выпускался", f"{c.changed:%d.%m.%Y}", c.path.stem] for c in got], None, got, keep=False)
        for i, c in enumerate(got):
            self.t.item(i, 3).setForeground(QColor({"err": C.ERR, "warn": C.WRN, "ok": C.OK}.get(c.state, C.MUT)))
            if "устарел" in c.issue:
                self.t.item(i, 4).setForeground(QColor(C.WRN))
            for j in range(self.t.columnCount()):
                self.t.item(i, j).setToolTip(str(c.path))
        if not got:
            self.where.setText("Ничего не найдено." if words else "Здесь появятся проекты, которые вы сохраните или откроете." if self.kind == "mine" else "В папке нет проектов.")

    def go(self) -> None:
        c = self.t.current()
        if c:
            self.open.emit(c.path)
