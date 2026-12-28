"""Куда, сколько и с какой скоростью течёт вода в помещении — в обычном режиме и при пожаре."""
from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from . import hydraulics as HY
from . import piping
from .units import LS, fmt

if TYPE_CHECKING:
    from .room import Plan

P3 = tuple[float, float, float]


@dataclass
class Run:
    """Прямой кусок трубы по ходу воды. q = 0 — вода стоит."""
    a: P3
    b: P3
    sysm: str
    dn: float
    r: float                               # наружный радиус трубы
    q: float                               # м³/с
    v: float                               # м/с
    name: str
    own: str = ""                          # агрегат, внутри которого кусок; пусто — труба помещения
    idle: str = ""                         # почему вода стоит; направление a → b — то, в котором она пойдёт

    def text(self) -> str:
        """Подсказка."""
        still = (self.idle or "в этом режиме расхода нет") if self.q <= 0 else f"расчётный расход {fmt(self.q / LS, 2)} л/с, {fmt(self.v, 2)} м/с"
        return f"{self.sysm} DN {fmt(self.dn, 0)}: {still}" + (f"\n{self.name}" if self.name else "")


def runs(pl: Plan, fire: bool = False) -> list[Run]:
    """Все куски: сначала трубы помещения в том же порядке, что и в деревьях, потом — внутри агрегатов."""
    if not pl.fitter:
        return []
    f = pl.fitter(pl)
    n_in = max(sum(a.b == "node.in" for a in pl.links), 1)
    out: list[Run] = []

    def add(a: P3, b: P3, sysm: str, dn: float, q: float, qf: float, name: str, own: str = "") -> None:
        p = f.pipe(dn)
        idle = "" if q > 0 else "без пожара вода стоит, стрелки показывают, куда она пойдёт" if qf > 0 else "запасная линия: сейчас весь расход идёт по другой"
        out.append(Run(a, b, sysm, dn, f.rad(dn), q, HY.velocity(q, p.d) if p and q > 0 else 0.0, name, own, idle))
    for t in pl.trees:
        back = t.root == "node.in"                           # это дерево растёт навстречу воде: от узла учёта к вводам
        for n in t.nodes:
            if n.up < 0:
                continue
            q, qf = (piping.flow_of(pl, n, on) / (n_in if back else 1) for on in (fire, True))          # два ввода открыты оба: вода делится поровну
            a, b = t.nodes[n.up].p, n.p
            names = list(dict.fromkeys(pl.links[k].name for k in sorted(n.links)))
            add(*((b, a) if back else (a, b)), t.sysm, piping.dn_of(pl, n), q, qf, "; ".join(names))
    for u in pl.units:
        if u.placed:
            for s in u.streams:
                sysm = next((ln.sysm for ln in pl.links if ln.a == u.key + ".out"), "В0")
                add(u.world(s.a), u.world(s.b), sysm if s.out else "В0" if sysm != "Т4" else sysm, s.dn, s.qf if fire else s.q, s.qf, u.name, u.key)
    return out


__all__ = ["Run", "runs"]
