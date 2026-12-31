"""Подбор: все позиции схемы таблицей; под раскрытой строкой — документы изготовителя и выбор марки из базы."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QScrollArea, QVBoxLayout, QWidget

from vkcore import papers, select, sets
from vkcore.charts import pump_chart
from vkcore.equipdb import EquipError
from vkcore.result import Option
from vkcore.scheme import El, SpecRow
from vkcore.units import M3H, fmt, parse

from .grid import Cell, Col, Grid, Line
from .groups import FamiliesView, Trio
from .pages_in import clear
from .papers_ui import PaperPanel, handle, marks_of
from .preview import HAND, fill_makers, set_mark, take
from .state import State
from .style import C
from .widgets import Combo, Page, Table, button, label, set_st, tool

GROUPS = [("all", "Все виды"), ("pumps", "Насосы и счётчики"), ("arm", "Арматура и баки"), ("kip", "Приборы и прочее")]
CHIPS = {"": "Все", "none": "Нет марки", "bad": "Не подходит", "old": "Устарело", "pre": "Предварительно", "ok": "Подобрано"}
MODES = {"list": ("Насосы и позиции", "Позиции"), "groups": ("Арматура группами", "Группами")}      # обычная и короткая подпись
PUMP = ["", "Изготовитель", "Марка", "DN", "Режим", "Запас", "КПД", "кВт", "Масса", "Вывод", "Документы"]
METER = ["", "Изготовитель", "Марка", "DN", "Потери", "При пожаре", "Qmin", "Qmax", "Масса", "Вывод", "Документы"]
OTHER = ["", "Изготовитель", "Марка", "DN", "PN", "Потери", "Присоединение", "Габариты", "Масса", "Вывод", "Документы"]
W = {"pump": [24, 108, 116, 40, 118, 62, 52, 52, 62, 180, 92], "meter": [24, 114, 130, 40, 80, 96, 60, 60, 62, 200, 92], "": [24, 108, 180, 44, 44, 70, 124, 120, 62, 180, 92]}

COLS = [Col("Поз.", 46, right=True), Col("Наименование", 150, 6), Col("Тип, марка", 104, 3), Col("Изготовитель", 92, 2, 600), Col("Кол.", 46, right=True), Col("Документы", 128, 1), Col("", 30)]
LEGEND = "Пс — паспорт, РЭ — руководство, Ср — сертификат или декларация, СИ — утверждение типа, Кт — каталог. Красный пунктир: файла нет. Жёлтый: сверить марку или срок."


class SelectPage(Page):
    shown_el = Signal(str)                      # показать элемент на схеме

    def __init__(self, st: State):
        super().__init__("Подбор оборудования", "Арматуру удобно подбирать группами: серия ставится сразу на все одинаковые изделия. Щёлкните позицию в списке — под ней откроются документы изготовителя и выбор марки.", False)
        self.st = st
        self.cur: str | None = None             # позиция, у которой открыт выбор марки: ключ её первого элемента
        self.open: set[str] = set()             # раскрытые позиции
        self.rows: list[SpecRow] = []
        self.panels: dict[str, PaperPanel] = {}
        self.shape: object = None
        self.mine: dict[str, Any] | None = None # свои ссылки, прочитанные один раз на список вариантов
        self.shown: list[Option] = []
        self.tight = False
        self.listed: str | None = None          # для какой позиции собран список изготовителей
        self.later = QTimer(self, singleShot=True, interval=0)
        self.later.timeout.connect(self.reveal)
        bar = QHBoxLayout()
        self.b_mode: dict[str, QPushButton] = {}
        two = QHBoxLayout()
        two.setSpacing(0)
        for k, (t, _) in MODES.items():
            b = QPushButton(t)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=k: self.set_view(k))
            two.addWidget(b)
            self.b_mode[k] = b
        bar.addLayout(two)
        self.flt = Combo()
        for k, t in GROUPS:
            self.flt.addItem(t, k)
        self.flt.currentIndexChanged.connect(lambda _: self.fill())
        bar.addWidget(self.flt)
        self.gap2 = QWidget()
        bar.addWidget(self.gap2, 1)
        self.l_maker = label("Насосы:")
        bar.addWidget(self.l_maker)
        self.maker = Combo()
        self.maker.setMinimumWidth(120)
        self.maker.setToolTip("Изготовитель, из которого программа подбирает все насосные группы")
        self.maker.activated.connect(self.set_maker)
        bar.addWidget(self.maker)
        self.b_sets = tool("Набор марок", menu=QMenu(self), tip="Запомнить серии этого объекта и поставить их на другой")
        self.b_sets.menu().aboutToShow.connect(self.sets)
        bar.addWidget(self.b_sets)
        self.b_fill = button("", self.fill_empty, "pri")
        self.b_fill.setToolTip("Поставить первую подходящую марку из базы всем позициям без марки. Выбранное вручную не меняется")
        bar.addWidget(self.b_fill)
        self.box.addLayout(bar)
        self.done = QWidget()                   # что сделано только что, и отмена
        row = QHBoxLayout(self.done)
        row.setContentsMargins(0, 0, 0, 0)
        self.l_done = label("", "", True)
        row.addWidget(self.l_done, 1)
        row.addWidget(button("Отменить", st.undo, "link"))
        self.undone = ""
        self.done.hide()
        self.box.addWidget(self.done)
        self.tools = QWidget()
        row = QHBoxLayout(self.tools)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        self.chips: dict[str, QPushButton] = {}
        self.want = ""                          # какой счётчик нажат: состояние позиций в списке
        for k in CHIPS:
            b = QPushButton()
            b.setObjectName("seg")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=k: self.set_want(k))
            row.addWidget(b)
            self.chips[k] = b
        row.addStretch(1)
        self.b_all, self.b_none = button("Раскрыть", lambda: self.expand(True), "link"), button("Свернуть", lambda: self.expand(False), "link")
        self.b_all.setToolTip("Раскрыть все позиции списка")
        self.b_none.setToolTip("Свернуть все позиции")
        row.addWidget(self.b_all)
        row.addSpacing(10)
        row.addWidget(self.b_none)
        self.box.addWidget(self.tools)
        self.fams = FamiliesView(st)
        self.fams.single.connect(self.go)
        self.box.addWidget(self.fams, 1)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("body")
        self.v = QVBoxLayout(body)
        self.v.setContentsMargins(0, 0, 8, 0)
        self.v.setSpacing(0)
        self.area.setWidget(body)
        self.box.addWidget(self.area, 1)
        self.hold = QWidget(self)               # здесь ждёт блок выбора марки, пока он не нужен
        self.hold.hide()
        w = self.low = QWidget(self.hold)
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 4, 0, 0)
        v.setSpacing(6)
        top = QHBoxLayout()
        self.head = label("Выбор марки", "h2")
        top.addWidget(self.head, 1)
        self.pill = label("", "pill")
        top.addWidget(self.pill, alignment=Qt.AlignmentFlag.AlignTop)
        v.addLayout(top)
        self.need = label("", "sub", True)
        v.addWidget(self.need)
        row = QHBoxLayout()
        self.b_pick = button("Выбрать", self.pick, "pri")
        self.b_auto = button("Выбор программы", self.auto)
        self.b_auto.setToolTip("Снять ручной выбор: насос снова подбирает программа")
        self.f_maker = Combo()
        self.f_maker.currentIndexChanged.connect(lambda _: self.variants())
        self.only = QCheckBox("подходящие")
        self.only.setChecked(True)
        self.only.toggled.connect(lambda _: self.variants())
        for a in (self.b_pick, self.b_auto, self.f_maker, self.only):
            row.addWidget(a)
        row.addStretch(1)
        self.b_full = button("", self.set_full, "link")
        row.addWidget(self.b_full)
        v.addLayout(row)
        self.full = False                       # насосы: три карточки или вся таблица
        self.trio = Trio()
        self.trio.take.connect(self.take_rec)
        v.addWidget(self.trio)
        low = QHBoxLayout()
        self.t = Table(PUMP, W["pump"], 9)
        self.t.itemSelectionChanged.connect(self.chart)
        self.t.itemDoubleClicked.connect(lambda _: self.pick())
        low.addWidget(self.t, 5)
        self.pic = QLabel()
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        low.addWidget(self.pic, 2)
        v.addLayout(low)
        self.hand = QWidget()
        g = QGridLayout(self.hand)
        g.setContentsMargins(0, 0, 0, 0)
        self.eds: dict[str, QLineEdit] = {}
        g.addWidget(label("Своя марка", "h2"), 0, 0)
        for i, (k, t) in enumerate(HAND):
            e = QLineEdit()
            e.setPlaceholderText(t)
            e.setToolTip(t)
            e.editingFinished.connect(lambda k=k: self.put(k))
            g.addWidget(e, 0, i + 1)
            self.eds[k] = e
        self.b_base = button("Запомнить в базе", self.to_base)
        self.b_base.setToolTip("Добавить эту марку в базу, чтобы в следующих проектах выбирать её из таблицы")
        g.addWidget(self.b_base, 0, len(HAND) + 1)
        v.addWidget(self.hand)
        self.set_view("list")
        self.live(st, self.refresh)

    def set_view(self, k: str) -> None:
        """list — насосы и отдельные позиции, groups — арматура группами."""
        self.view_ = k
        for a, b in self.b_mode.items():
            b.setChecked(a == k)
        self.area.setVisible(k == "list")
        self.tools.setVisible(k == "list")
        self.fams.setVisible(k == "groups")
        for w in (self.flt, self.l_maker, self.maker):
            w.setVisible(k == "list" and not self.tight)
        if k == "groups":
            self.fams.refresh()

    def set_full(self) -> None:
        self.full = not self.full
        self.detail()

    def take_rec(self, rec: dict[str, Any]) -> None:
        e = self.el()
        if e:
            take(self.st, e, rec)
            self.st.flush()

    def resizeEvent(self, e: Any) -> None:
        """Рядом со схемой места мало: второстепенные столбцы и график прячем."""
        super().resizeEvent(e)
        if self.tight != (self.width() < 780):
            self.tight = not self.tight
            for w in (self.l_maker, self.maker, self.flt):
                w.setVisible(not self.tight and self.view_ == "list")
            for w in (self.b_all, self.b_none):
                w.setVisible(not self.tight)
            for k, b in self.b_mode.items():
                b.setText(MODES[k][self.tight])
            self.columns()
            self.fill()

    def columns(self) -> None:
        for i in (3, 6, 7, 8):
            self.t.setColumnHidden(i, self.tight)

    # ---------------------------------------------------------------- верхняя таблица
    def kind(self, e: El) -> str:
        return "pumps" if e.kind in ("pump", "drain", "meter") else "kip" if e.kind in ("kip", "fire", "") else "arm"

    def refresh(self) -> None:
        assert self.st.db is not None
        makers = ["", *sorted({r["maker"] for r in self.st.db.items("pump") if r["maker"]})]
        if [self.maker.itemData(i) for i in range(self.maker.count())] != makers:
            self.maker.clear()
            for m in makers:
                self.maker.addItem(m or "любой изготовитель", m)
        self.maker.setCurrentIndex(max(self.maker.findData(self.st.project.data["pref"]["pump"]), 0))
        self.fill()
        if self.view_ == "groups":
            self.fams.refresh()

    def fill(self) -> None:
        r = self.st.result
        s = r.scheme
        self.b_fill.setVisible(bool(s))
        self.b_sets.setEnabled(bool(s))
        self.done.setVisible(bool(self.undone) and self.undone == self.st.current)
        if s is None:
            self.rows, self.cur = [], None
            self.count({})
            self.build({})
            return
        st, f = r.x["status"], self.flt.currentData()
        self.count({k: sum(1 for t in st.values() if t == k) for k in select.STATUS})
        head = {k: a.keys[0] for a in s.spec for k in a.keys}      # после правки позицию может возглавить другой элемент
        self.open = {head[k] for k in self.open if k in head}
        self.cur = head.get(self.cur or "")
        self.rows = [a for a in s.spec if (f == "all" or self.tight or self.kind(s.el(a.keys[0])) == f) and (not self.want or st[a.pos] == self.want or a.keys[0] in self.open)]
        self.build({k: it for it in papers.collect(r, self.st.shelf) for k in it.keys})

    def count(self, n: dict[str, int]) -> None:
        """Числа на кнопках. Пустые состояния не занимают места."""
        if self.want and not n.get(self.want):
            self.want = ""                      # последнюю такую позицию только что закрыли
        for k, b in self.chips.items():
            v = n.get(k, 0) if k else sum(n.values())
            b.setText(f"{CHIPS[k]} {v}")
            b.setVisible(bool(v))
            b.setChecked(k == self.want)
        self.b_fill.setText(f"Подобрать {n.get('none', 0)}")
        self.b_fill.setVisible(bool(n.get("none")))

    def set_want(self, k: str) -> None:
        self.want, self.cur, self.open = k, None, set()
        self.fill()

    def line(self, a: SpecRow, it: papers.Item | None) -> Line:
        t = self.st.result.x["status"][a.pos]
        look = "err" if t == "bad" else "wrn" if t == "old" else ""
        e = self.st.result.scheme.el(a.keys[0])
        maker, model = (it.maker, it.model) if it else (e.maker, e.model)
        return Line(a.keys[0], [Cell(a.pos, look="b"), Cell(a.name), Cell(model, select.STATUS[t] if look else "", look) if model else Cell("нет марки", look="mut"), Cell(maker), Cell(fmt(a.qty, 0)),
                                marks_of(it.papers) if it else Cell("после выбора марки" if not model else "—", look="mut"), Cell(arrow="open" if a.keys[0] in self.open else "shut")], on=a.keys[0] in self.open, pick=True)

    def build(self, items: dict[str, papers.Item]) -> None:
        """Таблица кусками: строки, под раскрытой — её документы. Блок выбора марки один и переезжает к своей позиции."""
        lines = [(a, self.line(a, items.get(a.keys[0]))) for a in self.rows]
        shown = {a.keys[0] for a in self.rows}
        shape = repr(([(a.node, ln) for a, ln in lines], [(k, items[k].papers if k in items else None) for k in sorted(self.open & shown)], self.cur, self.tight, self.st.style, self.st.result.scheme is None))
        if shape == self.shape:
            self.detail()
            return
        self.shape = shape
        at = self.area.verticalScrollBar().value()
        old = next((g for g in self.grids() if g.hasFocus() and 0 <= g.cur < len(g.lines)), None)
        focus = old.lines[old.cur].key if old else ""
        self.low.setParent(self.hold)
        clear(self.v)
        self.panels = {}
        part: list[Line] = []
        first, node = True, None

        def flush() -> None:
            nonlocal part, first
            if part or first:
                g = Grid(COLS, first, framed=False)
                g.fill(part)
                g.act.connect(self.act)
                self.v.addWidget(g)
                g.show()
                part, first = [], False
                i = next((i for i, ln in enumerate(g.lines) if ln.key == focus and focus), -1)
                if i >= 0:
                    g.cur = i
                    g.setFocus()
        for a, ln in lines:
            if a.node != node:
                node = a.node
                part.append(Line("", [Cell(node)] + [Cell()] * (len(COLS) - 1), sec=True))
            part.append(ln)
            if ln.on:
                flush()
                k = ln.key
                e = self.st.result.scheme.el(k)
                p = PaperPanel(self.st, items.get(k), self.cur == k, bool(e.kind or not e.model or str(e.params.get("position", "")) in self.st.result.positions), self.tight)
                p.var.connect(lambda k=k: self.choose(None if self.cur == k else k))
                self.v.addWidget(p)
                self.panels[k] = p
                if self.cur == k:
                    p.v.addWidget(self.low)
                    self.low.show()
                p.show()                           # раскладка показала бы его только в следующем обороте событий
        flush()
        self.v.addSpacing(8)
        self.v.addWidget(label(LEGEND if self.rows else "Подбор появится после расчёта." if self.st.result.scheme is None else "В этом списке пусто.", "sub", True))
        self.v.addStretch(1)
        self.detail()
        self.v.activate()
        self.area.verticalScrollBar().setValue(at)

    def grids(self) -> list[Grid]:
        return [g for g in self.area.widget().findChildren(Grid) if g.cols is COLS]

    def act(self, key: str, what: str) -> None:
        if what:
            handle(self.st, what, [p for it in papers.collect(self.st.result, self.st.shelf) for p in it.papers], self.window())
            return
        if key in self.open:
            self.open.discard(key)
            self.cur = None if self.cur == key else self.cur
        else:
            self.open.add(key)
            e = self.st.result.scheme.el(key)
            if not e.model:                        # без марки показывать нечего, кроме выбора
                self.cur = key
            self.shown_el.emit(key)
        self.fill()

    def choose(self, key: str | None) -> None:
        self.cur = key
        self.fill()

    def expand(self, on: bool) -> None:
        self.open = {a.keys[0] for a in self.rows} if on else set()
        self.cur = None
        self.fill()

    def go(self, key: str) -> None:
        """Открыть позицию с выбором марки: ключ элемента или группы («zone1», «meter»)."""
        s = self.st.result.scheme
        if s is None:
            return
        e = s.el(key) or next((a for a in s.els if a.params.get("position") == key), None)
        if e:
            self.set_view("list")
            self.flt.blockSignals(True)
            self.flt.setCurrentIndex(0)
            self.flt.blockSignals(False)
            self.want = ""
            self.cur = next((r.keys[0] for r in s.spec if e.key in r.keys), None)
            if self.cur:
                self.open.add(self.cur)
            self.fill()
            self.reveal()
            self.later.start()                     # страницу только что открыли: высоты строк ещё не посчитаны

    def reveal(self) -> None:
        p = self.panels.get(self.cur or "")
        if p:
            self.v.activate()
            g = self.v.itemAt(self.v.indexOf(p) - 1).widget()      # строка самой позиции — последняя в таблице над блоком
            self.area.verticalScrollBar().setValue(max(p.y() - (g.ys[-1] - g.ys[-2]) - 32, 0))

    def el(self) -> El | None:
        s = self.st.result.scheme
        return s.el(self.cur) if s and self.cur else None

    # ---------------------------------------------------------------- варианты
    def detail(self) -> None:
        e, r = self.el(), self.st.result
        if e is None or self.cur not in self.panels:
            return
        self.mine = self.st.shelf.mine
        for a in (self.b_pick, self.b_auto, self.only, self.f_maker, self.hand, self.pill, self.t):
            a.setVisible(True)
        self.need.setText("")
        self.trio.hide()
        self.b_full.hide()
        q = r.positions.get(str(e.params.get("position", "")))
        t = r.x["status"].get(e.pos, "")
        self.pill.setText(select.STATUS.get(t, ""))
        set_st(self.pill, t)
        if q:
            n = q.need
            self.need.setText(f"Требуется на группу: {fmt(n['q'] / M3H, 1)} м³/ч ({fmt(n['q'] * 1e3)} л/с), {fmt(n['h'], 1)} м. На один насос: {fmt(n['q'] / n['n_work'] / M3H, 1)} м³/ч" if q.kind == "pump" else
                              f"Среднечасовой {fmt(n['q_avg'] / M3H)} м³/ч, секундный {fmt(n['q_max'] * 1e3)} л/с, при пожаре {fmt(n['q_fire'] * 1e3)} л/с, минимальный {fmt(n['q_min'] / M3H, 3)} м³/ч")
        elif e.kind == "drain":
            ok = e.params.get("q") and e.params.get("h_need")
            self.need.setText(f"Требуется {fmt(e.params['q'] / M3H, 1)} м³/ч, {fmt(e.params['h_need'], 1)} м" if ok else "Подача и напор не заданы, поэтому показаны все насосы. Впишите их на странице «Помещение» — программа отберёт подходящие.")
        elif e.kind == "kip" and any(e.params.get(k) for k in ("at", "below", "top")):
            self.need.setText("; ".join(f"{t} {fmt(e.params[k] / select.M_BAR, 1)} бар" for k, t in (("at", "Настройка"), ("below", "Настройка ниже"), ("top", "Наибольшее давление")) if e.params.get(k)))
        elif e.params.get("q"):
            self.need.setText(f"Расход участка {fmt(e.params['q'] * 1e3)} л/с" + (f", DN{e.dn:g}, PN{e.pn:g}" if e.dn and e.pn else ""))
        self.need.setVisible(bool(self.need.text()))
        self.b_auto.setVisible(q is not None)
        self.b_auto.setEnabled(q is not None and q.by_user)
        self.hand.setVisible(q is None)
        self.b_base.setVisible(self.st.admin and e.kind != "")
        for k, w in self.eds.items():
            if not w.hasFocus():
                v = getattr(e, k)
                w.setText(fmt(v, 2, True) if isinstance(v, (int, float)) else v or "")
        self.b_base.setEnabled(bool(e.model))
        if self.listed != self.cur:
            self.listed = self.cur
            opts = self.options(e)
            self.f_maker.blockSignals(True)
            self.f_maker.clear()
            self.f_maker.addItem("все изготовители", "")
            for m in sorted({o.rec.get("maker") or "" for o in opts} - {""}):
                self.f_maker.addItem(m, m)
            self.f_maker.blockSignals(False)
        if q is not None and q.kind == "pump":          # насос: сначала три карточки с объяснением, вся таблица — по ссылке
            n = sum(1 for o in q.options if o.ok)
            self.b_full.show()
            self.b_full.setText("Три лучших" if self.full else f"Все подходящие: {n}")
            for a in (self.b_pick, self.only, self.f_maker, self.t):
                a.setVisible(self.full)
            self.trio.setVisible(not self.full)
            if not self.full:
                self.trio.fill(q, self.papers_of)
                self.pic.hide()
        self.variants()

    def options(self, e: El) -> list[Option]:
        assert self.st.db is not None
        q = self.st.result.positions.get(str(e.params.get("position", "")))
        if q:
            return q.options
        return select.candidates(self.st.db.items(e.kind), e) if e.kind else []

    def variants(self) -> None:
        e = self.el()
        if e is None:
            return
        q = self.st.result.positions.get(str(e.params.get("position", "")))
        kind = q.kind if q else ""
        m0 = self.f_maker.currentData()
        self.mine = self.st.shelf.mine
        self.shown = [o for o in self.options(e) if (o.ok or not self.only.isChecked()) and (not m0 or o.rec.get("maker") == m0)]
        ch = q.chosen if q else None
        now = (ch.rec.get("maker"), ch.rec["model"]) if ch else (e.maker, e.model)
        if ch and not m0 and not any((o.rec.get("maker"), o.rec["model"]) == now for o in self.shown):
            self.shown.insert(0, ch)
        head = {"pump": PUMP, "meter": METER}.get(kind) or [{"kip": "Предел", "drain": "Мощность"}.get(e.kind, t) if t == "Габариты" else t for t in OTHER]
        blind = e.kind == "drain" and not (e.params.get("q") and e.params.get("h_need"))
        self.t.setHorizontalHeaderLabels(head)
        for i, w in enumerate(W[kind if kind in W else ""]):
            if i != 9:                              # «Вывод» занимает остаток
                self.t.setColumnWidth(i, w)
        rows, colors, cur = [], {}, 0
        for i, o in enumerate(self.shown):
            m, r = o.metrics, o.rec
            sel = bool(now[1]) and (r.get("maker") or "", r["model"]) == (now[0] or "", now[1])
            if sel:
                cur = i
            mark = r["model"] + ("" if r.get("verified") else " *")
            a = ["●" if sel else "", r.get("maker"), mark, fmt(r.get("dn"), 0) if r.get("dn") else "—"]
            mass = fmt(r.get("mass"), 1 if (r.get("mass") or 0) >= 1 else 2, True) if r.get("mass") else "—"
            if kind == "pump":
                pt = m.get("point")
                a += [(f"{fmt(m['ratio'] * 100, 0)} % оборотов" if m.get("ratio") else f"{fmt(pt[0] / M3H, 1)} м³/ч; {fmt(pt[1], 1)} м") if pt else (f"номинал {fmt(r.get('q'), 1)}; {fmt(r.get('h'), 1)}" if not r.get("qh") else "—"),
                      fmt(m["margin"] * 100, 0) + " %" if m.get("margin") is not None else "—", fmt(m["eta"] * 100, 0) + " %" if m.get("eta") else "—", fmt(r.get("n"), 2, True), mass, select.verdict(o, kind)]
            elif kind == "meter":
                a += [f"{fmt(m['dh'])} м", f"{fmt(m['dh_fire'])} м", fmt(r["qmin"], 2, True), fmt(r["qmax"], 0), mass, select.verdict(o, kind)]
            else:
                a += [fmt(r.get("pn"), 0) if r.get("pn") else "—", f"{fmt(m['dh'])} м" if m.get("dh") is not None else "—", r.get("conn") or "—", r.get("range") or (f"{fmt(r['n'], 2, True)} кВт" if r.get("n") and e.kind == "drain" else r.get("size")) or "—", mass, "; ".join(o.reasons) or ("нет подачи и напора для проверки" if blind else "подходит")]
            rows.append([*a, self.papers_of(r)])
            colors[i] = C.OK if sel else C.INK if o.ok else C.OFF
        self.t.fill(rows, colors, list(range(len(rows))), keep=False)
        self.t.horizontalHeaderItem(2).setToolTip("* — запись базы не проверена")
        self.t.horizontalHeaderItem(10).setToolTip("Какие документы изготовителя есть на эту марку")
        self.fit()
        self.b_pick.setEnabled(bool(rows))
        if rows:
            self.t.selectRow(cur)
        self.chart()

    def papers_of(self, rec: dict[str, Any]) -> str:
        """Какие документы есть на запись базы: «Пс, РЭ». Каталог есть почти всегда, поэтому не в счёт."""
        e = self.el()
        ps = self.st.shelf.find(rec.get("maker") or "", rec["model"], "", e.name if e else "", rec, mine=self.mine)
        return ", ".join(t for t, p in papers.marks(ps) if p.url and p.kind != papers.CAT) or "—"

    def fit(self) -> None:
        """Таблица вариантов — по содержимому, длинная прокручивается сама."""
        self.t.setFixedHeight(min(self.t.horizontalHeader().sizeHint().height() + sum(self.t.rowHeight(i) for i in range(self.t.rowCount())) + 4, 330) if self.t.rowCount() else 90)

    def chart(self) -> None:
        e, i = self.el(), self.t.current()
        key = str(e.params.get("position", "")) if e else ""
        g = next((a for a in self.st.result.groups if a.key == key), None)
        self.pic.setVisible(self.trio.isHidden() and ((g is not None and not self.tight) or not self.shown))
        if g is None or i is None or i >= len(self.shown) or not self.shown[i].rec.get("qh"):
            self.pic.clear()
            self.pic.setText("Кривой Q–H в базе нет" if g and self.shown else "" if self.shown else "В базе нет записей для этой позиции.\nВпишите марку ниже или пополните базу.")
            return
        o = self.shown[i]
        px = QPixmap()
        px.loadFromData(pump_chart(replace(g, point=o.metrics.get("point"), ratio=o.metrics.get("ratio")), o.rec, 1))
        self.pic.setPixmap(px.scaledToWidth(min(max(self.t.parentWidget().width() * 2 // 7, 240), 520), Qt.TransformationMode.SmoothTransformation))

    # ---------------------------------------------------------------- действия
    def pick(self) -> None:
        e, i = self.el(), self.t.current()
        if e is not None and i is not None:
            take(self.st, e, self.shown[i].rec)

    def auto(self) -> None:
        e = self.el()
        if e:
            take(self.st, e, None)

    def set_maker(self, i: int) -> None:
        """Все насосные группы — от одного изготовителя. Ручной выбор насосов при этом сбрасывается."""
        p = self.st.project
        for k in [k for k, q in self.st.result.positions.items() if q.kind == "pump" and k != "circ"]:
            p.selection.pop(k, None)
        p.set("pref.pump", self.maker.itemData(i))
        self.st.touch()

    def fill_empty(self) -> None:
        assert self.st.db is not None
        n = select.fill_empty(self.st.project.elements, self.st.result, self.st.db.items)
        if n:
            self.commit()
            left = sum(1 for t in self.st.result.x["status"].values() if t == "none")
            self.tell(f"Марки поставлены: {n} шт." + (f" Позиций, для которых в базе ничего нет: {left}, впишите марку сами." if left else ""))
        else:
            QMessageBox.information(self, "Подбор арматуры", "Для позиций без марки в базе ничего не нашлось. Впишите марку сами или пополните базу.")

    def commit(self) -> None:
        self.st.touch()
        self.st.flush()

    def tell(self, text: str) -> None:
        """Сообщение с отменой: стоит, пока проект не изменили дальше."""
        self.undone = self.st.current
        self.l_done.setText(text)
        self.done.show()

    # ---------------------------------------------------------------- наборы марок
    def sets(self) -> None:
        m = self.b_sets.menu()
        m.clear()
        have = sets.load(self.st.base)
        for name, s in have.items():
            a = m.addAction(f"Поставить: {name}", lambda name=name, s=s: self.use_set(name, s))
            a.setToolTip("; ".join(" ".join(filter(None, v[0])) for v in s["series"].values() if v))
        if have:
            m.addSeparator()
        m.addAction("Запомнить марки этого объекта…", self.keep_set)
        if have:
            d = m.addMenu("Удалить набор")
            for name in have:
                d.addAction(name, lambda name=name: self.drop_set(name))
        m.setToolTipsVisible(True)

    def use_set(self, name: str, s: dict[str, Any]) -> None:
        assert self.st.db is not None
        n, blank = sets.put(self.st.project, self.st.result, self.st.db.items, s)
        self.commit()
        self.tell(f"Набор «{name}»: марки поставлены на {n} шт." + (f" Не хватило: {', '.join(t[0].lower() + t[1:] for t in blank)}." if blank else ""))

    def keep_set(self, name: str = "") -> None:
        s = sets.take(self.st.project, self.st.result)
        if not s["series"]:
            QMessageBox.information(self, "Набор марок", "В этом объекте ещё нет ни одной марки арматуры: подберите её, потом запомните набор.")
            return
        if not name:
            name, ok = QInputDialog.getText(self, "Набор марок", "Название набора. Его увидят все, кто работает с этой базой:", text="Наш обычный")
            if not ok or not name.strip():
                return
        name = name.strip()
        have = sets.load(self.st.base)
        if name in have and QMessageBox.question(self, "Набор марок", f"Набор «{name}» уже есть. Заменить?") != QMessageBox.StandardButton.Yes:
            return
        self.write_sets({**have, name: s})

    def drop_set(self, name: str) -> None:
        if QMessageBox.question(self, "Набор марок", f"Удалить набор «{name}»? В объектах марки останутся.") == QMessageBox.StandardButton.Yes:
            self.write_sets({k: v for k, v in sets.load(self.st.base).items() if k != name})

    def write_sets(self, d: dict[str, Any]) -> None:
        try:
            sets.save(self.st.base, d)
        except OSError as ex:
            QMessageBox.critical(self, "Набор марок", f"Не записалось в папку базы: {ex}")

    def put(self, k: str) -> None:
        e, w = self.el(), self.eds[k]
        if e is None:
            return
        v: Any = w.text().strip()
        old = getattr(e, k)
        if k == "mass":
            try:
                v = parse(v) if v else None
            except ValueError:
                w.setText(fmt(old, 2, True) if old else "")
                return
        if (v or None) != (old or None) and not (k == "mass" and v and old and abs(v - old) < 0.005):
            set_mark(self.st, e, {k: v, **({"dn": e.dn} if k == "model" else {})})

    def to_base(self) -> None:
        e = self.el()
        assert self.st.db is not None
        if not e or not e.model:
            return
        if any((r["maker"] or "", r["model"]) == (e.maker, e.model) for r in self.st.db.items(e.kind)):
            QMessageBox.information(self, "База", f"{e.maker} {e.model} уже есть в базе.")
            return
        try:
            self.st.db.put(e.kind, {"maker": e.maker, "model": e.model, "name": e.name.split(" DN")[0], "dn": e.dn, "pn": e.pn, "mass": e.mass, "article": e.code, "source": "внёс инженер", "vtype": select.VTYPE.get(e.block, ""),
                                    "v": round(e.params["v"] * 1000) if e.params.get("v") else None, "itype": e.params.get("itype"), "ftype": e.params.get("ftype")})
        except (EquipError, OSError) as ex:
            QMessageBox.critical(self, "База", str(ex))
            return
        self.st.recompute()


__all__ = ["SelectPage", "fill_makers"]
