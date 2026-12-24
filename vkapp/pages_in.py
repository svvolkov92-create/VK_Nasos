"""Страницы исходных данных: потребители и зоны (остальные — просто формы по описанию)."""
from __future__ import annotations

import re
from dataclasses import replace
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from vkcore.schema import CONS, CONS_NORM, FIRE_ZONE, GROUPS, READY_ZONE, SEG, ZONE, F, fire_by_zones, new_zone
from vkcore.units import fmt

from .state import State
from .widgets import Edit, Form, Page, button, label, set_st

G = {g.key: g for g in GROUPS}


def clear(lay: Any) -> None:
    while lay.count():
        it = lay.takeAt(0)
        w = it.widget()
        if w:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif it.layout():
            clear(it.layout())


class ConsumersPage(Page):
    def __init__(self, st: State):
        super().__init__("Потребители и расходы", "Программа считает расходы по СП 30.13330 или берёт готовые. Нормы подставляются из справочника.")
        self.st = st
        self.box.addWidget(Form(st, G["cons"], False))
        self.card = QFrame()
        self.card.setObjectName("card")
        self.grid = QGridLayout(self.card)
        self.grid.setContentsMargins(16, 12, 16, 14)
        self.box.addWidget(self.card)
        self.box.addStretch(1)
        st.replaced.connect(self.rebuild)
        st.changed.connect(self.sync)
        self.shape: Any = None
        self.rebuild()

    def sync(self) -> None:
        if self.shape != self._shape():
            self.rebuild()

    def _shape(self) -> Any:
        d = self.st.project.data
        return d["cons"]["mode"], len(d["consumers"]), [z["n"] for z in d["zones"]]

    def rebuild(self) -> None:
        self.shape = self._shape()
        d = self.st.project.data
        self.card.setVisible(d["cons"]["mode"] == "list")
        clear(self.grid)
        g = self.grid
        for j, t in enumerate(("Потребитель", "Зона", "Количество U", "Приборов N", "", "")):
            g.addWidget(label(t, "sub"), 0, j)
        g.setColumnStretch(0, 1)
        names = [c["name"] for c in self.st.norms.data["consumers"]["value"]]
        for i, c in enumerate(d["consumers"]):
            for j, f in enumerate(CONS):
                f2 = F(f.key, f.title, f.kind, f.unit, options=[(a, a) for a in names]) if f.key == "type" else F("zone", "", "choice", options=[(z["n"], str(z["n"])) for z in d["zones"]]) if f.key == "zone" else f
                e = Edit(f2)
                e.put(c.get(f.key))
                e.setMinimumWidth(230 if f.key == "type" else 70)
                set_st(e.w, "miss" if c.get(f.key) in (None, "") else "")
                e.changed.connect(lambda v, c=c, k=f.key, e=e: self.put(c, k, v, e))
                g.addWidget(e, i + 1, j)
            g.addWidget(button("Нормы" + (" ✎" if c.get("norm") else "…"), lambda c=c: self.norm(c)), i + 1, 4)
            g.addWidget(button("Убрать", lambda i=i: self.drop(i)), i + 1, 5)
        g.addWidget(button("Добавить потребителей", self.add), len(d["consumers"]) + 1, 0, alignment=Qt.AlignmentFlag.AlignLeft)

    def put(self, c: dict, k: str, v: Any, e: Edit) -> None:
        c[k] = v
        set_st(e.w, "miss" if v in (None, "") else "")
        self.st.touch()

    def add(self) -> None:
        d = self.st.project.data
        last = d["consumers"][-1] if d["consumers"] else {"type": self.st.norms.data["consumers"]["value"][0]["name"]}
        d["consumers"].append({"type": last["type"], "zone": d["zones"][0]["n"], "u": None, "n": None})
        self.st.touch()
        self.rebuild()

    def drop(self, i: int) -> None:
        del self.st.project.data["consumers"][i]
        self.st.touch()
        self.rebuild()

    def norm(self, c: dict) -> None:
        base = next((a for a in self.st.norms.data["consumers"]["value"] if a["name"] == c["type"]), {})
        dlg = QDialog(self)
        dlg.setWindowTitle("Нормы расхода для этой строки")
        v = QVBoxLayout(dlg)
        v.addWidget(label("Пусто — значение из справочника. Своё значение действует только в этом проекте.", "sub", True))
        g = QGridLayout()
        v.addLayout(g)
        eds = {}
        for i, (k, t) in enumerate(CONS_NORM):
            e = Edit(F(k, t))
            e.put((c.get("norm") or {}).get(k))
            g.addWidget(label(t), i, 0)
            g.addWidget(e, i, 1)
            g.addWidget(label(f"справочник: {fmt(base.get(k), 3, True)}", "sub"), i, 2)
            eds[k] = e
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        v.addWidget(bb)
        if dlg.exec():
            own = {k: e.value for k, e in eds.items() if e.value is not None}
            c["norm"] = own
            self.st.touch()
            self.rebuild()


