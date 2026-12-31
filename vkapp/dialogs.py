"""Окна: настройки, поиск по проекту, журнал правок."""
from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QStackedWidget, QVBoxLayout, QWidget

from vkcore import APP, VERSION, diff, font, paths
from vkcore.schema import FIELDS

from .preview import fill_makers
from .state import State
from .style import ACCENTS, OLD, dress
from .themes import Gallery
from .update import Checker
from .widgets import Combo, Edit, button, label

log = logging.getLogger("vk")
DEFAULTS = [("Организация и подписи", ["obj.org", "obj.gip", "obj.author", "obj.checker", "obj.contact", "obj.stage"]),
            ("Расчёт", ["ps.n_work", "ps.n_res", "ps.control", "ps.h_int", "ps.axis", "inlet.local", "inlet.h_node", "gvs.scheme"]),
            ("Оборудование", ["pref.pump", "pref.meter", "pref.mat", "pref.pn", "inlet.mat"]), ("Лист", ["pref.format"])]


class Settings(QDialog):
    """Разделы слева, справа — сами настройки. Всё действует сразу, кнопки «Применить» нет."""

    def __init__(self, st: State, win: Any):
        super().__init__(win)
        self.st, self.win = st, win
        self.setWindowTitle("Настройки")
        self.resize(1010, 660)
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        self.list = QListWidget()
        self.list.setFixedWidth(190)
        self.stack = QStackedWidget()
        h.addWidget(self.list)
        h.addWidget(self.stack, 1)
        for t, fn in (("Вид", self.look), ("Новые проекты", self.fresh), ("База и шрифт", self.base), ("Выпуск", self.issue), ("О программе", self.about)):
            w = QWidget()
            w.setObjectName("page")
            v = QVBoxLayout(w)
            v.setContentsMargins(22, 18, 22, 18)
            v.setSpacing(8)
            v.addWidget(label(t, "h1"))
            fn(v)
            if fn != self.fresh:                 # там прокрутка на всю высоту
                v.addStretch(1)
            self.stack.addWidget(w)
            self.list.addItem(t)
        self.list.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.list.setCurrentRow(0)
        self.checker = Checker(self)
        self.checker.done.connect(self.checked)
        dress(self)

    def cfg(self, key: str, value: Any) -> None:
        self.st.cfg[key] = value
        self.st.save_cfg()

    def combo(self, v: QVBoxLayout, title: str, items: list[tuple[str, str]], cur: str, fn: Callable[[str], None]) -> Combo:
        c = Combo()
        for k, t in items:
            c.addItem(t, k)
        c.setCurrentIndex(max(c.findData(cur), 0))
        c.activated.connect(lambda i: fn(c.itemData(i)))
        c.setFixedWidth(240)
        r = QHBoxLayout()
        r.addWidget(label(title), 1)
        r.addWidget(c)
        v.addLayout(r)
        return c

    def look(self, v: QVBoxLayout) -> None:
        def style(key: str) -> Callable[[str], None]:
            def put(x: str) -> None:
                self.cfg(key, x)
                self.win.apply_style()
                dress(self)
                self.c_acc.setEnabled(self.st.cfg["theme"] in OLD)
                self.themes.update()
            return put
        self.themes = Gallery(self.st.cfg.get("theme", ""))
        self.themes.picked.connect(style("theme"))
        v.addWidget(self.themes)
        self.c_acc = self.combo(v, "Акцент прежних тем", [(k, a[0]) for k, a in ACCENTS.items()], self.st.cfg.get("accent", "orange"), style("accent"))
        self.c_acc.setEnabled(self.st.cfg.get("theme") in OLD)
        v.addWidget(label("В «Синьке» и «Чёрном поле» лист схемы на экране тёмный, в остальных темах белый. DXF и документы от темы не зависят.", "sub", True))
        self.combo(v, "Схема рядом с данными", [("auto", "сама: длинный лист — снизу"), ("right", "справа"), ("below", "снизу")], self.st.cfg.get("place", "auto"), lambda x: (self.cfg("place", x), self.win.place()))
        v.addWidget(label("Ширину панелей меняйте, перетаскивая границу. Режим «данные / вместе / схема» запоминается для каждой страницы.", "sub", True))

    def fresh(self, v: QVBoxLayout) -> None:
        v.addWidget(label("С этими значениями открывается каждый новый проект. На открытые проекты настройка не влияет.", "sub", True))
        own = self.st.cfg.setdefault("defaults", {})
        self.defs: dict[str, Edit] = {}
        for title, keys in DEFAULTS:
            f = QFrame()
            f.setObjectName("card")
            g = QGridLayout(f)
            g.setContentsMargins(14, 10, 14, 10)
            g.setColumnStretch(1, 1)
            g.addWidget(label(title, "h2"), 0, 0, 1, 2)
            for i, k in enumerate(keys, 1):
                e = Edit(FIELDS[k])
                if k in ("pref.pump", "pref.meter"):
                    form = type("F", (), {"rows": {k: (None, e)}, "reload": lambda s: None})()
                    fill_makers(self.st, form)
                e.put(own.get(k, FIELDS[k].default))
                e.changed.connect(lambda x, k=k: (own.__setitem__(k, x), self.st.save_cfg()))
                g.addWidget(label(FIELDS[k].title), i, 0)
                g.addWidget(e, i, 1)
                self.defs[k] = e
            v.addWidget(f)
        from PySide6.QtWidgets import QScrollArea
        body = QWidget()                          # полей много — раздел прокручивается
        inner = QVBoxLayout(body)
        inner.setContentsMargins(0, 0, 8, 0)
        while v.count() > 2:
            it = v.takeAt(2)
            if it.widget():
                inner.addWidget(it.widget())
        inner.addStretch(1)
        body.setObjectName("body")
        a = QScrollArea()
        a.setWidgetResizable(True)
        a.setWidget(body)
        v.addWidget(a, 1)

    def base(self, v: QVBoxLayout) -> None:
        c = QCheckBox("Режим администратора: разрешить правку базы, норм и правил")
        c.setChecked(self.st.admin)
        c.toggled.connect(self.win.set_admin)
        v.addWidget(c)
        assert self.st.db is not None
        self.where = label(f"Папка базы: {self.st.base}", "sub", True)
        v.addWidget(self.where)
        r = QHBoxLayout()
        r.addWidget(button("Выбрать папку…", lambda: (self.win.base(), self.where.setText(f"Папка базы: {self.st.base}"))))
        r.addWidget(button("Открыть папку", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.st.base)))))
        r.addStretch(1)
        v.addLayout(r)
        v.addWidget(label("Одну папку на сервере могут использовать несколько человек. Там же лежат шаблоны документов.", "sub", True))
        v.addSpacing(10)
        self.f_state = label("", "", True)
        v.addWidget(self.f_state)
        v.addWidget(button("Указать файл шрифта…", self.pick_font), alignment=Qt.AlignmentFlag.AlignLeft)
        self.font_state()

    def font_state(self) -> None:
        self.f_state.setText("Чертёжный шрифт GOST type B: " + ("найден." if font.gost_file() else "не найден. Схема на экране показана похожим шрифтом, в чертеже имя шрифта останется правильным."))

    def pick_font(self) -> None:
        self.win.set_font()
        self.font_state()

    def issue(self, v: QVBoxLayout) -> None:
        self.out = label("", "", True)
        v.addWidget(self.out)

        def show() -> None:
            self.out.setText("Документы выпускаются " + (f"в папку {self.st.cfg['out']}" if self.st.cfg.get("out") else "в папку проекта"))

        def pick() -> None:
            d = QFileDialog.getExistingDirectory(self, "Куда выпускать документы", self.st.cfg.get("out") or str(Path.home()))
            if d:
                self.cfg("out", d)
                show()
                self.st.changed.emit()
        r = QHBoxLayout()
        r.addWidget(button("Другая папка…", pick))
        r.addWidget(button("Папка проекта", lambda: (self.st.cfg.pop("out", None), self.st.save_cfg(), show(), self.st.changed.emit())))
        r.addStretch(1)
        v.addLayout(r)
        v.addWidget(label("Имена, цвета и толщины слоёв DXF можно заменить своими: файл layers.json в папке базы, образец — в руководстве.", "sub", True))
        show()

    def about(self, v: QVBoxLayout) -> None:
        v.addWidget(label(f"{APP}, версия {VERSION}", "h2"))
        self.upd = label("", "sub", True)
        self.b_upd = button("Проверить обновление", self.check)
        self.link = ""
        v.addWidget(self.b_upd, alignment=Qt.AlignmentFlag.AlignLeft)
        v.addWidget(self.upd)
        c = QCheckBox("Проверять раз в день при запуске")
        c.setChecked(self.st.cfg.get("updates", True))
        c.toggled.connect(lambda x: self.cfg("updates", x))
        v.addWidget(c)
        v.addWidget(label("Программа обращается только к странице выпусков на GitHub. Данные проектов никуда не отправляются.", "sub", True))
        v.addSpacing(10)
        for t, f in (("Руководство", paths.data_dir() / "guide.html"), ("Лицензии", paths.data_dir() / "licenses.txt"), ("Журнал программы", paths.user_dir() / "vk.log")):
            v.addWidget(button(t, lambda f=f: QDesktopServices.openUrl(QUrl.fromLocalFile(str(f))), "link"), alignment=Qt.AlignmentFlag.AlignLeft)

    def check(self) -> None:
        if self.link:
            QDesktopServices.openUrl(QUrl(self.link))
            return
        self.b_upd.setEnabled(False)
        self.upd.setText("Проверяю…")
        self.checker.start()

    def checked(self, res: Any, err: str) -> None:
        self.b_upd.setEnabled(True)
        self.upd.setText(err or (f"Есть версия {res['version']}. Закройте программу и запустите скачанный установщик — проекты и база сохранятся." if res else "Установлена последняя версия."))
        if res:
            self.link = res["url"]
            self.b_upd.setText(f"Скачать {res['version']}")
            self.win.offer(res)


