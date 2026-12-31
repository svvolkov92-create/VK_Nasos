"""Панель живой схемы: лист, вид, режим «Двигать», статус подбора и карточка параметров по щелчку."""
from __future__ import annotations

import html
import logging
from typing import Any

from PySide6.QtCore import QEvent, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QShortcut
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu, QScrollArea, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from vkcore import APP, info, papers, remarks, select, why
from vkcore.net import Section
from vkcore.result import ERROR
from vkcore.schema import FIELDS, Group
from vkcore.scheme import El
from vkcore.ugo import SYMS
from vkcore.units import fmt, parse

from .fix import NeedBar
from .papers_ui import open_paper
from .sheets import Sheets
from .state import State
from .style import C
from .view import LAYERS, MiniMap, SchemeView
from .widgets import Combo, Form, IconButton, button, label, set_st, tool

log = logging.getLogger("vk")
ADD = ("KRAN", "ZATVOR", "ZADVIZHKA", "KLAPAN_OBR", "FILTR", "SCHETCHIK", "REG_DAVL", "VSTAVKA", "MANOMETR", "DATCHIK")
HAND = (("model", "Марка"), ("maker", "Изготовитель"), ("mass", "Масса, кг"), ("note", "Примечание"))


def row_of(st: State, e: El) -> Any:
    s = st.result.scheme
    return next((r for r in s.spec if e.key in r.keys), None) if s else None


def set_mark(st: State, e: El, values: dict[str, Any]) -> None:
    """Правка марки, изготовителя, массы, примечания у всей позиции."""
    row = row_of(st, e)
    for key in row.keys if row else [e.key]:
        st.project.elements.setdefault(key, {"title": e.name}).update(values)
    st.touch()


def take(st: State, e: El, rec: dict[str, Any] | None) -> None:
    """Поставить на позицию запись базы; None — убрать марку."""
    pos = str(e.params.get("position", ""))
    if pos in st.result.positions:
        if rec is None:
            st.project.selection.pop(pos, None)
        else:
            st.project.selection[pos] = dict(rec)
        st.touch()
    elif rec is None:
        row = row_of(st, e)
        for k in row.keys if row else [e.key]:
            ed = st.project.elements.get(k, {})
            for f in ("model", "maker", "mass", "code", "dn"):
                ed.pop(f, None)
            if not set(ed) - {"title"}:
                st.project.elements.pop(k, None)
        st.touch()
    else:
        set_mark(st, e, select.element_edit(e, rec))


