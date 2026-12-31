"""Главные числа над страницей: видны всегда, после правки рядом стоит разница."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout

from vkcore.units import LS, M3H, fmt
from vkcore.why import of_element

from .state import State
from .style import C
from .widgets import button, label

Item = tuple[str, str, float | None, str, str, str, bool]          # ключ, название, число, запись, подсказка, откуда взялось, рост — к худшему


def numbers(st: State) -> list[Item]:
    r = st.result
    x, m = r.x, r.positions["meter"].chosen
    out: list[Item] = [("q", "Расход на вводе", x["q_in"] / LS, f"{fmt(x['q_in'] / LS)} л/с", f"{fmt(x['q_in_hr'] / M3H)} м³/ч в наибольший час", "q_s_tot" if r.data["gvs"]["scheme"] != "open" else "q_s_c", True)]
    if m:
        out.append(("meter", "Счётчик", None, m.rec["model"], f"{m.rec['maker']}, потери {fmt(m.metrics['dh'])} м", "dh_m", True))
    for g in r.groups:
        if g.key == "circ":
            continue
        q = r.positions[g.key].chosen
        out.append((g.key, g.title.replace("Насосная установка ", "Насосы ").replace("хоз.-питьевая ", ""), g.h, f"{fmt(g.h, 1)} м", (q.rec["model"] if q else "насос не подобран") + f", {g.n_work} + {g.n_res} шт., {fmt(g.q / M3H, 1)} м³/ч", of_element(type("E", (), {"params": {"position": g.key}})(), "Нужно на насос"), True))
    return out


class Strip(QFrame):
    explain = Signal(str)
    ask = Signal()                             # к вопросам

    def __init__(self, st: State):
        super().__init__()
        self.st = st
        self.setObjectName("numbers")
        self.h = QHBoxLayout(self)
        self.h.setContentsMargins(10, 4, 10, 4)
        self.h.setSpacing(18)
        self.was: dict[str, tuple[float | None, str]] = {}         # числа до последней правки
        self.now: dict[str, tuple[float | None, str]] = {}
        self.opened = -1
        self.shape: Any = None
        self.allowed = True                    # на «Обзоре» и в справочниках строка не нужна
        self.hide()
        st.changed.connect(self.refresh)

    def allow(self, on: bool) -> None:
        self.allowed = on
        self.setVisible(on and bool(self.now))

    def diff(self, key: str, v: float | None, text: str, worse: bool) -> tuple[str, str]:
        """(что приписать, цвет)."""
        if key not in self.was:
            return "", ""
        a, old = self.was[key]
        if v is None or a is None:
            return (f"было {old}", C.WRN) if old != text else ("", "")
        d = v - a
        if abs(d) < 0.05 and old == text or abs(d) < 0.005:
            return "", ""
        return ("▲ +" if d > 0 else "▼ −") + fmt(abs(d), 1 if abs(d) >= 0.05 else 2), C.WRN if (d > 0) == worse else C.OK

    def refresh(self) -> None:
        r = self.st.result
        ok = r.ok and not r.missing
        items = numbers(self.st) if ok else []          # по условным данным числа не показываем
        now = {k: (v, t) for k, _, v, t, *_ in items}
        if self.st.opened != self.opened:
            self.was, self.opened = {}, self.st.opened
        elif now != self.now:
            self.was = self.now
        self.now = now
        n = len(r.open_warnings(self.st.project.comments))
        shape = (now, self.was, n, self.st.style)
        if shape != self.shape:
            self.shape = shape
            self.build(items, n)
        self.setVisible(self.allowed and bool(items))

    def build(self, items: list[Item], n: int) -> None:
        from .pages_in import clear
        clear(self.h)
        self.diffs: dict[str, str] = {}
        for key, title, v, text, tip, src, worse in items:
            self.cell(title, text, tip, (lambda src=src: self.explain.emit(src)) if src else None, *self.diff(key, v, text, worse), key=key)
        self.cell("Осталось", f"вопросов: {n}" if n else "вопросов нет", "Открыть журнал проверок", self.ask.emit)
        self.h.addStretch(1)

    def cell(self, title: str, text: str, tip: str, fn: Any, more: str = "", color: str = "", key: str = "") -> None:
        v = QVBoxLayout()
        v.setSpacing(0)
        v.addWidget(label(title, "tiny"))
        row = QHBoxLayout()
        row.setSpacing(6)
        b = button(text, fn or (lambda: None), "num2")
        b.setToolTip(tip + ("\nЩёлкните, чтобы увидеть, откуда взялось число" if fn and key else ""))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        row.addWidget(b)
        if more:
            d = label(more)
            d.setStyleSheet(f"color: {color}; font-weight: 600")
            row.addWidget(d)
            self.diffs[key] = more
        row.addStretch(1)
        v.addLayout(row)
        self.h.addLayout(v)


__all__ = ["Strip", "numbers"]