class ZonesPage(Page):
    def __init__(self, st: State):
        super().__init__("Зоны водоснабжения", "От одной до четырёх зон. Отметки — от 0,000. Потери в сети — числом или по участкам до диктующего прибора.")
        self.st = st
        row = QHBoxLayout()
        self.b_add = button("Добавить зону", self.add)
        row.addWidget(self.b_add)
        row.addStretch(1)
        self.box.addLayout(row)
        self.card = QFrame()
        self.card.setObjectName("card")
        self.grid = QGridLayout(self.card)
        self.grid.setContentsMargins(16, 12, 16, 14)
        self.grid.setHorizontalSpacing(12)
        self.box.addWidget(self.card)
        self.box.addStretch(1)
        st.replaced.connect(self.rebuild)
        st.changed.connect(self.sync)
        self.mode: Any = None
        self.rebuild()

    def _mode(self) -> Any:
        d = self.st.project.data
        return d["cons"]["mode"], d["gvs"]["scheme"], len(d["zones"]), fire_by_zones(d)

    def sync(self) -> None:
        if self.mode != self._mode():
            self.rebuild()

    def rebuild(self) -> None:
        d = self.st.project.data
        self.mode = self._mode()
        ready, closed, fire = d["cons"]["mode"] == "ready", d["gvs"]["scheme"] == "closed", fire_by_zones(d)
        clear(self.grid)
        g = self.grid
        r = 0
        for f in ZONE:
            if f.key in READY_ZONE and not ready or f.key == "h_h" and not closed or f.key in FIRE_ZONE and not fire:
                continue
            must = f.required or f.key in ("z_pk", "h_pk_net")
            t = label(f.title + (" *" if must else ""))
            t.setToolTip(f.help)
            g.addWidget(t, r, 0)
            for j, z in enumerate(d["zones"]):
                e = Edit(replace(f, unit="len") if f.unit == "head" else f)        # в таблице зон — только метры: столбцы узкие
                e.put(z.get(f.key))
                e.setMinimumWidth(110)
                need = must or f.key == "h_h" or (f.key == "q_s" and ready)
                if f.key in ("h_c", "h_h") and any(s["sys"] == ("c" if f.key == "h_c" else "h") for s in z["segments"]):
                    e.w.setEnabled(False)
                    e.w.setText("")
                    e.w.setPlaceholderText("по участкам")
                    need = False
                set_st(e.w, "miss" if need and z.get(f.key) in (None, "") else "")
                e.changed.connect(lambda v, z=z, k=f.key, e=e, need=need: self.put(z, k, v, e, need))
                g.addWidget(e, r, j + 1)
            r += 1
        for j, z in enumerate(d["zones"]):
            w = QWidget()
            h = QVBoxLayout(w)                                 # друг под другом: столбец зоны уже, две зоны видны рядом со схемой
            h.setContentsMargins(0, 6, 0, 0)
            h.addWidget(button(f"Участки ({len(z['segments'])})…", lambda z=z: self.segments(z)))
            b = button("Удалить", lambda j=j: self.drop(j))
            b.setEnabled(len(d["zones"]) > 1)
            h.addWidget(b)
            g.addWidget(w, r, j + 1)
        for c in range(6):                                     # лишнее место — правее последней зоны, где бы она ни была раньше
            g.setColumnStretch(c, int(c == len(d["zones"]) + 1))
        self.b_add.setEnabled(len(d["zones"]) < 4)

    def put(self, z: dict, k: str, v: Any, e: Edit, need: bool) -> None:
        if k == "n":
            for c in self.st.project.data["consumers"]:
                if c["zone"] == z["n"]:
                    c["zone"] = v
        z[k] = v
        set_st(e.w, "miss" if need and v in (None, "") else "")
        self.st.touch()

    def add(self) -> None:
        zs = self.st.project.data["zones"]
        zs.append(new_zone(max((z["n"] or 0) for z in zs) + 1))
        self.st.touch()
        self.rebuild()

    def drop(self, j: int) -> None:
        p = self.st.project
        del p.data["zones"][j]
        for box in (p.over, p.selection, p.elements, p.shifts):          # ключи следующих зон сдвигаются — ручные правки зон сбрасываем
            for k in list(box):
                m = re.search(r"(?:^|:)zone(\d+)", k)
                if m and int(m[1]) >= j:
                    del box[k]
        self.st.touch()
        self.rebuild()

    def segments(self, z: dict) -> None:
        dlg = SegDialog(z, self)
        if dlg.exec():
            z["segments"] = dlg.rows
            self.st.touch()
            self.rebuild()


class SegDialog(QDialog):
    def __init__(self, z: dict, parent: QWidget):
        super().__init__(parent)
        self.setWindowTitle(f"Зона {z['n']}: участки до диктующего прибора")
        self.resize(860, 380)
        self.rows = [dict(s) for s in z["segments"]]
        v = QVBoxLayout(self)
        v.addWidget(label("Δh = (λ·L/d + Σζ)·v²/2g. Если участки заданы, потери числом для этой сети не используются.", "sub", True))
        self.g = QGridLayout()
        v.addLayout(self.g)
        v.addStretch(1)
        self.bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.bb.accepted.connect(self.accept)
        self.bb.rejected.connect(self.reject)
        v.addWidget(self.bb)
        self.draw()

    def draw(self) -> None:
        clear(self.g)
        for j, f in enumerate(SEG):
            self.g.addWidget(label(f.title, "sub"), 0, j)
        for i, s in enumerate(self.rows):
            for j, f in enumerate(SEG):
                e = Edit(f)
                e.put(s.get(f.key))
                e.changed.connect(lambda v, s=s, k=f.key: s.__setitem__(k, v))
                self.g.addWidget(e, i + 1, j)
            self.g.addWidget(button("Убрать", lambda i=i: self.drop(i)), i + 1, len(SEG))
        b = QPushButton("Добавить участок")
        b.clicked.connect(self.add)
        self.g.addWidget(b, len(self.rows) + 1, 0, 1, 2)

    def add(self) -> None:
        last = self.rows[-1] if self.rows else {}
        self.rows.append({"l": None, "dn": None, "mat": last.get("mat", "Сталь оцинкованная"), "zeta": 0.0, "q": None, "sys": last.get("sys", "c")})
        self.draw()

    def drop(self, i: int) -> None:
        del self.rows[i]
        self.draw()
