"""Ночной режим насосов с баком, резервуар перед насосами и диафрагмы у пожарных кранов."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from math import ceil, sqrt
from typing import Any

from . import hydraulics as HY
from .units import M3H, G, fmt

ATM = 10.33                                                  # м вод. ст.
STEP = 0.5                                                   # шаг отверстий диафрагм, мм: по номограмме прил. Б ответ округляют до 0,5


# ---------------------------------------------------------------- ночь
@dataclass
class Night:
    """Хоз.-питьевая группа с частотным приводом при наименьшем расходе."""
    q: float                       # расход зоны ночью, м³/с
    q_low: float                   # меньше этого насосу нельзя, м³/с
    q_fill: float                  # подача, когда насос наполняет бак
    ratio: float                   # обороты ночью, доля
    known: bool                    # минимум насоса взят из базы, а не принят
    way: str = "tank"              # tank | small | none
    drop: float = 0.0              # на сколько падает давление до включения, м
    spare: float = 0.0             # ночью столько высвобождается потерь в сети, м
    out: float = 0.0               # напор на выходе, м: при нём насос отключается
    starts: float = 8.0
    w: float = 0.0                 # запас воды между включениями, м³
    v: float = 0.0                 # объём бака, м³

    @property
    def bad(self) -> bool:
        return self.q < self.q_low

    @property
    def on(self) -> float:
        return self.out - self.drop

    def cycle(self, v: float) -> tuple[float, float]:
        """(стоит, качает), минут — с баком v."""
        w = v * (1 - (self.on + ATM) / (self.out + ATM)) / self.b
        return (w / self.q / 60 if self.q > 0 else 0.0), w / max(self.q_fill - self.q, 1e-9) / 60

    b: float = 1.2


def tank(n: Night) -> None:
    """W = q·(1 − q/q_н)/n, V = W·B/(1 − A): СП 30.13330.2020, п. 14.8 и 14.16, для ночного расхода."""
    n.w = max(n.q * (1 - n.q / n.q_fill), 0.0) / (n.starts / 3600)
    a = (n.on + ATM) / (n.out + ATM)
    n.v = n.w * n.b / (1 - a) if a < 1 else 0.0


# ---------------------------------------------------------------- резервуар
@dataclass
class Tank:
    """Приёмный резервуар: регулирующий и пожарный объёмы, размеры."""
    q_t: float                     # средний часовой, м³/с
    q_hr: float
    fill: float                    # сколько даёт сеть
    phi: float = 0.0
    w: float = 0.0                 # регулирующий, м³
    fire: float = 0.0              # пожарный запас, м³
    v: float = 0.0
    n: int = 2
    level: float = 1.6
    width: float = 2.0
    length: float = 0.0
    hours: float = 0.0             # за сколько часов вода обновляется
    enough: bool = True            # сеть успевает наполнять

    @property
    def one(self) -> float:
        return self.v / self.n

    @property
    def height(self) -> float:
        return self.level + 0.3    # от воды до верха — место под поплавковый клапан и перелив

    @property
    def text(self) -> str:
        return f"{self.n} × {fmt(self.one, 1)} м³, каждый {fmt(self.length, 1)} × {fmt(self.width, 1)} × {fmt(self.height, 1)} м"


def phi(k: float, kmax: float) -> float:
    """Относительный регулирующий объём при равномерной подаче: СП 30.13330.2020, п. 14.9. Сверено с прил. Д: K = 2; 2,5; 3."""
    if k >= kmax or kmax <= 1:
        return 0.0
    return 1 - k + (kmax - 1) * (k / kmax) ** (kmax / (kmax - 1))


def reservoir(t: Tank, fire: float, starts: float, b: float) -> Tank:
    """fire — пожарный запас, м³. Сеть слабее среднего расхода — резервуар не наполнится, объём считается как при среднем."""
    kmax, k = t.q_hr / t.q_t if t.q_t else 1.0, t.fill / t.q_t if t.q_t else 1.0
    t.enough = k >= 1 - 1e-9
    k = max(k, 1.0)
    t.phi = phi(k, kmax)
    t.w = t.phi * t.q_t * 86400 if k < kmax else t.fill * 3600 / (4 * starts)
    t.fire = fire
    t.v = b * t.w + fire
    t.length = ceil(t.one / t.level / t.width * 10 - 1e-9) / 10
    t.hours = t.v / (t.q_t * 3600) if t.q_t else 0.0
    return t


# ---------------------------------------------------------------- диафрагмы
@dataclass
class Disk:
    """Одно отверстие на несколько этажей подряд."""
    code: str
    floors: list[int]
    d: float                       # отверстие, мм
    dh: float                      # гасит, м
    n: int = 0                     # сколько штук
    left: tuple[float, float] = field(default=(0.0, 0.0))      # напор у кранов группы после диафрагмы


def disk_loss(d: float, bore: float, q: float) -> float:
    """Потери в диафрагме с острой кромкой, м. Сверено с номограммой прил. Б СП 10.13130.2020: DN 50, 2,7 л/с, 40 м — 14 мм; DN 65, 5 л/с, 30 м — 20 мм."""
    f = (d / bore) ** 2
    z = (1 - f + 0.707 * sqrt(1 - f)) ** 2 / (f * f)
    return z * HY.velocity(q, bore / 1000) ** 2 / (2 * G)


def disk_hole(dh: float, bore: float, q: float) -> float:
    """Наименьшее отверстие, которое гасит не больше dh: иначе струе не хватит напора."""
    d = 5.0
    while disk_loss(d, bore, q) > dh + 1e-9 and d < bore - STEP:
        d += STEP
    return d


def disks(rows: list[dict[str, Any]], need: float, lim: float, bore: float, q: float, per: int, count: Callable[[int], int]) -> list[Disk]:
    """Этажи с избытком — группами снизу вверх. Отверстие считается по верхнему этажу группы; если нижнему всё ещё много, группа делится."""
    out: list[Disk] = []
    over = [a for a in rows if a["over"]]
    i = 0
    while i < len(over):
        for k in range(min(per, len(over) - i), 0, -1):
            g = over[i:i + k]
            if any(a["code"] != g[0]["code"] for a in g):
                continue
            hole = disk_hole(g[-1]["h"] - need, bore, q)
            dh = disk_loss(hole, bore, q)
            if g[0]["h"] - dh <= lim + 1e-6 or k == 1:
                break
        for a in g:
            a["hole"], a["after"] = hole, a["h"] - dh
        out.append(Disk(g[0]["code"], [a["floor"] for a in g], hole, dh, count(len(g)), (g[-1]["after"], g[0]["after"])))
        i += len(g)
    return join(out)


def join(ds: list[Disk]) -> list[Disk]:
    """Соседние группы с одинаковым отверстием — одна строка, пока в ней не больше четырёх этажей (СП 10.13130.2020, п. 7.5)."""
    out: list[Disk] = []
    for a in ds:
        b = out[-1] if out else None
        if b and b.code == a.code and b.d == a.d and len(b.floors) + len(a.floors) <= 4:
            b.floors, b.n, b.left = b.floors + a.floors, b.n + a.n, (a.left[0], b.left[1])
        else:
            out.append(a)
    return out


__all__ = ["M3H", "Disk", "Night", "Tank", "disk_hole", "disk_loss", "disks", "phi", "reservoir", "tank"]
