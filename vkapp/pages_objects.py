"""Стартовый экран: продолжить с того же места, начать новый объект, открыть недавний. Ниже — таблица всех объектов."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QButtonGroup, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QPushButton, QToolButton, QVBoxLayout

from vkcore import objects, paths

from . import thumbs
from .pages_in import clear
from .state import State
from .style import C
from .widgets import Page, Table, button, icon, label, tool

TW, TH = 224, 80                   # миниатюра на карточке
SHOW = 8


class ObjectsPage(Page):
    open = Signal(object)
    new = Signal()
    from_tu = Signal()
    based = Signal(object)                      # новый объект как этот
    example = Signal(object)
    back = Signal()                             # вернуться к открытому проекту
    resume = Signal(object, str)                # проект и страница, где остановились

    def __init__(self, st: State):
        super().__init__("Мои объекты", "")
        self.st = st
        self.cards: list[objects.Card] = []
        self.known: list[objects.Card] = []     # свои объекты: из них карточки
        self.thumbs = thumbs.Thumbs(st)
        self.thumbs.ready.connect(lambda _: self.top())
        self.go_on = QVBoxLayout()
        self.box.addLayout(self.go_on)
        self.start = QFrame()
        self.start.setObjectName("card")
        v = QVBoxLayout(self.start)
        v.setContentsMargins(16, 10, 16, 14)
        v.addWidget(label("Новый объект", "h2"))
        row = QHBoxLayout()
        row.setSpacing(8)
        b = button("Ответить на восемь вопросов", self.new.emit, "pri")
        b.setToolTip("Этажи, квартиры, жители, напор сети — и схема готова")
        row.addWidget(b)
        b = button("Вставить текст ТУ…", self.from_tu.emit)
        b.setToolTip("Программа найдёт в письме водоканала номер, дату, напоры и расходы")
        row.addWidget(b)
        self.b_like = tool("Как прошлый объект ▾", menu=QMenu(self), tip="Данные и подбор берутся из объекта, шифр, название, ТУ и выпуски — пустые")
        self.b_like.menu().aboutToShow.connect(self.like)
        row.addWidget(self.b_like)
        row.addStretch(1)
        v.addLayout(row)
        self.box.addWidget(self.start)
        self.grid = QGridLayout()
        self.grid.setSpacing(8)
        self.box.addLayout(self.grid)
        self.cols = 0
        row = QHBoxLayout()
        row.addWidget(label("Все объекты", "h2"))
        self.find = QLineEdit()
        self.find.setPlaceholderText("Найти по шифру, названию или адресу")
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda _: self.fill())
        row.addWidget(self.find, 1)
        self.grp = QButtonGroup(self)
        two = QHBoxLayout()
        two.setSpacing(0)
        self.seg: dict[str, QPushButton] = {}
        for k, t, tip in (("mine", "Мои", "Проекты, которые открывали или сохраняли на этом компьютере"), ("all", "Папка", "Все проекты выбранной папки, например общей на сервере")):
            b = QPushButton(t)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, k=k: self.turn(k))
            self.grp.addButton(b)
            two.addWidget(b)
            self.seg[k] = b
        row.addLayout(two)
        self.b_dir = button("Выбрать папку…", self.pick)
        row.addWidget(self.b_dir)
        row.addWidget(button("Открыть файл…", lambda: self.open.emit(None)))
        self.box.addLayout(row)
        self.t = Table(["Шифр", "Объект", "Стадия", "Осталось", "Последний выпуск", "Изменён", "Файл"], [130, 240, 66, 190, 170, 92, 150], 1)
        self.t.itemDoubleClicked.connect(lambda _: self.go())
        self.box.addWidget(self.t)
        self.where = label("", "sub", True)
        self.box.addWidget(self.where)
        self.box.addStretch(1)
        self.kind = "mine"
        self.seg["mine"].setChecked(True)

    def wake(self) -> None:
        self.load()

    def hideEvent(self, e: Any) -> None:
        super().hideEvent(e)
        self.thumbs.stop()

    def resizeEvent(self, e: Any) -> None:
        super().resizeEvent(e)
        if self.cols and self.cols != self.fit():
            self.top()

    def fit(self) -> int:
        return max((self.width() - 50) // (TW + 34), 2)

    # ---------------------------------------------------------------- карточки
    def shot(self, f: Path, w: int, h: int) -> QPixmap:
        """Миниатюра; пока её нет — значок."""
        t = thumbs.fresh(f)
        if t is None:
            return icon("pipes", C.MUT).pixmap(QSize(28, 28))
        pm = QPixmap(str(t)).scaled(w * 2, h * 2, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        pm.setDevicePixelRatio(2)
        return pm

    def tile(self, f: Path, name: str, state: str, act: Any, tip: str) -> QToolButton:
        b = QToolButton()
        b.setObjectName("shot")
        b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        b.setIcon(QIcon(self.shot(f, TW, TH)))
        b.setIconSize(QSize(TW, TH))
        fm = b.fontMetrics()
        b.setText("\n".join(fm.elidedText(t, Qt.TextElideMode.ElideRight, TW - 8) for t in (name, state)))
        b.setAccessibleName(f"{name}, {state}")
        b.setToolTip(tip)
        b.setFixedWidth(TW + 26)
        b.clicked.connect(act)
        return b

    def top(self) -> None:
        """Всё над таблицей: продолжить, начать, недавние или примеры."""
        clear(self.go_on)
        clear(self.grid)
        self.cols = self.fit()
        p, last = self.st.project, self.st.cfg.get("last") or {}
        here = bool(p.path or self.st.dirty)
        f = p.path if here else Path(last["path"]) if last.get("path") else None
        shown = next((c for c in self.known if c.path == f), None)
        if here or shown:
            self.resumed(f, shown, here, last.get("page", "home") if f and last.get("path") == str(f) else "home")
        rest = [c for c in self.known if c is not shown][:SHOW]
        self.b_like.setEnabled(bool(self.known) or here)
        n = 1
        if rest:
            self.grid.addWidget(label("Недавние", "h2"), 0, 0, 1, self.cols)
            for i, c in enumerate(rest):
                name = " · ".join(a for a in (c.code, c.name or c.path.stem) if a)
                self.grid.addWidget(self.tile(c.path, name, c.left, lambda _=False, c=c: self.open.emit(c.path), f"{name}\n{c.address}\n{c.path}"), n + i // self.cols, i % self.cols)
        files = [c.path for c in ([shown] if shown else []) + rest]
        if not self.known:
            ex = sorted(paths.examples_dir().glob("*.vkproj"))
            self.grid.addWidget(label("Примеры: откройте любой, чтобы посмотреть, как всё устроено", "h2"), 0, 0, 1, self.cols)
            for i, a in enumerate(ex):
                self.grid.addWidget(self.tile(a, a.stem, "условный пример", lambda _=False, a=a: self.example.emit(a), "Откроется копия: сам пример не изменится"), n + i // self.cols, i % self.cols)
            files += ex
        self.grid.setColumnStretch(self.cols, 1)
        if self.isVisible():
            self.thumbs.want(files)

    def resumed(self, f: Path | None, c: objects.Card | None, here: bool, page: str) -> None:
        o = self.st.project.data["obj"]
        name = " · ".join(a for a in ((o["code"], o["name"]) if here else (c.code, c.name)) if a) or (f.stem if f else "Новый объект")
        w = QFrame()
        w.setObjectName("card")
        h = QHBoxLayout(w)
        h.setContentsMargins(12, 12, 16, 12)
        h.setSpacing(16)
        if f:
            pic = QLabel()
            pic.setPixmap(self.shot(f, 300, 108))
            pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
            pic.setFixedSize(304, 110)
            h.addWidget(pic)
        v = QVBoxLayout()
        v.setSpacing(3)
        v.addWidget(label("Открыт сейчас" if here else "Продолжить", "sub"))
        v.addWidget(label(name, "h1", True))
        where = self.window().titles.get(page, "") if hasattr(self.window(), "titles") else ""
        text = [f"Остановились на странице «{where}»" if where and page != "home" and not here else "", objects.summary(self.st.project, self.st.result)["left"] if here else c.left if c else "", "ещё не сохранён" if here and not f else ""]
        v.addWidget(label(". ".join(t[0].upper() + t[1:] for t in text if t), "sub", True))
        b = button("Вернуться к проекту" if here else "Продолжить", self.back.emit if here else lambda: self.resume.emit(f, page), "pri")
        self.b_go = b
        v.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        v.addStretch(1)
        h.addLayout(v, 1)
        self.go_on.addWidget(w)

    def like(self) -> None:
        m = self.b_like.menu()
        m.clear()
        if self.st.project.path or self.st.dirty:
            m.addAction("Как открытый сейчас", lambda: self.based.emit(None))
        for c in self.known[:12]:
            if c.path != self.st.project.path:
                m.addAction(" · ".join(a for a in (c.code, c.name or c.path.stem) if a), lambda c=c: self.based.emit(c.path))

    # ---------------------------------------------------------------- таблица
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
            self.known = objects.scan([Path(a) for a in self.st.cfg.get("objects") or self.st.cfg.get("recent", [])])
            self.cards = objects.scan(objects.folder(Path(d))) if self.kind == "all" and d else self.known
        finally:
            QApplication.restoreOverrideCursor()
        self.where.setText(f"Папка: {d}" if self.kind == "all" and d else "")
        self.top()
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
        self.t.setFixedHeight(self.t.horizontalHeader().sizeHint().height() + min(sum(self.t.rowHeight(i) for i in range(self.t.rowCount())), 420) + 20)
        if not got:
            self.where.setText("Ничего не найдено." if words else "Здесь появятся проекты, которые вы сохраните или откроете." if self.kind == "mine" else "В папке нет проектов.")

    def go(self) -> None:
        c = self.t.current()
        if c:
            self.open.emit(c.path)
