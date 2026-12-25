"""Участки труб: от тройника или аппарата до следующего. Арматура на трубе участок не делит.

Расход каждому куску даёт scheme.Builder; здесь куски собираются в участки по соединениям, а не по совпадению цифр.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .ugo import SYMS

if TYPE_CHECKING:
    from .scheme import El, Scheme, Seg

Pt = tuple[float, float]
EPS = 1e-3
STOP = {"NASOS": "насос", "NASOS_J": "жокей-насос", "SCHETCHIK": "счётчик", "REG_DAVL": "регулятор давления", "VODOPODG": "водоподготовка", "REZERVUAR": "резервуар", "UZEL_UCH": "узел учёта",
        "PRIYAMOK": "приямок", "UZEL_UPR": "узел управления", "RASHOD": "расходомер", "GOLOVKA": "головка ГМ-80"}


@dataclass
class Section:
    """Участок: куски прямых труб с одним расходом и концы словами."""
    pts: list[list[Pt]]
    sysm: str
    dn: float | None
    q: float | None
    qf: float | None
    mod: str
    note: str = ""
    ends: list[str] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)      # арматура на участке

    @property
    def flow(self) -> float | None:
        """Расход, по которому участок рассчитан."""
        return max((a for a in (self.q, self.qf) if a), default=None)


def key(p: Pt) -> tuple[int, int]:
    return round(p[0] / EPS), round(p[1] / EPS)


def inside(p: Pt, a: Pt, b: Pt) -> bool:
    """Точка p лежит внутри отрезка a–b, не на конце."""
    if abs(a[0] - b[0]) < EPS:
        return abs(p[0] - a[0]) < EPS and min(a[1], b[1]) + EPS < p[1] < max(a[1], b[1]) - EPS
    if abs(a[1] - b[1]) < EPS:
        return abs(p[1] - a[1]) < EPS and min(a[0], b[0]) + EPS < p[0] < max(a[0], b[0]) - EPS
    return False


def outlet(e: El) -> Pt:
    n = SYMS[e.block].length
    return (e.x + n, e.y) if not e.rot else (e.x, e.y + (n if e.rot > 0 else -n))


def title(e: El) -> str:
    return STOP[e.block] + (f" поз. {e.pos}" if e.pos else "")


def change(a: Seg, b: Seg) -> str:
    """Почему участок кончился там, где нет ни тройника, ни аппарата."""
    if a.dn != b.dn:
        return f"переход на DN{b.dn or 0:g}"
    if a.sysm != b.sysm:
        return f"граница с {b.sysm}"
    return "соседняя труба" if a.note != b.note else "обрыв"


def pieces(s: Scheme) -> list[tuple[Pt, Pt, Seg]]:
    """Прямые куски труб, разрезанные там, где к ним подходит другая труба."""
    raw = [(a, b, g) for g in s.segs for a, b in zip(g.pts, g.pts[1:], strict=False) if key(a) != key(b)]
    ends = {key(p): p for a, b, _ in raw for p in (a, b)}
    out = []
    for a, b, g in raw:
        cut = sorted((p for p in ends.values() if inside(p, a, b)), key=lambda p: abs(p[0] - a[0]) + abs(p[1] - a[1]))
        line = [a, *cut, b]
        out += [(p, q, g) for p, q in zip(line, line[1:], strict=False)]
    return out


def sections(s: Scheme) -> list[Section]:
    ps = pieces(s)
    at: dict[tuple[int, int], list[int]] = {}
    for i, (a, b, _) in enumerate(ps):
        for p in (a, b):
            at.setdefault(key(p), []).append(i)
    inline = [e for e in s.els if SYMS[e.block].length]
    dev: dict[tuple[int, int], El] = {}
    through: dict[tuple[int, int], tuple[int, int]] = {}
    for e in inline:
        a, b = key((e.x, e.y)), key(outlet(e))
        if e.block in STOP:
            dev[a] = dev[b] = e
        else:
            through[a], through[b] = b, a
    for a, b in ((key(p), key(q)) for p, q in s.gaps):          # разрыв на пересечении: труба та же
        through[a], through[b] = b, a
    boss = list(range(len(ps)))

    def root(i: int) -> int:
        while boss[i] != i:
            boss[i] = boss[boss[i]]
            i = boss[i]
        return i

    def same(i: int, j: int) -> bool:
        a, b = ps[i][2], ps[j][2]
        return (a.sysm, a.dn, a.q, a.qf, a.note) == (b.sysm, b.dn, b.q, b.qf, b.note)

    def join(i: int, j: int) -> None:
        if same(i, j):
            boss[root(i)] = root(j)
    for k, ids in at.items():
        if len(ids) == 2 and k not in dev:
            join(*ids)
        elif len(ids) == 1 and k in through and len(at.get(through[k], [])) == 1:
            join(ids[0], at[through[k]][0])
    out: dict[int, Section] = {}
    names: dict[int, list[str]] = {}
    for i, (a, b, g) in enumerate(ps):
        r = root(i)
        if r not in out:
            out[r] = Section([], g.sysm, g.dn, g.q, g.qf, g.mod, g.note)
            names[r] = []
        out[r].pts.append([a, b])
        for p in (a, b):
            k = key(p)
            if k in dev:
                e = dev[k]
                names[r].append(title(e))
            elif len(at[k]) > 2:
                names[r].append("тройник")
            elif len(at[k]) == 1 and k not in through:
                names[r].append("конец трубы")
            elif k in through and len(at.get(through[k], [])) > 1:
                names[r].append("тройник")
            elif through.get(k) in dev:
                names[r].append(title(dev[through[k]]))
            else:
                j = next((j for j in (at[k] if len(at[k]) == 2 else at.get(through.get(k, k), [])) if root(j) != r), None)
                if j is not None:
                    names[r].append(change(g, ps[j][2]))
    for r, sec in out.items():
        sec.ends = names[r]
    for e in inline:
        if e.block not in STOP:
            i = next((a for p in ((e.x, e.y), outlet(e)) for a in at.get(key(p), [])), None)
            if i is not None:
                out[root(i)].keys.append(e.key)
    return list(out.values())
