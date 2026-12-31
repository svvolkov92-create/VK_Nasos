"""Поля формы: значение, единица, статус, источник. Строятся по описанию из vkcore.schema."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QDate, QEvent, QPointF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QAbstractItemView, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMenu, QPushButton, QScrollArea, QSizePolicy, QStackedWidget, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget

from vkcore.excelio import read
from vkcore.project import ASSUMED, SET
from vkcore.schema import F, Group, main, visible
from vkcore.units import UNITS, fmt

from .state import State
from .style import C


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    q = QLabel(text)
    if name:
        q.setObjectName(name)
    q.setWordWrap(wrap)
    return q


def button(text: str, fn: Callable[[], Any], name: str = "") -> QPushButton:
    b = QPushButton(text)
    if name:
        b.setObjectName(name)
    b.clicked.connect(lambda: fn())
    return b


def plural(n: int, one: str, few: str, many: str) -> str:
    return one if n % 10 == 1 and n % 100 != 11 else few if n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14) else many


def set_st(w: QWidget, st: str) -> None:
    if w.property("st") != st:
        w.setProperty("st", st)
        w.style().unpolish(w)
        w.style().polish(w)


class Combo(QComboBox):
    """Список, который не меняется от колёсика мыши при прокрутке формы."""

    def __init__(self) -> None:
        super().__init__()
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(10)

    def wheelEvent(self, e: Any) -> None:
        e.ignore()


class Edit(QWidget):
    """Редактор одного значения. changed(значение в СИ) — только при верном вводе."""
    changed = Signal(object)

    def __init__(self, f: F, unit: str | None = None, plain: bool = False, alt: bool = False, key: str = ""):
        """plain — одна единица без выбора: для узких мест. Другую можно вписать словами: «4,5 бар».
        alt — под полем то же число в другой единице. key — имя поля проекта: по нему подсвечивается схема."""
        super().__init__()
        self.f, self.value, self.quiet, self.key, self.limit = f, None, False, key, None
        out = QVBoxLayout(self)
        out.setContentsMargins(0, 0, 0, 0)
        out.setSpacing(1)
        lay = QHBoxLayout()
        lay.setSpacing(6)
        out.addLayout(lay)
        self.alt = label("", "alt") if alt and f.kind == "num" and len(UNITS[f.unit]) > 1 else None
        if self.alt:
            self.alt.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)      # длинная подпись не раздвигает страницу
            out.addWidget(self.alt)
            self.alt.hide()
        self.unit: QComboBox | None = None
        self.w: Any
        if f.kind == "bool":
            self.w = QCheckBox()
            self.w.toggled.connect(self._commit)
        elif f.kind == "choice":
            self.w = Combo()
            for v, t in f.options:
                self.w.addItem(t, v)
            self.w.currentIndexChanged.connect(self._commit)
        else:
            self.w = QLineEdit()
            self.w.textEdited.connect(self._commit)
            self.w.editingFinished.connect(self._finish)
            self.w.returnPressed.connect(self._enter)
            if f.kind == "date":
                self.w.setPlaceholderText("дд.мм.гггг")
        lay.addWidget(self.w, 1)
        fam = UNITS[f.unit] if f.kind == "num" else {}
        self.u = unit or next(iter(fam), "")
        if len(fam) > 1 and not plain:
            self.unit = Combo()
            self.unit.setMinimumContentsLength(4)
            self.unit.addItems(list(fam))
            self.unit.setCurrentText(self.u)
            self.unit.currentTextChanged.connect(self._unit)
            self.unit.setFixedWidth(78)
            lay.addWidget(self.unit)
        elif self.u:
            q = label(self.u, "sub")
            q.setFixedWidth(46)
            lay.addWidget(q)

    def _enter(self) -> None:
        """Enter: окно само решает, какое поле следующее."""
        fn = getattr(self.window(), "next_field", None)
        if fn and self.key:
            fn(self)

    def show_alt(self) -> None:
        """То же число в другой единице и сколько осталось до предела."""
        if self.alt is None:
            return
        fam, v = UNITS[self.f.unit], self.value
        self.alt.setVisible(isinstance(v, (int, float)))
        if isinstance(v, (int, float)):
            u = next(a for a in fam if a != self.u)
            t = f"= {fmt(v / fam[u], 2)} {u}"
            if self.limit is not None:
                left = self.limit - v
                t += f"; {'до предела' if left >= 0 else 'выше предела'} {fmt(self.limit, 0)} м {'ещё' if left >= 0 else 'на'} {fmt(abs(left), 1, True)} м"
            self.alt.setText(t)
            self.alt.setToolTip(t)

    def _unit(self, u: str) -> None:
        self.u = u
        self.put(self.value)

    def put(self, v: Any) -> None:
        self.quiet, self.value = True, v
        if self.f.kind == "bool":
            self.w.setChecked(bool(v))
        elif self.f.kind == "choice":
            self.w.setCurrentIndex(self.w.findData(v))
        elif v in (None, ""):
            self.w.setText("")
        elif self.f.kind == "num":
            self.w.setText(fmt(v / UNITS[self.f.unit][self.u], max(self.f.nd, 3), strip=True))
        else:
            self.w.setText(str(v))
        self.w.setToolTip("")
        self.quiet = False
        self.show_alt()

    def _commit(self, *_: Any) -> None:
        if self.quiet:
            return
        try:
            if self.f.kind == "bool":
                v = self.w.isChecked()
            elif self.f.kind == "choice":
                v = self.w.currentData()
            elif self.f.kind == "date" and self.w.text().strip() and not QDate.fromString(self.w.text().strip(), "dd.MM.yyyy").isValid():
                raise ValueError("дата: дд.мм.гггг")
            else:
                v = read(self.f, self.w.text(), self.u if self.f.kind == "num" else None)
        except ValueError as e:
            set_st(self.w, "bad")
            self.w.setToolTip(str(e))
            return
        self.w.setToolTip("")
        if self.w.property("st") == "bad":
            set_st(self.w, "")
        if v != self.value:
            self.value = v
            self.show_alt()
            self.changed.emit(v)

    def _finish(self) -> None:
        if self.w.property("st") == "bad":
            set_st(self.w, "")
            self.put(self.value)              # неверный ввод не принят: вернуть прежнее значение
        elif self.f.kind == "num" and set(self.w.text()) - set("0123456789,.- "):
            self.put(self.value)              # «6 бар» или «2×180+40» — показать результат


LIMITED = {"tu.h_gar", "tu.h_max", "inlet.prv_set", "ps.prv_floor_set"}      # напоры, которые сравнивают с пределом у прибора


TWO = 900                          # с этой ширины поля карточки стоят в два столбца


class Form(QFrame):
    """Карточка группы полей проекта. Главные поля сверху, остальные — под строкой «Ещё полей»."""

    def __init__(self, st: State, group: Group, title: bool = True, compact: bool = False):
        """compact — для карточки поверх схемы: узкие подписи, без отметок статуса."""
        super().__init__()
        self.setObjectName("plain" if compact else "card")
        self.compact = compact
        self.st, self.group = st, group
        self.rows: dict[str, tuple[QLabel, Edit, QPushButton, F]] = {}
        g = self.g = QGridLayout(self)
        g.setContentsMargins(*((0, 0, 0, 0) if compact else (16, 12, 16, 14)))
        g.setHorizontalSpacing(8 if compact else 12)
        g.setVerticalSpacing(7)
        g.setColumnStretch(1, 1)
        self.placed: Any = None                # как поля разложены сейчас
        if title:
            g.addWidget(label(group.title, "h2"), 0, 0, 1, 7)
        self.top = int(title)
        self.wide = compact or st.cfg.get("wide", {}).get(group.key, False)
        self.b_more = button("", self.toggle, "more")
        self.b_more.hide()
        rest = [] if compact else [f for f in group.fields if not main(f.key)]
        self.rest = [f.key for f in rest]
        for f in [*(f for f in group.fields if f not in rest), *rest]:
            t = label(f.title + (" *" if f.required else ""), wrap=True)
            t.setMinimumWidth(120 if compact else 170)
            t.setMaximumWidth(140 if compact else 300)
            if f.help:
                t.setToolTip(f.help)
            e = Edit(f, alt=True, key=f.key)
            e.setMaximumWidth(460)
            e.changed.connect(lambda v, k=f.key: self.set(k, v))
            chip = QPushButton("")
            chip.setObjectName("chip")
            chip.setFixedWidth(92)
            chip.clicked.connect(lambda _=False, k=f.key, c=chip: self.menu(k, c))
            if e.alt:
                t.setContentsMargins(0, 5, 0, 0)
            for w in (t, e, chip):
                w.setParent(self)
            self.rows[f.key] = (t, e, chip, f)
        st.replaced.connect(self.reload)
        st.changed.connect(self.sync)
        self.reload()

    def space(self) -> int:
        """Ширина под карточку. Своя не годится: два столбца не дали бы ей сузиться обратно."""
        w = self.parentWidget()
        while w is not None and not isinstance(w, QScrollArea):
            w = w.parentWidget()
        return w.viewport().width() - 8 if w is not None else self.width()

    def flow(self) -> None:
        """Разложить видимые поля: на широкой странице — в два столбца, порядок сверху вниз."""
        two = not self.compact and self.space() >= TWO
        parts = [[k for k in self.rows if (k in self.rest) == r and not self.rows[k][0].isHidden()] for r in (False, True)]
        shape = two, parts
        if shape == self.placed:
            return
        self.placed = shape
        g, n = self.g, self.top
        for row in self.rows.values():
            for w in row[:3]:
                g.removeWidget(w)
        g.removeWidget(self.b_more)
        g.setColumnMinimumWidth(3, 18 if two else 0)
        g.setColumnStretch(5, int(two))
        for i, keys in enumerate(parts):
            if i:
                g.addWidget(self.b_more, n, 0, 1, 7)
                n += 1
            half = -(-len(keys) // 2) if two else len(keys)
            for j, k in enumerate(keys):
                t, e, chip, _ = self.rows[k]
                r, c = n + j % half, 4 * (j // half)
                top = Qt.AlignmentFlag.AlignTop if e.alt else Qt.AlignmentFlag(0)
                g.addWidget(t, r, c, top)
                g.addWidget(e, r, c + 1)
                g.addWidget(chip, r, c + 2, top)
            n += half

    def resizeEvent(self, e: Any) -> None:
        super().resizeEvent(e)
        self.flow()

    def set(self, key: str, v: Any) -> None:
        self.st.project.set(key, v)
        self.st.touch()
        self.marks()

    def toggle(self) -> None:
        self.wide = not self.wide
        self.st.cfg.setdefault("wide", {})[self.group.key] = self.wide
        self.st.save_cfg()
        self.marks()

    def reveal(self, key: str) -> None:
        """Поле свёрнуто, а к нему перешли: развернуть остальные."""
        if not self.wide and not main(key):
            self.wide = True
            self.marks()

    def reload(self) -> None:
        for key, (_, e, _, _) in self.rows.items():
            g, k = key.split(".")
            e.put(self.st.project.data[g][k])
        self.marks()

    def sync(self) -> None:
        """То же поле могли поменять в другом месте — в карточке на схеме или на другой странице."""
        for key, (_, e, _, _) in self.rows.items():
            g, k = key.split(".")
            if e.value != self.st.project.data[g][k]:
                e.put(self.st.project.data[g][k])
        self.marks()

    def marks(self) -> None:
        d = self.st.project.data
        used = {**self.st.result.x.get("auto", {}), **{g.key: g.used for g in self.st.result.gaps if g.used != "пусто"}}          # что программа взяла вместо пустого
        wrong = {g.key: g for g in self.st.result.wrong}
        lim = self.st.norms.data["h_max_device"]["value"]
        more = 0
        for key, (t, e, chip, f) in self.rows.items():
            g, k = key.split(".")
            show, v, s = visible(f, d), d[g][k], self.st.project.status(key)
            if show and not self.compact and not main(key):
                more += 1
                show = self.wide or key in wrong or f.required and v in (None, "")       # то, что нужно исправить, не прячем
            if key in LIMITED and e.limit != lim:
                e.limit = lim
                e.show_alt()
            for w in (t, e):
                w.setVisible(show)
            empty = v in (None, "")
            if f.kind not in ("bool", "choice", "date"):
                e.w.setPlaceholderText(used.get(key, ""))
            bad = wrong.get(key)
            set_st(e.w, "miss" if bad or empty and f.required else ASSUMED if s == ASSUMED and not empty and f.kind not in ("bool",) else "")
            chip.setVisible(show and not self.compact and not empty and f.kind != "bool" and bool(s))
            chip.setText(s)
            set_st(chip, s)
            src = self.st.project.meta.get(key, {}).get("source", "")
            if bad:                                    # число вне пределов: расчёт идёт не по нему
                chip.setText(bad.used)
                set_st(chip, "wrong")
                chip.setToolTip(bad.hint)
                chip.setFixedWidth(max(92, chip.sizeHint().width()))
                continue
            chip.setFixedWidth(92)
            chip.setToolTip((f"Источник: {src}\n" if src else "Источник не указан\n") + "Щёлкните, чтобы подтвердить значение или указать источник")
        self.b_more.setVisible(more > 0)
        self.b_more.setText(("▾  Свернуть: " if self.wide else "▸  Ещё ") + f"{more} " + plural(more, "поле", "поля", "полей") + ("" if self.wide else ": приняты по нормам и умолчаниям, трогать не обязательно"))
        self.flow()

    def menu(self, key: str, chip: QPushButton) -> None:
        p = self.st.project
        if chip.property("st") == "wrong":             # подтверждать нечего, надо исправить
            self.rows[key][1].w.setFocus()
            return
        m = QMenu(self)
        m.addAction("Подтвердить: задано", lambda: self.status(key, SET))
        m.addAction("Пометить допущением", lambda: self.status(key, ASSUMED))

        def ask() -> None:
            t, ok = QInputDialog.getText(self, "Источник", "Документ, пункт:", text=p.meta.get(key, {}).get("source", ""))
            if ok:
                p.meta.setdefault(key, {"status": SET})["source"] = t
                self.status(key, SET)
        m.addAction("Указать источник…", ask)
        m.exec(chip.mapToGlobal(chip.rect().bottomLeft()))

    def status(self, key: str, s: str) -> None:
        self.st.project.meta.setdefault(key, {"source": ""})["status"] = s
        self.st.touch()
        self.marks()


class Page(QWidget):
    """Страница: заголовок, пояснение, прокручиваемое содержимое."""

    def __init__(self, title: str, sub: str = "", scroll: bool = True):
        super().__init__()
        self.setObjectName("page")
        out = QVBoxLayout(self)
        out.setContentsMargins(18, 14, 18, 12)
        out.setSpacing(8)
        out.addWidget(label(title, "h1"))
        if sub:
            out.addWidget(label(sub, "sub", True))
        if scroll:
            area = QScrollArea()
            area.setWidgetResizable(True)
            body = QWidget()
            body.setObjectName("body")
            self.box = QVBoxLayout(body)
            self.box.setContentsMargins(0, 2, 8, 2)
            self.box.setSpacing(12)
            area.setWidget(body)
            out.addWidget(area, 1)
        else:
            self.box = QVBoxLayout()
            self.box.setSpacing(8)
            out.addLayout(self.box, 1)

    def resizeEvent(self, e: Any) -> None:
        super().resizeEvent(e)
        for f in self.findChildren(Form):
            f.flow()

    # ------------------------------------------------------------ пересчёт видит только открытая страница
    stale = False                      # данные изменились, пока страница была закрыта
    fresh: Any = None

    def live(self, st: Any, fresh: Any) -> None:
        """Перечитывать результат после пересчёта. Закрытая страница ждёт, пока её откроют: иначе каждая правка обновляла бы их все."""
        self.fresh = fresh
        st.changed.connect(self.tick)

    def tick(self) -> None:
        box = self.parentWidget()
        if isinstance(box, QStackedWidget) and box.currentWidget() is not self:
            self.stale = True
        else:
            self.fresh()

    def wake(self) -> None:
        if self.stale:
            self.stale = False
            self.fresh()


class Table(QTableWidget):
    def __init__(self, head: list[str], widths: list[int], stretch: int = -1):
        super().__init__(0, len(head))
        self.setHorizontalHeaderLabels(head)
        self.verticalHeader().hide()
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setWordWrap(True)
        h = self.horizontalHeader()
        for i, w in enumerate(widths):
            self.setColumnWidth(i, w)
        if stretch >= 0:
            h.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def fill(self, rows: list[list[Any]], colors: dict[int, str] | None = None, data: list[Any] | None = None, keep: bool = True) -> None:
        cur = self.currentRow() if keep else -1
        pos = self.verticalScrollBar().value()
        self.blockSignals(True)
        self.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, v in enumerate(row):
                it = QTableWidgetItem("" if v is None else str(v))
                if colors and i in colors:
                    it.setForeground(QColor(colors[i]))
                if data:
                    it.setData(Qt.ItemDataRole.UserRole, data[i])
                self.setItem(i, j, it)
        self.resizeRowsToContents()
        if 0 <= cur < len(rows):
            self.selectRow(cur)
        self.blockSignals(False)
        self.verticalScrollBar().setValue(pos)

    def resizeEvent(self, e: Any) -> None:
        super().resizeEvent(e)
        self.resizeRowsToContents()              # высота строк зависит от ширины столбцов, а она известна только здесь

    def current(self) -> Any:
        it = self.item(self.currentRow(), 0)
        return it.data(Qt.ItemDataRole.UserRole) if it else None


# рисунки кнопок на сетке 18×18: ломаные и окружности (x, y, r)
ICONS: dict[str, list[tuple]] = {
    "layers": [((9, 3), (16, 7), (9, 11), (2, 7), (9, 3)), ((2, 11), (9, 15), (16, 11))], "move": [((9, 2), (9, 16)), ((2, 9), (16, 9)), ((7, 4), (9, 2), (11, 4)), ((7, 14), (9, 16), (11, 14)), ((4, 7), (2, 9), (4, 11)), ((14, 7), (16, 9), (14, 11))],
    "status": [(9, 9, 6.5), ((6, 9), (8, 11), (12, 7))], "plus": [((4, 9), (14, 9)), ((9, 4), (9, 14))], "minus": [((4, 9), (14, 9))], "fit": [((3, 7), (3, 3), (7, 3)), ((11, 3), (15, 3), (15, 7)), ((15, 11), (15, 15), (11, 15)), ((7, 15), (3, 15), (3, 11))],
    "window": [((10, 3), (15, 3), (15, 8)), ((15, 3), (9, 9)), ((13, 10), (13, 15), (3, 15), (3, 5), (8, 5))], "find": [(8, 8, 5), ((12, 12), (16, 16))], "gear": [((2, 5), (10, 5)), (12, 5, 2), ((14, 5), (16, 5)), ((2, 13), (4, 13)), (6, 13, 2), ((8, 13), (16, 13))],
    "undo": [((6, 3), (3, 6), (6, 9)), ((3, 6), (11, 6), (14, 8), (14, 12), (11, 14), (7, 14))], "redo": [((12, 3), (15, 6), (12, 9)), ((15, 6), (7, 6), (4, 8), (4, 12), (7, 14), (11, 14))], "data": [((3, 4), (15, 4)), ((3, 9), (15, 9)), ((3, 14), (15, 14))],
    "split": [((2, 3), (16, 3), (16, 15), (2, 15), (2, 3)), ((9, 3), (9, 15))], "scheme": [((2, 3), (16, 3), (16, 15), (2, 15), (2, 3)), ((4, 9), (7, 9)), (9, 9, 2), ((11, 9), (14, 9))], "x": [((5, 5), (13, 13)), ((13, 5), (5, 13))],
    "ruler": [((2, 11), (11, 2), (16, 7), (7, 16), (2, 11)), ((5, 8), (7, 10)), ((8, 5), (10, 7))], "turn": [((14, 5), (15, 9), (12, 9)), ((15, 9), (13, 13), (9, 14), (5, 12), (4, 8), (6, 4), (10, 3))], "pipes": [((2, 6), (9, 6), (9, 13), (16, 13)), ((2, 9), (6, 9), (6, 16)), ((12, 4), (12, 10), (16, 10))],
    "walk": [((2, 16), (6, 2)), ((16, 16), (12, 2)), ((9, 15), (9, 12)), ((9, 9), (9, 6.5)), ((9, 4), (9, 2.5))], "hang": [((2, 3), (16, 3)), ((9, 3), (9, 8)), (9, 11.5, 3.5)], "flow": [((2, 6), (12, 6)), ((9, 3), (12, 6), (9, 9)), ((6, 12), (16, 12)), ((13, 9), (16, 12), (13, 15))], "play": [((6, 4), (14, 9), (6, 14), (6, 4))], "copy": [((6, 6), (15, 6), (15, 15), (6, 15), (6, 6)), ((12, 3), (3, 3), (3, 12))], "compare": [((2, 3), (16, 3), (16, 15), (2, 15), (2, 3)), ((9, 1), (9, 17)), ((4, 9), (7, 9)), ((5.5, 7), (4, 9), (5.5, 11)), ((11, 9), (14, 9)), ((12.5, 7), (14, 9), (12.5, 11))], "below": [((2, 3), (16, 3), (16, 15), (2, 15), (2, 3)), ((2, 9), (16, 9))],
    "folder": [((2, 5), (7, 5), (9, 7), (16, 7), (16, 15), (2, 15), (2, 5))], "tiles": [((3, 3), (8, 3), (8, 8), (3, 8), (3, 3)), ((10, 3), (15, 3), (15, 8), (10, 8), (10, 3)), ((3, 10), (8, 10), (8, 15), (3, 15), (3, 10)), ((10, 10), (15, 10), (15, 15), (10, 15), (10, 10))],
    "house": [((2, 9), (9, 3), (16, 9)), ((4, 8), (4, 15), (14, 15), (14, 8)), ((7.5, 15), (7.5, 11), (10.5, 11), (10.5, 15))], "people": [(6.5, 6, 2.5), ((2, 15), (2.5, 11.5), (6.5, 10), (10.5, 11.5), (11, 15)), (12.5, 7, 2), ((12.5, 10.5), (15.5, 11.5), (16, 15))],
    "pump": [(9, 9, 6.5), ((6.5, 5.5), (13, 9), (6.5, 12.5), (6.5, 5.5))], "calc": [((4, 2), (14, 2), (14, 16), (4, 16), (4, 2)), ((6, 5), (12, 5)), ((6, 9), (8, 9)), ((10, 9), (12, 9)), ((6, 12.5), (8, 12.5)), ((10, 12.5), (12, 12.5))],
    "doc": [((4, 2), (11, 2), (14, 5), (14, 16), (4, 16), (4, 2)), ((6.5, 8), (11.5, 8)), ((6.5, 11), (11.5, 11))], "book": [((9, 4), (6, 3), (2, 3), (2, 14), (6, 14), (9, 15.5), (12, 14), (16, 14), (16, 3), (12, 3), (9, 4)), ((9, 4), (9, 15.5))], "left": [((11, 4), (6, 9), (11, 14))], "right": [((7, 4), (12, 9), (7, 14))],
    "erase": [((3, 15), (15, 15)), ((4, 11), (11, 4), (15, 8), (8, 15), (4, 11)), ((8, 7), (12, 11))],
}


def icon(name: str, color: str = "") -> QIcon:
    pm = QPixmap(36, 36)
    pm.fill(Qt.GlobalColor.transparent)
    q = QPainter(pm)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    q.scale(2, 2)
    q.setPen(QPen(QColor(color or C.INK), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    for p in ICONS[name]:
        if isinstance(p[0], tuple):
            q.drawPolyline(QPolygonF([QPointF(*a) for a in p]))
        else:
            q.drawEllipse(QPointF(p[0], p[1]), p[2], p[2])
    q.end()
    return QIcon(pm)


class RowButton(QPushButton):
    """Строка списка во всю ширину: длинный текст сокращается, целиком — в подсказке."""

    def __init__(self, text: str, fn: Callable[[], Any], ic: QIcon | None = None):
        super().__init__()
        self.setObjectName("row")
        self.full = text
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setToolTip(text)
        self.setAccessibleName(text)
        if ic:
            self.setIcon(ic)
        self.clicked.connect(lambda: fn())

    def resizeEvent(self, e: Any) -> None:
        self.setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, self.width() - (46 if not self.icon().isNull() else 24)))
        super().resizeEvent(e)


class IconButton(QToolButton):
    """Кнопка с рисунком; рисунок перекрашивается при смене темы."""

    def __init__(self, name: str, tip: str, fn: Callable[[], Any] | None = None, check: bool = False, menu: QMenu | None = None):
        super().__init__()
        self.setObjectName("ic")
        self.name_ = name
        self.setToolTip(tip)
        self.setAccessibleName(tip)
        self.setCheckable(check)
        self.setIconSize(QSize(18, 18))
        self.paint_icon()
        if menu:
            self.setMenu(menu)
            self.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        if fn:
            self.clicked.connect(lambda: fn())

    def paint_icon(self) -> None:
        self.setIcon(icon(self.name_))


def tool(text: str, fn: Callable[[], Any] | None = None, menu: QMenu | None = None, tip: str = "") -> QToolButton:
    b = QToolButton()
    b.setText(text)
    b.setToolTip(tip)
    if menu:
        b.setMenu(menu)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    if fn:
        b.clicked.connect(lambda: fn())
    return b


__all__ = ["IconButton", "RowButton", "icon", "Edit", "Form", "Page", "Table", "Combo", "QEvent", "button", "label", "tool", "set_st", "plural"]
