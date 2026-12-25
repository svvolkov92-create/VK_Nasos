"""Подбор и спецификация: все позиции схемы таблицей, под ней — варианты из базы для выбранной позиции."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QSplitter, QVBoxLayout, QWidget

from vkcore import select
from vkcore.charts import pump_chart
from vkcore.equipdb import EquipError
from vkcore.result import Option
from vkcore.scheme import El
from vkcore.units import M3H, fmt, parse

from .groups import FamiliesView, Trio
from .preview import HAND, fill_makers, set_mark, take
from .state import State
from .style import C
from .widgets import Combo, Page, Table, button, label, set_st

GROUPS = [("all", "Все позиции"), ("todo", "Без марки и под вопросом"), ("pumps", "Насосы и счётчики"), ("arm", "Арматура и баки"), ("kip", "Приборы и прочее")]
PUMP = ["", "Изготовитель", "Марка", "DN", "Режим", "Запас", "КПД", "кВт", "Масса", "Вывод"]
METER = ["", "Изготовитель", "Марка", "DN", "Потери", "При пожаре", "Qmin", "Qmax", "Масса", "Вывод"]
OTHER = ["", "Изготовитель", "Марка", "DN", "PN", "Потери", "Присоединение", "Габариты", "Масса", "Вывод"]
W = {"pump": [24, 108, 116, 40, 118, 62, 52, 52, 62, 180], "meter": [24, 114, 130, 40, 80, 96, 60, 60, 62, 200], "": [24, 108, 180, 44, 44, 70, 124, 120, 62, 180]}


class SelectPage(Page):
    shown_el = Signal(str)                      # показать элемент на схеме

    def __init__(self, st: State):
        super().__init__("Подбор оборудования", "Арматуру удобно подбирать группами: серия ставится сразу на все одинаковые изделия. Насосы и отдельные позиции — в списке позиций.", False)
        self.st = st
        self.cur: str | None = None             # ключ первого элемента позиции
        self.shown: list[Option] = []
        self.tight = False
        self.listed: str | None = None          # для какой позиции собран список изготовителей
        self.later = QTimer(self, singleShot=True, interval=0)
        self.later.timeout.connect(self.reveal)
        bar = QHBoxLayout()
        self.b_mode: dict[str, QPushButton] = {}
        two = QHBoxLayout()
        two.setSpacing(0)
        for k, t in (("list", "Насосы и позиции"), ("groups", "Арматура группами")):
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
        self.count = label("", "sub")
        bar.addWidget(self.count, 1)
        self.l_maker = label("Насосы:")
        bar.addWidget(self.l_maker)
        self.maker = Combo()
        self.maker.setMinimumWidth(120)
        self.maker.setToolTip("Изготовитель, из которого программа подбирает все насосные группы")
        self.maker.activated.connect(self.set_maker)
        bar.addWidget(self.maker)
        self.b_fill = button("Заполнить пустые из базы", self.fill_empty)
        self.b_fill.setToolTip("Поставить первую подходящую марку из базы всем позициям без марки")
        bar.addWidget(self.b_fill)
        self.gap = QWidget()
        bar.addWidget(self.gap, 1)
        self.box.addLayout(bar)
        self.fams = FamiliesView(st)
        self.fams.single.connect(self.go)
        self.box.addWidget(self.fams, 1)
        sp = self.sp = QSplitter(Qt.Orientation.Vertical)
        self.box.addWidget(sp, 1)
        self.pos = Table(["Поз.", "Наименование", "Изготовитель", "Марка", "Кол.", "Масса, кг", "Статус"], [48, 300, 116, 160, 48, 82, 128], 1)
        self.pos.itemSelectionChanged.connect(self.turn)
        sp.addWidget(self.pos)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 8, 0, 0)
        v.setSpacing(6)
        top = QHBoxLayout()
        self.head = label("", "h2", True)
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
        v.addWidget(self.trio, 1)
        low = QHBoxLayout()
        self.t = Table(PUMP, W["pump"], 9)
        self.t.itemSelectionChanged.connect(self.chart)
        self.t.itemDoubleClicked.connect(lambda _: self.pick())
        low.addWidget(self.t, 5)
        self.pic = QLabel()
        self.pic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        low.addWidget(self.pic, 2)
        v.addLayout(low, 1)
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
        sp.addWidget(w)
        sp.setSizes([300, 380])
        sp.setChildrenCollapsible(False)
        self.set_view("list")
        self.live(st, self.refresh)

    def set_view(self, k: str) -> None:
        """list — насосы и отдельные позиции, groups — арматура группами."""
        self.view_ = k
        for a, b in self.b_mode.items():
            b.setChecked(a == k)
        self.sp.setVisible(k == "list")
        self.fams.setVisible(k == "groups")
        for w in (self.flt, self.count, self.l_maker, self.maker):
            w.setVisible(k == "list" and not (self.tight and w in (self.count, self.l_maker)))
        self.b_fill.setVisible(k == "groups")
        self.gap.setVisible(k == "groups")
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
            for w in (self.count, self.l_maker):
                w.setVisible(not self.tight and self.view_ == "list")
            self.columns()
            self.chart()

    def columns(self) -> None:
        for i in (2, 5):
            self.pos.setColumnHidden(i, self.tight)
        self.pos.setColumnWidth(3, 128 if self.tight else 160)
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
        self.b_fill.setEnabled(bool(s))
        if s is None:
            self.pos.fill([])
            self.count.setText("")
            self.cur = None
            self.detail()
            return
        st, f = r.x["status"], self.flt.currentData()
        n = {k: sum(1 for t in st.values() if t == k) for k in select.STATUS}
        self.count.setText(", ".join(f"{t} {n[k]}" for k, t in select.STATUS.items() if n[k]))
        rows, colors, data, at = [], {}, [], 0
        for a in s.spec:
            e = s.el(a.keys[0])
            t = st[a.pos]
            if (f == "todo" and t == "ok") or (f not in ("all", "todo") and self.kind(e) != f):
                continue
            if self.cur in a.keys:
                at = len(rows)
            if t in ("bad", "old", "none"):
                colors[len(rows)] = C.ERR if t == "bad" else C.WRN if t == "old" else C.MUT
            rows.append([a.pos, a.name, a.maker, a.model, fmt(a.qty, 0), fmt(a.mass, 2, True) if a.mass else "", select.STATUS[t]])
            data.append(a.keys)
        self.pos.fill(rows, colors, data, keep=False)
        self.pos.blockSignals(True)
        if rows:
            self.pos.selectRow(at)
        self.pos.blockSignals(False)
        self.turn(False)

    def turn(self, show: bool = True) -> None:
        keys = self.pos.current()
        was, self.cur = self.cur, keys[0] if keys else None
        self.detail()
        if show and self.cur and was != self.cur:
            self.shown_el.emit(self.cur)

    def go(self, key: str) -> None:
        """Открыть позицию: ключ элемента или группы («zone1», «meter»)."""
        s = self.st.result.scheme
        if s is None:
            return
        e = s.el(key) or next((a for a in s.els if a.params.get("position") == key), None)
        if e:
            self.set_view("list")
            self.flt.blockSignals(True)
            self.flt.setCurrentIndex(0)
            self.flt.blockSignals(False)
            self.cur = next((r.keys[0] for r in s.spec if e.key in r.keys), None)
            self.fill()
            self.reveal()
            self.later.start()                     # страницу только что открыли: высоты строк ещё не посчитаны

    def reveal(self) -> None:
        it = self.pos.item(self.pos.currentRow(), 0)
        if it:
            self.pos.scrollToItem(it, self.pos.ScrollHint.PositionAtCenter)

    def el(self) -> El | None:
        s = self.st.result.scheme
        return s.el(self.cur) if s and self.cur else None

    # ---------------------------------------------------------------- варианты
    def detail(self) -> None:
        e, r = self.el(), self.st.result
        for a in (self.b_pick, self.b_auto, self.only, self.f_maker, self.hand, self.pill, self.t):
            a.setVisible(e is not None)
        self.need.setText("")
        self.trio.hide()
        self.b_full.hide()
        if e is None:
            self.head.setText("Подбор появится после расчёта" if r.scheme is None else "Выберите позицию")
            self.t.setRowCount(0)
            self.pic.clear()
            return
        q = r.positions.get(str(e.params.get("position", "")))
        self.head.setText(f"Поз. {e.pos}. " + (q.title if q else e.name))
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
                self.trio.fill(q)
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
        self.shown = [o for o in self.options(e) if (o.ok or not self.only.isChecked()) and (not m0 or o.rec.get("maker") == m0)]
        ch = q.chosen if q else None
        now = (ch.rec.get("maker"), ch.rec["model"]) if ch else (e.maker, e.model)
        if ch and not m0 and not any((o.rec.get("maker"), o.rec["model"]) == now for o in self.shown):
            self.shown.insert(0, ch)
        head = {"pump": PUMP, "meter": METER}.get(kind) or [{"kip": "Предел", "drain": "Мощность"}.get(e.kind, t) if t == "Габариты" else t for t in OTHER]
        blind = e.kind == "drain" and not (e.params.get("q") and e.params.get("h_need"))
        self.t.setHorizontalHeaderLabels(head)
        for i, w in enumerate(W[kind if kind in W else ""][:-1]):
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
            rows.append(a)
            colors[i] = C.OK if sel else C.INK if o.ok else C.OFF
        self.t.fill(rows, colors, list(range(len(rows))), keep=False)
        self.t.horizontalHeaderItem(2).setToolTip("* — запись базы не проверена")
        self.b_pick.setEnabled(bool(rows))
        if rows:
            self.t.selectRow(cur)
        self.chart()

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
            self.st.touch()
        else:
            QMessageBox.information(self, "Подбор арматуры", "Для позиций без марки в базе ничего не нашлось. Впишите марку сами или пополните базу.")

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
