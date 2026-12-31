"""Помещение: размеры, план и объём с агрегатами по каталогам. Вводы, выводы и агрегаты двигают мышью; нарушенные проходы видны сразу."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QPushButton, QScrollArea, QSplitter, QVBoxLayout, QWidget

from vkcore import room
from vkcore.room import Plan, Unit
from vkcore.schema import F, Group
from vkcore.units import fmt

from .pages_in import G, clear
from .panels import Note
from .room_view import RoomView
from .state import State
from .style import C
from .widgets import Edit, Form, IconButton, Page, RowButton, button, label

TIP = {"plan": "Тяните агрегат, ввод, вывод или дверь. R — повернуть, стрелки — сдвинуть на 5 см, Shift — точнее. Колесо — масштаб.",
       "3d": "По пустому месту — повернуть, Shift или правая кнопка — сдвинуть. Агрегаты и вводы двигаются и здесь.",
       "measure": "Щёлкните две точки. Квадратик — точка попала на угол, ось или край. Esc — отменить начатый размер."}
PLACE = ("x", "y", "z", "at")
SIZES = (("l", "Длина"), ("b", "Глубина"), ("h", "Высота"))


class RoomPage(Page):
    def __init__(self, st: State):
        super().__init__("Помещение", "", False)
        self.st = st
        self.pl: Plan | None = None
        self.base: set[str] = set()            # коллизии, которые уже были
        self.rules: room.Rules | None = None
        self.shown = ""                        # чьи числа сейчас в карточке
        sp = QSplitter(Qt.Orientation.Horizontal)
        sp.setChildrenCollapsible(False)
        sp.addWidget(self.left())
        sp.addWidget(self.right())
        sp.setSizes([376, 900])
        sp.setStretchFactor(1, 1)
        self.box.addWidget(sp, 1)
        self.live(st, self.load)
        self.load()

    # ---------------------------------------------------------------- из чего состоит
    def left(self) -> QWidget:
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setMinimumWidth(376)
        body = QWidget()
        body.setObjectName("body")
        v = QVBoxLayout(body)
        v.setContentsMargins(0, 0, 8, 0)
        v.setSpacing(10)
        self.own = QFrame()
        self.own.setObjectName("card")
        h = QVBoxLayout(self.own)
        h.setContentsMargins(14, 10, 14, 10)
        self.own_text = label("", wrap=True)
        h.addWidget(self.own_text)
        h.addWidget(button("Принять эти размеры", self.accept), alignment=Qt.AlignmentFlag.AlignLeft)
        v.addWidget(self.own)
        v.addWidget(self.item_card())
        self.faults = QFrame()
        self.faults.setObjectName("card")
        self.fv = QVBoxLayout(self.faults)
        self.fv.setContentsMargins(14, 10, 14, 10)
        self.fv.setSpacing(6)
        v.addWidget(self.faults)
        self.things = QFrame()
        self.things.setObjectName("card")
        self.tv = QVBoxLayout(self.things)
        self.tv.setContentsMargins(6, 10, 6, 10)
        self.tv.setSpacing(0)
        v.addWidget(self.things)
        self.stuff = QFrame()
        self.stuff.setObjectName("card")
        self.mv = QVBoxLayout(self.stuff)
        self.mv.setContentsMargins(14, 10, 14, 10)
        self.mv.setSpacing(3)
        v.addWidget(self.stuff)
        fs = G["room"].fields
        for at, title, part in ((0, "Размеры помещения", fs[:3]), (6, "Дверь, приямок, документы", fs[3:])):
            card = QFrame()
            card.setObjectName("card")
            cv = QVBoxLayout(card)
            cv.setContentsMargins(14, 10, 14, 12)
            cv.addWidget(label(title, "h2"))
            cv.addWidget(Form(self.st, Group("room", title, part), False, True))
            v.insertWidget(at, card)
        v.addStretch(1)
        area.setWidget(body)
        return area

    def item_card(self) -> QFrame:
        """Выбранный агрегат: место и размеры числами."""
        self.item = QFrame()
        self.item.setObjectName("card")
        g = QGridLayout(self.item)
        g.setContentsMargins(14, 10, 14, 12)
        g.setVerticalSpacing(6)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        self.i_name = label("", "h2", True)
        self.i_src = label("", "sub", True)
        g.addWidget(self.i_name, 0, 0, 1, 4)
        g.addWidget(self.i_src, 1, 0, 1, 4)
        self.eds: dict[str, Edit] = {}
        self.caps: dict[str, Any] = {}
        for n, (k, t) in enumerate((("x", "Слева"), ("y", "Снизу"), *SIZES, ("z", "Ось"), ("at", "От угла"))):
            e = Edit(F(k, t, lo=0, nd=2), plain=True)
            e.setMinimumWidth(60)
            if k in PLACE:                                   # место — когда число дописано: иначе «2» от «2,5» сдвинуло бы агрегат
                e.w.editingFinished.connect(lambda k=k: self.entered(k))
            else:
                e.changed.connect(lambda v, k=k: self.typed(k, v))
            q = label(t + ", м", "sub")
            q.setFixedWidth(88)
            g.addWidget(q, 2 + n // 2, 2 * (n % 2))
            g.addWidget(e, 2 + n // 2, 2 * (n % 2) + 1)
            self.eds[k], self.caps[k] = e, q
        row = QHBoxLayout()
        self.b_turn = button("Повернуть", lambda: self.turn(self.view.sel))
        self.b_flip = button("Вход с другого конца", self.flip)
        row.addWidget(self.b_turn)
        row.addWidget(self.b_flip)
        row.addStretch(1)
        g.addLayout(row, 6, 0, 1, 4)
        row = QHBoxLayout()
        self.b_off = button("Стоит в другом помещении", lambda: self.away(self.view.sel, True), "link")
        self.b_def = button("Вернуть размеры по каталогу", self.default, "link")
        row.addWidget(self.b_off)
        row.addWidget(self.b_def)
        row.addStretch(1)
        g.addLayout(row, 7, 0, 1, 4)
        self.item.hide()
        return self.item

    def right(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 0, 0, 0)
        v.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.view = RoomView()
        grp = QButtonGroup(self)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.b_view: dict[str, QPushButton] = {}
        for k, t in (("plan", "План"), ("3d", "3D")):
            b = QPushButton(t)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.clicked.connect(lambda _=False, k=k: self.set_view(k))
            grp.addButton(b)
            seg.addWidget(b)
            self.b_view[k] = b
        bar.addLayout(seg)
        self.looks = QWidget()
        lh = QHBoxLayout(self.looks)
        lh.setContentsMargins(4, 0, 0, 0)
        lh.setSpacing(0)
        for k, t in (("iso", "Под углом"), ("front", "Спереди"), ("side", "Сбоку")):
            b = QPushButton(t)
            b.setObjectName("seg")
            b.clicked.connect(lambda _=False, k=k: self.view.look(k))
            lh.addWidget(b)
        bar.addWidget(self.looks)
        self.b_measure = QPushButton("Измерить")
        self.b_measure.setObjectName("seg")
        self.b_measure.setCheckable(True)
        self.b_measure.toggled.connect(self.ruler)
        bar.addWidget(self.b_measure)
        self.b_erase = IconButton("erase", "Стереть размеры", self.view.clear_sizes)
        bar.addWidget(self.b_erase)
        self.b_pipes = IconButton("pipes", "Трубы и фитинги", check=True)
        self.b_pipes.setChecked(True)
        self.b_pipes.toggled.connect(self.show_pipes)
        bar.addWidget(self.b_pipes)
        self.b_hang = IconButton("hang", "Опоры и подвесы", check=True)
        self.b_hang.setChecked(True)
        self.b_hang.toggled.connect(self.show_supports)
        bar.addWidget(self.b_hang)
        self.b_walk = IconButton("walk", "Проходы: зелёное — куда можно дойти от двери, штрих — место обслуживания", check=True)
        self.b_walk.setChecked(True)
        self.b_walk.toggled.connect(self.show_walks)
        bar.addWidget(self.b_walk)
        self.b_flow = IconButton("flow", "Направление воды", check=True)
        bar.addWidget(self.b_flow)
        bar.addWidget(IconButton("fit", "Показать всё", self.view.whole))
        bar.addWidget(IconButton("copy", "Скопировать картинку", self.copy))
        bar.addStretch(1)
        self.b_again = button("Расставить заново", self.again)
        self.b_again.setToolTip("Программа сама подберёт места с нужными проходами. Отменить — Ctrl+Z")
        bar.addWidget(self.b_again)
        v.addLayout(bar)
        v.addWidget(self.flow_bar())
        v.addWidget(self.view, 1)
        self.hint = label("", "sub", True)
        v.addWidget(self.hint)
        self.view.picked.connect(lambda _: self.show_item())
        self.view.moving.connect(self.on_move)
        self.view.dropped.connect(self.store)
        self.view.turned.connect(self.turn)
        self.view.refused.connect(self.refuse)
        self.calm = QTimer(self, singleShot=True, interval=7000)
        self.calm.timeout.connect(self.tip)
        self.view.measured.connect(lambda: self.b_erase.setEnabled(bool(self.view.sizes)))
        self.b_erase.setEnabled(False)
        self.set_view(self.st.cfg.get("room_view", "plan"))
        return w

    def flow_bar(self) -> QWidget:
        """Направление воды: режим и движение. Видна, пока стрелки включены."""
        cfg = self.st.cfg
        self.stream = QWidget()
        h = QHBoxLayout(self.stream)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(label("Поток воды:", "sub"))
        h.addSpacing(8)
        grp = QButtonGroup(self)
        self.b_mode: dict[str, QPushButton] = {}
        for k, t in (("norm", "Обычный режим"), ("fire", "При пожаре")):
            b = QPushButton(t)
            b.setObjectName("seg")
            b.setCheckable(True)
            b.clicked.connect(self.show_flow)
            grp.addButton(b)
            h.addWidget(b)
            self.b_mode[k] = b
        self.b_mode["norm"].setChecked(True)
        h.addSpacing(8)
        self.b_move = IconButton("play", "Движение стрелок", check=True)
        h.addWidget(self.b_move)
        h.addSpacing(8)
        h.addWidget(label("Белые — вода идёт, жёлтые — стоит. Наведите на трубу — расход.", "sub"))
        h.addStretch(1)
        self.b_flow.setChecked(cfg.get("room_flow", True))
        self.b_move.setChecked(cfg.get("room_motion", True))
        self.b_flow.toggled.connect(self.show_flow)
        self.b_move.toggled.connect(self.show_flow)
        self.show_flow()
        return self.stream

    # ---------------------------------------------------------------- вид
    def show_flow(self) -> None:
        on, move, cfg = self.b_flow.isChecked(), self.b_move.isChecked(), self.st.cfg
        self.stream.setVisible(on)
        self.view.set_flow(("fire" if self.b_mode["fire"].isChecked() else "norm") if on else "", move)
        if (cfg.get("room_flow", True), cfg.get("room_motion", True)) != (on, move):
            cfg["room_flow"], cfg["room_motion"] = on, move
            self.st.save_cfg()

    def set_view(self, k: str) -> None:
        self.b_view[k].setChecked(True)
        self.view.set_flat(k == "plan")
        self.looks.setVisible(k == "3d")
        if self.st.cfg.get("room_view", "plan") != k:
            self.st.cfg["room_view"] = k
            self.st.save_cfg()
        self.tip()

    def ruler(self, on: bool) -> None:
        self.view.set_measure(on)
        self.tip()

    def tip(self) -> None:
        self.hint.setStyleSheet("")
        self.hint.setText(TIP["measure" if self.b_measure.isChecked() else "plan" if self.view.flat else "3d"])

    def show_pipes(self, on: bool) -> None:
        self.view.pipes = on
        self.view.update()

    def show_walks(self, on: bool) -> None:
        self.view.walks = on
        self.view.touch()

    def show_supports(self, on: bool) -> None:
        self.view.supports = on
        self.view.update()

    def copy(self) -> None:
        QGuiApplication.clipboard().setPixmap(QWidget.grab(self.view))              # у вида есть своё поле grab — что тянут мышью
        self.hint.setText("Картинка в буфере обмена — вставьте её в письмо или документ.")

    # ---------------------------------------------------------------- данные
    def load(self) -> None:
        """Проект изменился: план заново. Места, заданные вручную, остаются."""
        st = self.st
        assert st.db is not None
        self.pl = st.result.x.get("room") or room.make(st.project, st.result, st.norms, st.db.items)
        self.rules = room.Rules(st.norms, self.pl.deep) if self.pl else None
        self.view.show_plan(self.pl, self.rules)
        self.view.loose = not self.frozen()
        fire = bool(self.pl and any(ln.qf > ln.q + 1e-9 for ln in self.pl.links))
        for b in self.b_mode.values():                       # без пожаротушения режим один
            b.setVisible(fire)
        if not fire and self.b_mode["fire"].isChecked():
            self.b_mode["norm"].setChecked(True)
            self.show_flow()
        pl = self.pl
        self.base = {c.text for c in pl.clash} if pl else set()
        self.own.setVisible(bool(pl and pl.auto_size))
        if pl and pl.auto_size:
            self.own_text.setText(f"Размеры не заданы. Программа взяла наименьшее помещение, куда всё встаёт с проходами и без коллизий: {fmt(pl.l, 1, True)} × {fmt(pl.w, 1, True)} м.")
        self.show_list()
        self.show_faults()
        self.show_stuff()
        self.show_item()

    def on_move(self) -> None:
        """Во время протяжки обновляется только то, что зависит от места: проходы, материалы, потери."""
        self.show_faults()
        self.show_stuff()
        self.show_item()

    def show_faults(self) -> None:
        clear(self.fv)
        pl = self.pl
        self.faults.setVisible(pl is not None)
        if not pl:
            return
        hard, bad, tips = ([a for a in pl.problems if a.level == k] for k in ("clash", "norm", "tip"))
        for n, yes, no in ((len(hard), "Коллизии", "Коллизий нет"), (len(bad), "Нарушено проходов", "Проходы выдержаны")):
            head = label(f"{yes}: {n}" if n else no, "h2")
            head.setStyleSheet(f"color: {C.ERR if n else C.OK}")
            self.fv.addWidget(head)
        if hard:
            self.fv.addWidget(label("С коллизиями документы не выпускаются.", "sub", True))
        for a in [*hard, *bad, *tips]:
            q = label(a.text + (f"\n{a.ref}" if a.ref else ""), wrap=True)
            q.setStyleSheet(f"color: {C.MUT if a.level == 'tip' else C.INK}; padding-left: 6px; border-left: 3px solid {C.WRN_LN if a.level == 'tip' else C.ERR};")
            q.setCursor(Qt.CursorShape.PointingHandCursor)
            q.mousePressEvent = lambda _e, k=a.keys[0]: self.choose(k)          # type: ignore[method-assign]
            self.fv.addWidget(q)

    def show_list(self) -> None:
        clear(self.tv)
        pl = self.pl
        self.things.setVisible(pl is not None)
        if not pl:
            return
        t = label("Что стоит", "h2")
        t.setContentsMargins(10, 0, 0, 4)
        self.tv.addWidget(t)
        for u in pl.units:
            b = RowButton(f"{self.view.numbers[u.key]}. {u.name} — {'≈ ' if u.guess else ''}{fmt(u.l, 2)} × {fmt(u.b, 2)} × {fmt(u.z + u.h if u.kind == 'node' else u.h, 2)} м", lambda k=u.key: self.choose(k))
            b.setToolTip(f"{u.name}\n{u.size}\n{u.src}".replace("\n\n", "\n"))
            self.tv.addWidget(b)
        for key, name in pl.off:
            row = QHBoxLayout()
            row.setContentsMargins(10, 4, 6, 4)
            q = label(name, "sub", True)
            row.addWidget(q, 1)
            row.addWidget(button("Поставить здесь", lambda key=key: self.away(key, False), "link"), alignment=Qt.AlignmentFlag.AlignTop)
            self.tv.addLayout(row)

    def show_stuff(self) -> None:
        """Потери и материалы по плану: меняются вместе с местом агрегатов."""
        clear(self.mv)
        pl = self.pl
        self.stuff.setVisible(bool(pl and pl.bom))
        if not pl or not pl.bom:
            return
        d = self.st.result.data
        own, known = d["ps"]["h_int"], bool(d["room"]["l"] and d["room"]["w"])
        self.mv.addWidget(label("Потери в обвязке", "h2"))
        for u in pl.units:
            lo = pl.loss.get(u.key)
            if lo:
                q = label(f"{u.name}: {fmt(lo.used, 1, True)} м", "", True)
                q.setToolTip("\n".join(f"{t} — {fmt(v, 2, True)} м" for t, v in lo.parts) + f"\nВсего {fmt(lo.total, 2, True)} м, в расчёте — вверх до 0,1 м")
                self.mv.addWidget(q)
        self.mv.addWidget(label(f"В расчёте — ваше число: {fmt(own, 1, True)} м. Очистите поле на странице «Насосная», и напор насосов пойдёт по плану." if own is not None else "Входят в напор насосов." if known else "В расчёт пойдут, когда вы зададите размеры помещения.", "sub", True))
        t = label("Материалы", "h2")
        t.setContentsMargins(0, 8, 0, 0)
        self.mv.addWidget(t)
        goes = known and d["room"]["bom"]
        ok = room.approved(self.st.project, pl)
        if goes:
            n = Note()
            n.say("ok" if ok else "warn", "План утверждён, количества окончательные. Сдвинете что-нибудь — отметка снимется." if ok else "Количества предварительные: трассу проложила программа. В спецификации они со знаком ≈.")
            self.mv.addWidget(n)
            if not ok:
                b = button("Утвердить план", self.approve, "pri")
                b.setEnabled(not pl.clash and not pl.unplaced)
                b.setToolTip("Места агрегатов и трассы вас устраивают: пометка «предварительно» исчезнет" if b.isEnabled() else "Сначала уберите пересечения и поставьте все агрегаты")
                self.mv.addWidget(b, alignment=Qt.AlignmentFlag.AlignLeft)
        about = "" if ok or not goes else "≈ "
        rows = "".join(f"<tr><td style='padding:2px 8px 2px 0'>{a.name}" + (f"<br><span style='color:{C.MUT}'>{a.note}</span>" if a.note.startswith("в поставке") else "") + f"</td><td align='right' style='white-space:nowrap; padding:2px 0'>{about}{fmt(a.qty, 1, True)} {a.unit}</td></tr>" for a in pl.bom)
        q = label(f"<table width='100%' cellspacing='0'>{rows}</table>", "", True)          # одна надпись: список обновляется на каждый шаг мыши
        q.setTextFormat(Qt.TextFormat.RichText)
        self.mv.addWidget(q)
        self.mv.addWidget(label("Попадают в спецификацию." if known and d["room"]["bom"] else "В спецификацию не идут: " + ("снята галочка ниже." if known else "не заданы размеры помещения."), "sub", True))

    def approve(self) -> None:
        """План устраивает: места и количества больше не предварительные."""
        assert self.pl is not None
        p = self.st.project
        room.keep(p, self.pl)
        p.layout["approved"] = room.fingerprint(self.pl)
        self.st.touch()
        self.st.flush()

    def show_item(self) -> None:
        pl, key = self.pl, self.view.sel
        u = pl.unit(key) if pl else None
        o = pl.opening(key) if pl else None
        self.item.setVisible(bool(u or o))
        if not (u or o) or not pl:
            return
        vals: dict[str, float | None]
        if u:
            self.i_name.setText(u.name)
            self.i_src.setText("; ".join(t for t in (u.size, u.src) if t))
            vals = {"x": u.x, "y": u.y, "l": u.l, "b": u.b, "h": u.h, **({"z": u.z} if u.kind == "node" else {})}
            if u.kind in ("pumps", "node"):
                vals.pop("h")
            if u.kind == "pit":
                vals = {"x": u.x, "y": u.y}
        else:
            assert o
            self.i_name.setText(o.name + (f" DN {fmt(o.dn, 0)}" if o.dn else ""))
            self.i_src.setText({"S": "Нижняя стена плана", "N": "Верхняя стена плана", "W": "Левая стена плана", "E": "Правая стена плана"}[o.wall] + (". Другие агрегаты встанут под это место сами, пока вы их не двигали" if not self.frozen() and not o.out else ""))
            vals = {"at": o.at, **({"z": o.z} if o.key != "door" else {})}
        for k, e in self.eds.items():
            on = k in vals
            e.setVisible(on)
            self.caps[k].setVisible(on)
            v = vals.get(k)
            if on and not (e.w.hasFocus() and self.shown == key):          # в поле, где печатают, число не подменяем
                e.put(None if v is None else round(v, 2))
        self.shown = key
        self.b_turn.setVisible(bool(u and u.kind not in ("panel", "pit")))
        self.b_flip.setVisible(bool(u and u.kind in ("pumps", "node")))
        self.b_off.setVisible(bool(u and u.kind != "pit"))
        a = self.st.project.layout.get("units", {}).get(key, {})
        self.b_def.setVisible(any(a.get(k) for k in ("l", "b", "h", "z")))

    def frozen(self) -> bool:
        return any(a.get("x") is not None for a in self.st.project.layout.get("units", {}).values())

    # ---------------------------------------------------------------- правки
    def choose(self, key: str) -> None:
        self.view.sel = key
        self.view.update()
        self.show_item()

    def store(self, key: str) -> None:
        """Запомнить место после протяжки."""
        pl, p = self.pl, self.st.project
        if not pl or not self.rules:
            return
        o = pl.opening(key)
        moves = self.view.loose and o is not None and not o.out          # под новый ввод или дверь агрегаты переставятся: проверять рано
        if not moves:
            room.refresh(pl, self.rules)
            why = self.collides()
            if why:
                self.st.recompute()                          # план в памяти уже сдвинут: собрать его заново по проекту
                self.refuse(why)
                return
        if key == "door":
            p.layout["door"] = {"wall": pl.door.wall, "at": pl.door.at}
        elif o:
            p.layout.setdefault("ports", {})[key] = {"wall": o.wall, "at": o.at, "z": round(o.z, 3)}
        else:
            room.keep(p, pl)
        self.attempt() if moves else self.apply()

    def collides(self) -> str:
        """Коллизия, которой до этой правки не было."""
        return next((c.text for c in self.pl.clash if c.text not in self.base), "") if self.pl else ""

    def attempt(self) -> None:
        """Применить правку, а если от неё появилась коллизия — вернуть как было."""
        base = self.base
        self.apply()
        self.base = base
        why = self.collides()
        if why:
            self.st.undo()
            self.st.future.clear()
            self.refuse(why)
        elif self.pl:
            self.base = {c.text for c in self.pl.clash}

    def refuse(self, why: str) -> None:
        self.hint.setText(f"Сюда нельзя: {why[0].lower() + why[1:]}. Вернул на свободное место.")
        self.hint.setStyleSheet(f"color: {C.ERR}; font-weight: 600")
        self.calm.start()

    def apply(self) -> None:
        self.st.touch()
        self.st.flush()

    def unit(self) -> Unit | None:
        return self.pl.unit(self.view.sel) if self.pl else None

    def entered(self, k: str) -> None:
        """Число места дописано: применить и показать, что вышло."""
        u, o, v = self.unit(), self.pl.opening(self.view.sel) if self.pl else None, self.eds[k].value
        now = getattr(u or o, k, None)
        if v is not None and now is not None and abs(v - now) > 0.0051:
            self.typed(k, v)
        self.shown = ""
        self.show_item()

    def typed(self, k: str, v: float | None) -> None:
        pl, u, key = self.pl, self.unit(), self.view.sel
        if not pl:
            return
        if u and k in "xy" and u.placed:
            if v is None:
                return
            setattr(u, k, v)
            self.store(key)
        elif u:
            a = self.st.project.layout.setdefault("units", {}).setdefault(key, {})
            if v:
                a[k] = v
            else:
                a.pop(k, None)
            self.apply()
        else:
            o = pl.opening(key)
            if o and v is not None:
                setattr(o, k, v)
                o.manual = True
                self.store(key)

    def turn(self, key: str) -> None:
        u = self.unit()
        if not u or not u.placed or u.kind in ("panel", "pit"):
            return
        w, h = u.dims
        cx, cy = (u.x or 0) + w / 2, (u.y or 0) + h / 2
        u.rot = (u.rot + 90) % 360
        w, h = u.dims
        u.x, u.y = round(cx - w / 2, 3), round(cy - h / 2, 3)
        self.store(key)

    def flip(self) -> None:
        a = self.st.project.layout.setdefault("units", {}).setdefault(self.view.sel, {})
        a["flip"] = not a.get("flip")
        self.attempt()

    def away(self, key: str, off: bool) -> None:
        self.st.project.layout.setdefault("units", {}).setdefault(key, {})["off"] = off
        if off:
            self.view.sel = ""
        self.attempt()

    def default(self) -> None:
        a = self.st.project.layout.get("units", {}).get(self.view.sel, {})
        for k in ("l", "b", "h", "z"):
            a.pop(k, None)
        self.apply()

    def again(self) -> None:
        room.forget(self.st.project)
        self.apply()

    def accept(self) -> None:
        if self.pl:
            pl, p = self.pl, self.st.project
            p.set("room.l", round(pl.l, 2))
            p.set("room.w", round(pl.w, 2))
            if p.data["room"]["h"] in (None, ""):
                p.set("room.h", pl.h)
            self.apply()
