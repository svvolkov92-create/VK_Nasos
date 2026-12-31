"""Электродвигатели насосов: что дал изготовитель, а чего нет — по типовым данным двигателей того же класса, с пометкой «≈»."""
from __future__ import annotations

from dataclasses import dataclass, field
from math import sqrt
from typing import Any

from .units import fmt

# (кВт: обороты, cos φ, Iп/Iн) — каталог двигателей YE3, 380 В, 50 Гц; 0,37 и 0,55 кВт — cos φ по токам насосов «Ридан» RMV
TWO = {.37: (2850, .80, 7.0), .55: (2850, .80, 7.0), .75: (2855, .82, 7.0), 1.1: (2855, .83, 7.3), 1.5: (2880, .84, 7.6), 2.2: (2880, .85, 7.6), 3: (2890, .87, 7.8), 4: (2905, .88, 8.3), 5.5: (2920, .88, 8.3), 7.5: (2915, .88, 7.9),
       11: (2940, .89, 8.1), 15: (2940, .89, 8.1), 18.5: (2940, .89, 8.2), 22: (2950, .89, 8.2), 30: (2950, .89, 7.6), 37: (2950, .89, 7.6), 45: (2965, .90, 7.7)}
FOUR = {.55: (1420, .75, 6.5), .75: (1420, .75, 6.6), 1.1: (1425, .76, 6.8), 1.5: (1425, .77, 7.0), 2.2: (1440, .81, 7.6), 3: (1440, .82, 7.6), 4: (1455, .82, 7.8), 5.5: (1460, .83, 7.9), 7.5: (1455, .84, 7.5), 11: (1465, .85, 7.7),
        15: (1465, .86, 7.8), 18.5: (1470, .86, 7.8), 22: (1470, .86, 7.8), 30: (1475, .86, 7.3), 37: (1480, .86, 7.4), 45: (1480, .86, 7.4)}
# КПД, %: МЭК 60034-30-1, 50 Гц — (IE2, IE3) для 2 и 4 полюсов
EFF = {.37: (69.5, 73.8, 72.7, 77.3), .55: (74.1, 77.8, 77.1, 80.8), .75: (77.4, 80.7, 79.6, 82.5), 1.1: (79.6, 82.7, 81.4, 84.1), 1.5: (81.3, 84.2, 82.8, 85.3), 2.2: (83.2, 85.9, 84.3, 86.7), 3: (84.6, 87.1, 85.5, 87.7), 4: (85.8, 88.1, 86.6, 88.6),
       5.5: (87.0, 89.2, 87.7, 89.6), 7.5: (88.1, 90.1, 88.7, 90.4), 11: (89.4, 91.2, 89.8, 91.4), 15: (90.3, 91.9, 90.6, 92.1), 18.5: (90.9, 92.4, 91.2, 92.6), 22: (91.3, 92.7, 91.6, 93.0), 30: (92.0, 93.3, 92.3, 93.6), 37: (92.5, 93.7, 92.7, 93.9), 45: (92.9, 94.0, 93.1, 94.2)}
KEYS = ("i", "cos", "eff", "ik", "rpm")                # что можно оценить


@dataclass
class Motor:
    n: float | None                # P2, кВт
    p1: float | None = None        # из сети, кВт
    ph: int = 3
    u: float | None = None
    f: float = 50
    i: float | None = None
    cos: float | None = None
    eff: float | None = None       # %
    ik: float | None = None        # Iп/Iн
    rpm: float | None = None
    ip: str = ""
    ins: str = ""
    ie: str = ""
    starts: float | None = None
    wet: bool = False              # мокрый ротор: известна мощность из сети, а не на валу
    est: set[str] = field(default_factory=set)

    def text(self, key: str, nd: int = 1) -> str | None:
        """Число со знаком «≈», если это оценка, а не данные изготовителя."""
        v = getattr(self, key)
        return None if v is None else ("≈ " if key in self.est else "") + fmt(v, nd, True)

    @property
    def supply(self) -> str | None:
        return f"{self.ph} × {fmt(self.u, 0)} В, {fmt(self.f, 0)} Гц" if self.u else None

    @property
    def start(self) -> float | None:
        """Пусковой ток при прямом включении, А."""
        return self.i * self.ik if self.i and self.ik else None

    @property
    def body(self) -> str | None:
        return ", ".join(t for t in (self.ip, f"изоляция {self.ins}" if self.ins else "", self.ie) if t) or None