class Card(QFrame):
    """Параметры элемента или трубы поверх схемы. Правки сразу попадают в расчёт и на лист."""
    closed = Signal()
    ask_select = Signal(str)                   # ключ элемента
    explain = Signal(str)                      # откуда взялось число
    remark = Signal(str)                       # замечание к элементу

    def __init__(self, st: State, parent: QWidget):
        super().__init__(parent)
        self.st = st
        self.key: str | None = None
        self.seg: Section | None = None
        self.shape: Any = None
        self.setObjectName("float")
        self.setFixedWidth(372)
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 8, 10)
        v.setSpacing(6)
        top = QHBoxLayout()
        self.head = label("", "h2", True)
        top.addWidget(self.head, 1)
        self.pill = label("", "pill")
        top.addWidget(self.pill, alignment=Qt.AlignmentFlag.AlignTop)
        top.addWidget(IconButton("x", "Закрыть (Esc)", self.close_), alignment=Qt.AlignmentFlag.AlignTop)
        v.addLayout(top)
        self.area = QScrollArea()
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        v.addWidget(self.area, 1)
        self.vals: list[QLabel] = []
        self.eds: dict[str, QLineEdit] = {}
        self.combo: Combo | None = None
        self.opts: list[Any] = []
        self.form: Form | None = None
        self.docs: QLabel | None = None
        self.hide()

    # ---------------------------------------------------------------- что показать
    def show_item(self, it: Any) -> None:
        self.key, self.seg = (it.key, None) if isinstance(it, El) else (None, it)
        self.shape = None
        self.refresh()

    def el(self) -> El | None:
        s = self.st.result.scheme
        return s.el(self.key) if s and self.key else None

    def refresh(self) -> None:
        r, e = self.st.result, self.el()
        if not r.scheme or (self.key and (e is None or not e.name)) or (not self.key and self.seg is None):
            self.hide()
            return
        if e is None:
            assert self.seg is not None
            title, rows = info.pipe(r, self.seg)
            self.fill(("pipe", len(rows)), title, "", rows, None)
        else:
            st = r.x["status"].get(e.pos, "")
            q = r.positions.get(str(e.params.get("position", "")))
            rows = info.element(r, e)
            self.fill((e.key, len(rows), q is not None), (f"Поз. {e.pos}. " if e.pos else "") + e.name, st, rows, e)
        self.adjust()
        self.show()
        self.raise_()

    def fill(self, shape: Any, title: str, st: str, rows: list[info.Row], e: El | None) -> None:
        self.head.setText(title)
        self.pill.setVisible(bool(st))
        self.pill.setText(select.STATUS.get(st, ""))
        set_st(self.pill, st)
        if shape != self.shape:                # тот же элемент — меняем только числа: поле ввода не теряет курсор
            self.shape = shape
            self.build(rows, e)
        for w, (name, val) in zip(self.vals, rows, strict=True):
            key = why.of_element(e, name) if e is not None else ""
            w.setText(f"<a href='{key}' style='color:{C.ACC_INK}'>{html.escape(val)}</a>" if key else val)
        if e is not None:
            self.show_papers(e)
            self.options(e)
            for k, w in self.eds.items():
                if not w.hasFocus():
                    v = getattr(e, k)
                    w.setText(fmt(v, 2, True) if isinstance(v, (int, float)) else v or "")

    def build(self, rows: list[info.Row], e: El | None) -> None:
        body = QWidget()
        body.setObjectName("plain")
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(8)
        g = QGridLayout()
        g.setVerticalSpacing(3)
        g.setColumnStretch(1, 1)
        self.vals, self.eds, self.combo, self.form, self.docs = [], {}, None, None, None
        for i, (a, _) in enumerate(rows):
            n = label(a, "sub", True)
            n.setFixedWidth(126)
            g.addWidget(n, i, 0, Qt.AlignmentFlag.AlignTop)
            w = label("", wrap=True)
            w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse)
            w.linkActivated.connect(self.explain)
            g.addWidget(w, i, 1)
            self.vals.append(w)
        v.addLayout(g)
        if e is not None:
            self.build_edit(v, e)
        else:
            v.addWidget(label("Диаметр меняется вместе с расходом, материалом труб и числом насосов.", "sub", True))
        v.addStretch(1)
        self.area.setWidget(body)

    def build_edit(self, v: QVBoxLayout, e: El) -> None:
        known = str(e.params.get("position", "")) in self.st.result.positions
        if known or e.kind in ("valve", "evalve", "check", "filter", "flex", "prv", "tank", "kip", "drain", "fire"):
            v.addWidget(label("Оборудование", "h2"))
            self.combo = Combo()
            self.combo.activated.connect(self.choose)
            v.addWidget(self.combo)
            v.addWidget(button("Все варианты и сравнение…", lambda: self.ask_select.emit(self.key), "link"))
            self.docs = label("", wrap=True)
            self.docs.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
            self.docs.linkActivated.connect(self.open_doc)
            v.addWidget(self.docs)
        if not known:
            g = QGridLayout()
            g.setColumnStretch(1, 1)
            for i, (k, t) in enumerate(HAND):
                w = QLineEdit()
                w.editingFinished.connect(lambda k=k: self.put(k))
                n = label(t)
                n.setFixedWidth(120)
                g.addWidget(n, i, 0)
                g.addWidget(w, i, 1)
                self.eds[k] = w
            v.addLayout(g)
        keys = info.quick(e)
        if keys:
            v.addWidget(label("Быстрые правки", "h2"))
            self.form = Form(self.st, Group("quick", "", [FIELDS[k] for k in keys]), False, compact=True)
            fill_makers(self.st, self.form)
            v.addWidget(self.form)
        row = QHBoxLayout()
        menu = QMenu(self)
        for n in ADD:
            menu.addAction(SYMS[n].title, lambda n=n: self.add(n))
        row.addWidget(tool("Добавить ▾", menu=menu, tip="Поставить элемент на трубу после этого"))
        row.addWidget(button("Убрать", self.remove))
        b = button("Замечание…", lambda: self.remark.emit(self.key or ""))
        b.setToolTip("Поставить метку на схеме: её увидит тот, кто откроет проект")
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)

    def papers_of(self, e: El) -> list[papers.Paper]:
        return next((a.papers for a in papers.collect(self.st.result, self.st.shelf) if e.pos in a.pos), [])

    def show_papers(self, e: El) -> None:
        if self.docs is not None:
            t = papers.rich(self.papers_of(e), C.ACC_INK, C.MUT, C.WRN)
            self.docs.setText(t and f"<p style='margin:0 0 5px'><b>Документы</b></p>{t}")
            self.docs.setVisible(bool(t))

    def open_doc(self, rid: str) -> None:
        e = self.el()
        p = next((a for a in self.papers_of(e) if a.id == rid), None) if e else None
        if p:
            open_paper(self.st, p, self.window())

    def options(self, e: El) -> None:
        """Список марок: принятая, затем подходящие."""
        c = self.combo
        if c is None or c.view().isVisible():
            return
        assert self.st.db is not None
        q = self.st.result.positions.get(str(e.params.get("position", "")))
        opts, n = [], {}                          # лучшие от каждого изготовителя: весь список — в таблице подбора
        for o in q.options if q else select.candidates(self.st.db.items(e.kind), e):
            m = o.rec.get("maker")
            n[m] = n.get(m, 0) + 1
            if o.ok and n[m] <= 8:
                opts.append(o)
        c.blockSignals(True)
        c.clear()
        self.opts = [None]
        if q:
            ch = q.chosen
            c.addItem("Выбор программы" + (f": {ch.rec['maker']} {ch.rec['model']}" if ch and not q.by_user else ""))
        else:
            c.addItem("— не выбрано —" if opts else "— в базе нет подходящих —")
        cur = 0
        for o in opts:
            r, m = o.rec, o.metrics
            more = f"{fmt(r.get('n'), 2, True)} кВт, запас {fmt((m.get('margin') or 0) * 100, 0)} %" if e.kind == "pump" else f"потери {fmt(m['dh'])} м" if m.get("dh") is not None else f"{fmt(r['v'], 0)} л" if r.get("v") else ""
            c.addItem(f"{r['maker']} {r['model']}" + (f" — {more}" if more else ""))
            self.opts.append(r)
            if (r["maker"], r["model"]) == (e.maker, e.model) and not (q and not q.by_user):
                cur = len(self.opts) - 1
        if cur == 0 and e.model and not (q and not q.by_user):
            c.addItem(f"{e.maker} {e.model}".strip() + (" — не проходит" if q else " — вписано вручную"))
            self.opts.append(False)
            cur = len(self.opts) - 1
        c.setCurrentIndex(cur)
        c.blockSignals(False)

    # ---------------------------------------------------------------- правки
    def choose(self, i: int) -> None:
        e = self.el()
        if e and i < len(self.opts) and self.opts[i] is not False:
            take(self.st, e, self.opts[i])

    def put(self, k: str) -> None:
        e, w = self.el(), self.eds.get(k)
        if e is None or w is None:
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

    def remove(self) -> None:
        e = self.el()
        if e:
            p = self.st.project
            if e.added:
                p.added = [a for a in p.added if a["key"] != e.key]
            else:
                p.elements.setdefault(e.key, {}).update(removed=True, title=e.name)
            self.close_()
            self.st.touch()

    def add(self, block: str) -> None:
        e = self.el()
        if e:
            p = self.st.project
            n = max([int(a["key"][3:]) for a in p.added], default=0) + 1
            p.added.append({"key": f"add{n}", "after": e.key, "block": block, "name": ""})
            self.st.touch()

    def close_(self) -> None:
        self.key = self.seg = None
        self.hide()
        self.closed.emit()

    def adjust(self) -> None:
        """Место — справа вверху; высота — по содержимому, но не больше окна схемы."""
        p = self.parentWidget()
        body = self.area.widget()
        body.setFixedWidth(self.width() - 14 - 8 - 4)
        want = self.head.heightForWidth(220) + body.layout().heightForWidth(body.width()) + 56
        self.resize(self.width(), max(120, min(want, p.height() - 24)))
        self.move(max(p.width() - self.width() - 12, 0), 12)