class Search(QDialog):
    """Ctrl+K: страницы, поля, позиции, действия. Enter — перейти."""

    def __init__(self, win: Any, items: list[tuple[str, str, Callable[[], Any]]]):
        super().__init__(win, Qt.WindowType.Popup)
        self.items = items
        self.resize(560, 420)
        v = QVBoxLayout(self)
        v.setContentsMargins(10, 10, 10, 8)
        self.edit = QLineEdit()
        self.edit.setPlaceholderText("Поле, страница, позиция, марка или действие")
        self.edit.textChanged.connect(self.fill)
        self.edit.installEventFilter(self)
        v.addWidget(self.edit)
        self.list = QListWidget()
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemClicked.connect(lambda _: self.run())
        v.addWidget(self.list, 1)
        v.addWidget(label("↑↓ — выбрать, Enter — перейти, Esc — закрыть", "sub"))
        g = win.geometry()
        self.move(win.mapToGlobal(win.rect().topLeft()).x() + (g.width() - self.width()) // 2, win.mapToGlobal(win.rect().topLeft()).y() + 70)
        self.fill("")
        dress(self)
        self.edit.setFocus()

    def fill(self, text: str) -> None:
        words = text.lower().replace("ё", "е").split()
        self.list.clear()
        hits = []
        for i, (kind, title, _) in enumerate(self.items):
            t = f"{title} {kind}".lower().replace("ё", "е")
            if all(w in t for w in words):
                hits.append((not title.lower().startswith(words[0]) if words else False, i, kind, title))
        for _, i, kind, title in sorted(hits)[:60]:
            it = QListWidgetItem(f"{title}   ·   {kind}")
            it.setData(Qt.ItemDataRole.UserRole, i)
            self.list.addItem(it)
        self.list.setCurrentRow(0)

    def eventFilter(self, o: Any, ev: Any) -> bool:
        if ev.type() == ev.Type.KeyPress:
            if ev.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
                n = self.list.count()
                if n:
                    self.list.setCurrentRow((self.list.currentRow() + (1 if ev.key() == Qt.Key.Key_Down else -1)) % n)
                return True
            if ev.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.run()
                return True
        return False

    def run(self) -> None:
        it = self.list.currentItem()
        if it:
            self.accept()
            self.items[it.data(Qt.ItemDataRole.UserRole)][2]()


class History(QDialog):
    """Журнал правок сеанса: щелчок возвращает проект к этому месту, вперёд тоже можно."""

    def __init__(self, st: State, win: QWidget):
        super().__init__(win)
        import json
        self.st = st
        self.setWindowTitle("Журнал правок")
        self.resize(620, 480)
        v = QVBoxLayout(self)
        v.addWidget(label("Правки с открытия проекта, свежие сверху. Дважды щёлкните строку, чтобы вернуться к состоянию сразу после неё.", "sub", True))
        self.list = QListWidget()
        self.list.setWordWrap(True)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.addWidget(self.list, 1)
        states = [json.loads(a) for a in [*st.history, st.current, *reversed(st.future)]]
        now = len(st.history)
        for i in range(len(states) - 1, -1, -1):
            t = "; ".join(diff.changes(states[i - 1], states[i])[:3]) or "без изменений" if i else "Начало сеанса"
            it = QListWidgetItem(("▶ " if i == now else "    ") + t + ("   (отменено)" if i > now else ""))
            it.setData(Qt.ItemDataRole.UserRole, now - i)
            self.list.addItem(it)
        self.list.setCurrentRow(len(states) - 1 - now)
        self.list.itemDoubleClicked.connect(lambda _: self.back())
        r = QHBoxLayout()
        r.addStretch(1)
        r.addWidget(button("Вернуться сюда", self.back, "pri"))
        r.addWidget(button("Закрыть", self.reject))
        v.addLayout(r)
        dress(self)

    def back(self) -> None:
        it = self.list.currentItem()
        n = it.data(Qt.ItemDataRole.UserRole) if it else 0
        self.accept()
        if n:
            self.st.go_history(n)


__all__ = ["Settings", "Search", "History", "QMessageBox"]