def between(n: float, tab: dict[float, Any], k: int) -> float | None:
    """Значение ряда; между ступенями — по прямой, за краями ряда — нет."""
    if n in tab:
        return tab[n][k]
    lo, hi = max((a for a in tab if a < n), default=None), min((a for a in tab if a > n), default=None)
    return None if lo is None or hi is None else tab[lo][k] + (tab[hi][k] - tab[lo][k]) * (n - lo) / (hi - lo)


def poles(rec: dict[str, Any]) -> int:
    return 4 if (rec.get("rpm") or 0) and rec["rpm"] < 2000 or not rec.get("rpm") and str(rec.get("model") or "").endswith("/4") else 2


def amps(p1: float, u: float, ph: int, cos: float) -> float:
    return p1 * 1000 / ((sqrt(3) if ph == 3 else 1) * u * cos)


def typical(rec: dict[str, Any]) -> dict[str, float]:
    """Типовые данные трёхфазного двигателя той же мощности. Класс не указан — IE2: ток выйдет с запасом."""
    n, four = rec.get("n"), poles(rec) == 4
    if not n:
        return {}
    tab = FOUR if four else TWO
    eff = between(n, EFF, (2 if four else 0) + (1 if str(rec.get("ie") or "")[:3] in ("IE3", "IE4") else 0))
    rpm, cos, ik = (between(n, tab, k) for k in range(3))
    return {k: v for k, v in (("cos", cos), ("eff", eff), ("ik", ik), ("rpm", rpm)) if v is not None}


def motor(rec: dict[str, Any]) -> Motor:
    """Данные записи базы, дополненные оценкой."""
    n, u = rec.get("n"), rec.get("u")
    ph = int(rec.get("ph") or (1 if u and u < 300 else 3))
    m = Motor(n, rec.get("p1"), ph, u, rec.get("f") or 50, *(rec.get(k) or None for k in KEYS), rec.get("ip") or "", rec.get("ins") or "", rec.get("ie") or "", rec.get("starts"), est={k for k in str(rec.get("est") or "").split() if rec.get(k)})
    m.wet = bool(m.p1 and n and m.p1 == n)
    if n and ph == 3 and not m.p1:
        t = typical(rec)
        if m.i and u and (m.eff or t.get("eff")):              # ток известен — cos φ выходит из него
            t["cos"] = min(.95, round(amps(n / (m.eff or t["eff"]) * 100, u, 3, 1.0) / m.i, 2))
        for k, v in t.items():
            if getattr(m, k) is None:
                setattr(m, k, v)
                m.est.add(k)
        if m.cos and m.eff:
            m.p1 = n / m.eff * 100
            if "eff" in m.est:
                m.est.add("p1")
            if m.i is None and u:
                m.i = amps(m.p1, u, ph, m.cos)
                m.est.add("i")
    elif m.p1 and m.i and u and not m.cos:
        c = amps(m.p1, u, ph, 1.0) / m.i
        if c < .995:                                       # круглые числа каталога дают и больше единицы — тогда cos φ неизвестен
            m.cos = round(c, 2)
            m.est.add("cos")
    return m


def settle(old: dict[str, Any], new: dict[str, Any]) -> None:
    """Число поправили руками — это больше не оценка."""
    if new.get("est"):
        new["est"] = " ".join(k for k in str(new["est"]).split() if new.get(k) == old.get(k)) or None


def short(rec: dict[str, Any]) -> str:
    """Одной строкой для карточек: «3 × 380 В, ≈ 4,7 А»."""
    m = motor(rec)
    return ", ".join(t for t in (m.supply, f"{m.text('i')} А" if m.i else None) if t)


__all__ = ["KEYS", "Motor", "motor", "settle", "short", "typical"]