def fill_makers(st: State, form: Form) -> None:
    """Списки изготовителей в полях предпочтений — из базы."""
    assert st.db is not None
    for key, kind in (("pref.pump", "pump"), ("pref.meter", "meter")):
        if key in form.rows:
            cb = form.rows[key][1]
            cb.quiet = True
            while cb.w.count() > 1:
                cb.w.removeItem(1)
            for m in sorted({r["maker"] for r in st.db.items(kind) if r["maker"]}):
                cb.w.addItem(m, m)
            cb.quiet = False
    form.reload()


class Preview(QWidget):
    """Живой лист и вкладки листов спецификации. Таких панелей может быть две: в главном окне и в отдельном."""
    ask_select = Signal(str)
    ask_window = Signal()
    explain = Signal(str)
    go = Signal(str)                           # страница или «страница#поле»
    ask_place = Signal()                       # переставить схему: справа или снизу
    ask_plan = Signal(str)                     # показать агрегат на плане помещения

    def __init__(self, st: State, own: bool = False):
        """own — панель в отдельном окне."""
        super().__init__()
        self.st = st
        self.pages: list[Any] = []
        self.msg = ""
        self.seen: tuple[int, Any, str] = (-1, None, "")  # какая схема показана и на каком листе: чтобы сказать, что изменилось
        self.now: Any = None                   # лист схемы, который показан сейчас, и тот, что был до последней правки
        self.before: Any = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        strip = QWidget()
        strip.setObjectName("strip")
        top = QHBoxLayout(strip)
        top.setContentsMargins(8, 4, 8, 4)
        top.setSpacing(4)
        self.view = SchemeView()
        self.tabs = Sheets(self.view)
        self.tabs.currentChanged.connect(lambda _: self.draw())
        top.addWidget(self.tabs)
        self.parts = Combo()
        self.parts.setToolTip("Показать часть схемы крупно")
        self.parts.setMinimumContentsLength(4)
        self.parts.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.parts.setMaximumWidth(250)
        self.parts.view().setMinimumWidth(230)
        self.parts.activated.connect(lambda i: (self.tabs.setCurrentIndex(0), self.view.focus_mod(self.parts.itemData(i))))
        top.addWidget(self.parts, 1)
        top.addStretch(1)
        self.b_bare = IconButton("pipes", "Только трубы: без рамки, таблиц и примечаний, надписи крупнее. На чертёж не влияет", self.set_bare, check=True)
        self.b_bare.setText("Только трубы")
        self.b_bare.setChecked(st.cfg.get("bare", True))
        self.b_cmp = IconButton("compare", "Сравнить: схема до последней правки и сейчас", self.set_compare, check=True)
        top.addWidget(self.b_bare)
        top.addWidget(self.b_cmp)
        self.b_move = IconButton("move", "Двигать мышью узлы, подписи, выноски и таблицы. Двойной щелчок — вернуть на место", self.set_moving, check=True)
        self.b_stat = IconButton("status", "Статус подбора: зелёный — подобрано, жёлтый — предварительно, красный — нет марки", self.draw_status, check=True)
        self.m_view = QMenu(self)
        self.m_view.aboutToShow.connect(self.fill_view)
        top.addWidget(self.b_move)
        top.addWidget(self.b_stat)
        top.addWidget(IconButton("layers", "Вид схемы: слои, формат, расстановка", menu=self.m_view))
        self.b_zoom = [IconButton("minus", "Уменьшить", lambda: self.view.zoom(1 / 1.3)), IconButton("plus", "Увеличить", lambda: self.view.zoom(1.3))]
        top.addWidget(self.b_zoom[0])
        top.addWidget(IconButton("fit", "Весь лист (двойной щелчок по пустому месту)", self.whole))
        top.addWidget(self.b_zoom[1])
        if not own:
            self.b_place = IconButton("below", "Схема под полями или справа от них", self.ask_place.emit)
            top.addWidget(self.b_place)
            top.addWidget(IconButton("window", "Схема в отдельном окне, например на втором мониторе (Ctrl+Shift+W)", self.ask_window.emit))
        v.addWidget(strip)
        self.need = NeedBar(st)
        self.need.go.connect(self.go)
        v.addWidget(self.need)
        v.addWidget(self.view, 1)
        self.mini = MiniMap(self.view)
        self.card = Card(st, self.view)
        self.card.closed.connect(lambda: self.view.select(None))
        self.card.ask_select.connect(self.ask_select)
        self.card.explain.connect(self.explain)
        self.card.remark.connect(self.remark)
        self.toast = label("", "toast", True)
        self.toast.setParent(self.view)
        self.toast.hide()
        self.toast.linkActivated.connect(lambda _: (self.b_cmp.setChecked(True), self.set_compare()))
        self.t_toast = QTimer(self, singleShot=True, interval=6000)
        self.t_toast.timeout.connect(self.toast.hide)
        self.view.installEventFilter(self)
        self.view.picked.connect(self.picked)
        self.view.asked.connect(self.context)
        self.view.pinned.connect(lambda n: self.go.emit(f"scheme#remark{n}"))
        self.view.dragged.connect(st.move)
        self.view.restored.connect(st.unshift)
        st.changed.connect(self.refresh)
        st.layout.connect(self.relayout)

    # ---------------------------------------------------------------- лист
    @property
    def fmt(self) -> str:
        return self.st.project.data["pref"]["format"] or "auto"

    def refresh(self) -> None:
        from vkcore import sheet
        r = self.st.result
        self.pages, self.msg = [], "Схему построить нельзя:\n" + "\n".join(c.title for c in r.journal if c.level == ERROR)
        self.need.refresh()
        if r.scheme:
            try:
                self.pages = sheet.compose(self.st.project, r, self.fmt)
            except ValueError as e:
                self.msg = str(e)
        self.tabs.fill(self.pages)
        self.view.result = r if r.ok else None
        n, old, was = self.seen
        now = self.pages[0].fmt if self.pages else ""
        self.seen = (self.st.opened, r.scheme, now)
        if n == self.st.opened and old and r.scheme:
            t, keys = info.changes(old, r.scheme)
            if was and now and was != now:
                t.append(f"лист {was} → {now}")
            if t:
                if not self.b_cmp.isChecked():                                      # пока сравнивают, «было» не сдвигается вслед за правками
                    self.before = self.now
                self.say("Изменилось: " + "; ".join(t[:4]) + (f"; и ещё {len(t) - 4}" if len(t) > 4 else ""), "Сравнить" if self.before and not self.b_cmp.isChecked() else "")
                self.view.flash(keys)
        elif n != self.st.opened:
            self.card.close_()
            self.view.flash(set())
            self.toast.hide()
            self.before = None
            self.b_cmp.setChecked(False)
        self.now = self.pages[0] if self.pages else None
        self.fill_parts()
        self.draw()
        self.card.refresh() if self.card.isVisible() or self.card.key else None

    def relayout(self) -> None:
        """Схему тянут мышью: переложить, не меняя формат листа под рукой."""
        from vkcore import sheet
        now = self.pages[0].fmt if self.pages else self.fmt
        try:
            pages = sheet.compose(self.st.project, self.st.result, now, self.pages[1:] if self.pages else None)
        except ValueError:
            return
        if pages[0].fmt == now:
            self.pages = pages
            self.toast.hide()
            self.draw()
        else:
            self.say(f"Здесь схема не помещается на {now}: лист станет {pages[0].fmt}")

    def draw(self) -> None:
        i = max(self.tabs.currentIndex(), 0)
        self.draw_status(False)
        on = bool(self.pages) and i == 0
        self.view.show_page(self.face(self.pages[i]) if i < len(self.pages) else None, self.msg)
        cmp_ = on and self.b_cmp.isChecked() and self.before is not None
        self.view.compare(self.face(self.before) if cmp_ else None)
        self.pins()
        for w in (self.b_move, self.b_stat, self.parts, self.b_bare):
            w.setEnabled(on)
        self.b_cmp.setEnabled(on and self.before is not None)
        if not on:
            self.card.hide()

    def face(self, pg: Any) -> Any:
        """Лист так, как его показывают: целиком или только трубы. Двигают по целому листу: там видно, куда всё встанет."""
        from vkcore import sheet
        return sheet.bare(pg) if pg.scheme and self.b_bare.isChecked() and not self.view.moving else pg

    def set_bare(self) -> None:
        self.st.cfg["bare"] = self.b_bare.isChecked()
        self.st.save_cfg()
        self.tabs.setCurrentIndex(0)
        self.draw()

    def set_compare(self) -> None:
        self.tabs.setCurrentIndex(0)
        if self.b_cmp.isChecked():
            self.card.close_()
            self.toast.hide()
            self.say("Тяните черту: слева схема до правки, справа — сейчас. Можно править дальше. Выйти — Esc")
        self.draw()

    @property
    def shown(self) -> Any:
        """Схема в тех координатах, в каких она на экране."""
        pg = self.view.page
        return pg.scheme if pg and pg.scheme else self.st.result.scheme

    def draw_status(self, tell: bool = True) -> None:
        r = self.st.result
        st = r.x.get("status", {}) if self.b_stat.isChecked() and r.scheme else {}
        self.view.status = {k: st[row.pos] for row in r.scheme.spec for k in row.keys} if st else {}
        self.view.update()
        if tell and st:
            n = {k: sum(1 for t in st.values() if t == k) for k in select.STATUS}
            self.say("Позиции: " + ", ".join(f"{t} {n[k]}" for k, t in select.STATUS.items() if n[k]))

    def say(self, text: str, link: str = "") -> None:
        """link — ссылка «Сравнить» в конце сообщения."""
        self.plain = text + ("  " + link if link else "")
        self.toast.setText(html.escape(text) + f"&nbsp; <a href='#' style='color:{C.ACC}'><b>{link}</b></a>" if link else text)
        self.place_toast()
        self.toast.show()
        self.t_toast.start()

    def place_toast(self) -> None:
        w = min(self.toast.fontMetrics().horizontalAdvance(self.plain) + 34, self.view.width() - 24)
        self.toast.setFixedWidth(max(w, 60))
        self.toast.setFixedHeight(max(self.toast.heightForWidth(self.toast.width()), self.toast.fontMetrics().height() + 14))
        self.toast.move(12, self.view.height() - self.toast.height() - 12)

    def eventFilter(self, o: Any, ev: Any) -> bool:
        if o is self.view and ev.type() == QEvent.Type.Resize:
            if self.toast.isVisible():
                self.place_toast()
            if self.card.isVisible():
                self.card.adjust()
            self.squeeze()
        return False

    def squeeze(self) -> None:
        """Рядом с полями места мало: у кнопок остаются только рисунки, масштаб меняют колесом."""
        tight = self.width() < 860
        self.tabs.squeeze(tight)
        for b in self.b_zoom:
            b.setVisible(not tight)
        self.b_bare.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly if tight else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    # ---------------------------------------------------------------- замечания
    def pins(self) -> None:
        s = self.shown
        out = []
        for a in self.st.project.remarks if s else []:
            at = remarks.point(s, a)
            if at and a["state"] != "closed":
                out.append((a["n"], at, a["state"], f"Замечание {a['n']}, {a['who']} {a['date']}: {a['text']}" + (f"\nОтвет: {a['answer']}" if a["answer"] else "")))
        self.view.pins = out if self.tabs.currentIndex() <= 0 else []
        self.view.update()

    def context(self, e: El | None, at: tuple[float, float], where: Any) -> None:
        self.menu_for(e, at).exec(where)

    def menu_for(self, e: El | None, at: tuple[float, float]) -> QMenu:
        """Правая кнопка: всё, что можно сделать с элементом, не уходя со схемы."""
        m = QMenu(self)
        if e:
            m.addAction((f"Поз. {e.pos}. " if e.pos else "") + e.name + (f" — {e.model}" if e.model else "")).setEnabled(False)
            m.addSeparator()
            n = self.st.result.data["ps"]["n_work"] if self.st.result.data else 0
            if e.kind == "pump" and "ps.n_work" in info.quick(e):
                for k in (n + 1, n - 1):
                    if 1 <= k <= 10:
                        m.addAction(f"Рабочих насосов: {n} → {k}", lambda k=k: self.put("ps.n_work", k))
            m.addAction("Параметры и быстрые правки", lambda: (self.view.select(e.key), self.picked(e)))
            m.addAction("Выбрать марку…", lambda: self.ask_select.emit(e.key))
            ps = [p for p in self.card.papers_of(e) if p.url]
            if ps:
                sub = m.addMenu("Документы")
                for p in ps:
                    sub.addAction(f"{p.kind}: {p.name}", lambda p=p: open_paper(self.st, p, self.window()))
            if self.spec_row(e):
                m.addAction("Показать в спецификации", lambda: self.to_spec(e))
            u = self.unit_of(e)
            if u:
                m.addAction("Показать на плане помещения", lambda: self.ask_plan.emit(u))
            m.addSeparator()
        m.addAction("Замечание…" if e else "Замечание здесь…", lambda: self.remark(e.key if e else "", at))
        m.addSeparator()
        m.addAction("Весь лист" if not self.b_bare.isChecked() else "Вся схема", self.whole)
        return m

    def put(self, key: str, v: Any) -> None:
        self.st.project.set(key, v)
        self.st.touch()

    def unit_of(self, e: El) -> str:
        """Агрегат на плане, в который входит элемент."""
        pl = self.st.result.x.get("room")
        return next((u.key for u in pl.units if e.key in u.keys), "") if pl else ""

    def spec_row(self, e: El) -> tuple[int, Any] | None:
        """Лист спецификации и строка с этой позицией."""
        for i, pg in enumerate(self.pages):
            if pg.scheme is None and pg.tab.startswith("Спец"):
                t = next((t for t in pg.txts if t.s == e.pos and t.x < 60), None)
                if t:
                    return i, t
        return None

    def to_spec(self, e: El) -> None:
        hit = self.spec_row(e)
        if hit:
            i, t = hit
            self.tabs.setCurrentIndex(i)
            pg = self.pages[i]
            self.view.show_spot(QRectF(20, pg.h - t.y - 4.5, pg.w - 25, 9))

    def remark(self, key: str, at: tuple[float, float] | None = None, text: str = "") -> None:
        s = self.shown
        if s is None:
            return
        if not text:
            text, ok = QInputDialog.getMultiLineText(self, "Замечание на схеме", "Что нужно исправить или проверить:")
            if not ok or not text.strip():
                return
        a = remarks.add(self.st.project, s, text, self.st.who, key, at)
        self.st.touch()
        self.st.flush()
        self.go.emit(f"scheme#remark{a['n']}")

    # ---------------------------------------------------------------- что открыто слева
    def follow(self, page: str) -> None:
        """Открыта другая страница: показать её узел крупно."""
        if self.need.mute != (page == "quick"):
            self.need.mute = page == "quick"
            self.need.refresh()
        s = self.st.result.scheme
        if self.st.cfg.get("follow", True) and s and self.pages and not self.view.moving:
            key = info.page_mod(s, page)
            self.tabs.setCurrentIndex(0)
            if key != self.view.zone or key is None and not self.view.fit:
                self.view.focus_mod(key)
            self.fill_parts()

    def point(self, key: str) -> None:
        """Курсор встал в поле: подсветить то, на что оно влияет. Пустой ключ — снять подсветку."""
        s = self.st.result.scheme
        self.view.set_glow(*(info.affects(s, key, self.st.project.data) if s and key and self.tabs.currentIndex() <= 0 else ([], "")))

    # ---------------------------------------------------------------- части, слои, режимы
    def whole(self) -> None:
        self.view.whole()
        self.parts.setCurrentIndex(0)

    def fill_parts(self) -> None:
        s = self.st.result.scheme
        items = [("Вся схема", None), *((m.title, m.key) for m in s.mods)] if s else [("Вся схема", None)]
        if [self.parts.itemText(i) for i in range(self.parts.count())] != [a for a, _ in items]:
            self.parts.clear()
            for a, b in items:
                self.parts.addItem(a, b)
        self.parts.setCurrentIndex(max(self.parts.findData(self.view.zone), 0))

    def fill_view(self) -> None:
        m = self.m_view
        m.clear()
        for k, t in LAYERS.items():
            a = QAction(t, m, checkable=True, checked=k not in self.view.hidden)
            a.toggled.connect(lambda on, k=k: self.layer(k, on))
            m.addAction(a)
        m.addSeparator()
        f = m.addMenu("Формат листа")
        g = QActionGroup(f)
        for t, name in FIELDS["pref.format"].options:
            a = QAction(name, f, checkable=True, checked=self.fmt == t)
            a.triggered.connect(lambda _=False, t=t: self.set_format(t))
            g.addAction(a)
            f.addAction(a)
        m.addSeparator()
        a = QAction("Подъезжать к узлу открытой страницы", m, checkable=True, checked=self.st.cfg.get("follow", True))
        a.toggled.connect(lambda on: (self.st.cfg.__setitem__("follow", on), self.st.save_cfg()))
        m.addAction(a)
        m.addSeparator()
        n = len(self.st.project.shifts)
        m.addAction(f"Вернуть всё на место ({n})" if n else "Ничего не сдвинуто", lambda: self.st.unshift()).setEnabled(n > 0)

    def layer(self, k: str, on: bool) -> None:
        self.view.hidden ^= {k} if (k in self.view.hidden) == on else set()
        self.view.redraw()
        if not on:
            self.say(f"{LAYERS[k]}: скрыты только на экране, в чертёж попадут")

    def set_format(self, t: str) -> None:
        self.st.project.set("pref.format", t)
        self.st.touch()

    def set_moving(self) -> None:
        on = self.b_move.isChecked()
        self.view.moving, self.view.mov = on, None
        if self.b_bare.isChecked():
            self.draw()
            self.view.whole()
        if on:
            self.b_cmp.setChecked(False)
            self.card.close_()
            self.say("Тяните узлы, подписи, выноски и таблицы. Двойной щелчок — вернуть на место. Сдвиг сохраняется в проекте и попадает в DXF")
        self.view.update()

    def picked(self, it: Any) -> None:
        if it is None or (isinstance(it, El) and not it.name):
            self.card.close_()
            return
        self.card.show_item(it)
        if isinstance(it, El):                     # карточка не должна закрывать то, о чём она
            x = (self.view._rect(it).center() * self.view.scale + self.view.off).x()
            if x > self.card.x() - 30:
                self.view.off.setX(self.view.off.x() - (x - self.card.x() / 2))
                self.view.fit = False
                self.view.update()

    def escape(self) -> bool:
        """Esc: закрыть карточку, выйти из режима. True — было что закрывать."""
        if self.card.isVisible():
            self.card.close_()
            return True
        if self.view.other:
            self.b_cmp.setChecked(False)
            self.toast.hide()
            self.draw()
            return True
        if self.view.moving:
            self.b_move.setChecked(False)
            self.set_moving()
            return True
        if self.view.zone:
            self.whole()
            return True
        return False


class SchemeWindow(QWidget):
    """Схема в отдельном окне."""

    def __init__(self, st: State, parent: QWidget):
        super().__init__(parent, Qt.WindowType.Window)
        self.setWindowTitle(f"Схема — {APP}")
        self.resize(1200, 800)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.preview = Preview(st, own=True)
        v.addWidget(self.preview)
        QShortcut(QKeySequence("Esc"), self, activated=self.preview.escape)
        self.preview.refresh()


__all__ = ["Preview", "SchemeWindow", "Card", "QToolButton", "fill_makers", "set_mark", "take", "row_of"]
