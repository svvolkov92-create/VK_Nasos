"""Помещение в плане и в объёме. Одна проекция без перспективы: план — вид сверху, поэтому размеры снимаются одинаково везде.

Протяжка агрегата, ввода, вывода или двери переносит их; протяжка по пустому месту сдвигает план и поворачивает объём.

Тела рисуются в картинку один раз, поверх неё каждый кадр идут только стрелки потока и подписи. Пока вид поворачивают или что-то тянут, тела
упрощённые, подробные появляются, когда движение закончилось.
"""
from __future__ import annotations

from math import cos, hypot, pi, radians, sin, sqrt
from time import monotonic
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QRegion
from PySide6.QtWidgets import QWidget

from vkcore import flow, room
from vkcore.dxf import sys_layer
from vkcore.room import P3, Opening, Plan, Solid, Thing, Unit
from vkcore.units import fmt

from . import mesh
from .mesh import Face
from .style import BLACK, WHITE, C

TONES = {"pump": "#5d88b8", "motor": "#3f6c4a", "steel": "#9aa1a8", "valve": "#7d858d", "handle": "#c4522f", "rubber": "#3a3a3c", "meter": "#c9a227", "frame": "#8b8478", "tank": "#b6493a", "panel": "#c9cdd1", "box": "#8fa7bd", "in": "#2323c8", "out": "#0f7fe0", "hanger": "#6d6a63"}
LIGHT = (-0.35, -0.55, 0.76)
SUPPORTS = ("hanger", "bracket", "stand", "clip")
SNAP = 0.05                                    # шаг перетаскивания, м
STICK = 0.12                                   # ближе этого агрегат сам встаёт к стене
VIEWS = {"iso": (-30.0, 32.0), "front": (0.0, 0.0), "side": (90.0, 0.0), "top": (0.0, 90.0)}
GAP, PACE, TICK = 34.0, 36.0, 40               # между стрелками, px; на 1 м/с — px/с; кадр, мс
SETTLE, HEAVY = 160, 45                        # через столько мс покоя вернуть подробный вид; дольше этого рисуется — при повороте упрощать


def sub(a: P3, b: P3) -> P3:
    return a[0] - b[0], a[1] - b[1], a[2] - b[2]


def dot(a: P3, b: P3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def box_faces(a: P3, b: P3, col: str, own: str) -> list[Face]:
    x0, y0, z0, x1, y1, z1 = *(min(p, q) for p, q in zip(a, b, strict=True)), *(max(p, q) for p, q in zip(a, b, strict=True))
    return [([(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)], (0, 0, 1), col, own), ([(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)], (0, -1, 0), col, own), ([(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)], (0, 1, 0), col, own),
            ([(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)], (-1, 0, 0), col, own), ([(x1, y0, z0), (x1, y1, z0), (x1, y1, z1), (x1, y0, z1)], (1, 0, 0), col, own), ([(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], (0, 0, -1), col, own)]


def gaps(s: Solid, things: list[Thing]) -> list[tuple[P3, P3]]:
    """Куски трубы между деталями, которые на неё надеты."""
    k = max(range(3), key=lambda i: abs(s.b[i] - s.a[i]))
    lo, hi = sorted((s.a[k], s.b[k]))
    cuts = sorted((t.a[k], t.a[k] + t.ln) for t in things if t.way == "xyz"[k] and t.dn and all(abs(t.a[i] - s.a[i]) < 1e-3 for i in range(3) if i != k) and t.a[k] < hi and t.a[k] + t.ln > lo and t.kind not in ("gauge", "sensor"))
    out, at = [], lo
    for a, b in [*cuts, (hi, hi)]:
        if a > at + 1e-4:
            p, q = list(s.a), list(s.a)
            p[k], q[k] = at, a
            out.append(((p[0], p[1], p[2]), (q[0], q[1], q[2])))
        at = max(at, b)
    return out


def tube(a: P3, b: P3, r: float, col: str, own: str, step: float = 0.45) -> list[Face]:
    """Цилиндр вдоль одной из осей; длинный делится, чтобы ближнее не перекрывалось дальним."""
    d = sub(b, a)
    ln = sqrt(dot(d, d))
    if ln < 1e-4 or r <= 0:
        return []
    k = max(range(3), key=lambda i: abs(d[i]))
    u, v = ([1.0 if j == (k + i) % 3 else 0.0 for j in range(3)] for i in (1, 2))
    n = 6 if r < 0.02 else 10 if r < 0.06 else 16
    ring = [(cos(2 * pi * i / n), sin(2 * pi * i / n)) for i in range(n)]
    dirs = [(u[0] * p + v[0] * q, u[1] * p + v[1] * q, u[2] * p + v[2] * q) for p, q in ring]
    m = max(1, int(ln / step + 0.5))
    out: list[Face] = []
    for s in range(m):
        p0 = (a[0] + d[0] * s / m, a[1] + d[1] * s / m, a[2] + d[2] * s / m)
        p1 = (a[0] + d[0] * (s + 1) / m, a[1] + d[1] * (s + 1) / m, a[2] + d[2] * (s + 1) / m)
        c0 = [(p0[0] + e[0] * r, p0[1] + e[1] * r, p0[2] + e[2] * r) for e in dirs]
        c1 = [(p1[0] + e[0] * r, p1[1] + e[1] * r, p1[2] + e[2] * r) for e in dirs]
        for i in range(n):
            j = (i + 1) % n
            nx = (dirs[i][0] + dirs[j][0], dirs[i][1] + dirs[j][1], dirs[i][2] + dirs[j][2])
            q = sqrt(dot(nx, nx))
            out.append(([c0[i], c0[j], c1[j], c1[i]], (nx[0] / q, nx[1] / q, nx[2] / q), col, own))
        ax = (d[0] / ln, d[1] / ln, d[2] / ln)
        if s == 0:
            out.append((c0, (-ax[0], -ax[1], -ax[2]), col, own))
        if s == m - 1:
            out.append((c1, ax, col, own))
    return out


def shadow(a: flow.Run, b: flow.Run) -> bool:
    """В плане куски лежат на одной линии и перекрываются."""
    for k in (0, 1):
        if max(abs(a.a[k] - b.a[k]), abs(a.b[k] - b.a[k]), abs(b.b[k] - b.a[k])) < 0.03:
            (p, q), (s, t) = sorted((a.a[1 - k], a.b[1 - k])), sorted((b.a[1 - k], b.b[1 - k]))
            return min(q, t) - max(p, s) > 0.1
    return False


def pipe_color(sysm: str) -> str:
    pal = BLACK if C.dark else WHITE
    return pal.get(sys_layer(sysm)[3:], pal["V0"])


class RoomView(QWidget):
    picked = Signal(str)                       # ключ агрегата или проёма; пусто — ничего
    moving = Signal()                          # на каждый шаг протяжки
    dropped = Signal(str)                      # отпустили: положение надо запомнить
    turned = Signal(str)                       # повернуть на 90°
    measured = Signal()
    refused = Signal(str)                      # сюда поставить нельзя: почему

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(320, 260)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.pl: Plan | None = None
        self.rules: room.Rules | None = None
        self.numbers: dict[str, int] = {}
        self.flat = True                       # план
        self.yaw, self.pitch = VIEWS["iso"]
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self.sel = ""
        self.hover = ""
        self.pipes = True
        self.supports = True
        self.walks = True                      # проходы и места обслуживания на полу
        self.measure = False
        self.points: list[P3] = []             # начатое измерение
        self.sizes: list[tuple[P3, P3]] = []
        self.cur: tuple[P3, bool] | None = None                 # куда сейчас попадёт точка измерения, на вершине ли она
        self.press: QPointF | None = None
        self.grab = ""
        self.start: tuple[P3, float, float] | None = None
        self.moved = False
        self.before: set[str] = set()          # пересечения до протяжки
        self.safe: tuple[Any, ...] = ()        # последнее место без новых пересечений
        self.loose = False                     # агрегаты никто не двигал: программа переставит их сама
        self.cache: dict[str, tuple[Any, list[Face]]] = {}
        self.drawn: list[tuple[QPolygonF, str, list[P3], P3]] = []      # что нарисовано, от дальнего к ближнему
        self.flow = ""                         # стрелки потока: "" — нет, norm — обычный режим, fire — при пожаре
        self.motion = True                     # бегут
        self.runs: list[flow.Run] = []
        self.paths: list[tuple[flow.Run, list[bool]]] = []              # где течёт и что из этого не загорожено
        self.shot: QPixmap | None = None       # тела одной картинкой
        self.shot_at: tuple[Any, ...] = ()     # для какого окна и темы
        self.shot_k, self.shot_o = 1.0, QPointF()
        self.fresh = False
        self.frame: QPixmap | None = None      # всё, кроме стрелок
        self.pills: list[QRectF] = []          # подписи: стрелки их не закрывают
        self.busy = ""                         # turn — вид или план меняется на ходу; slide — картинка только сдвигается и растёт
        self.cost = 0.0                        # сколько мс рисовался подробный вид
        self.tints: dict[str, QPixmap] = {}
        self.clock, self.ticked = 0.0, 0.0
        self.beat = QTimer(self, interval=TICK)
        self.beat.timeout.connect(self.tick)
        self.settle = QTimer(self, singleShot=True, interval=SETTLE)
        self.settle.timeout.connect(self.rest)

    # ---------------------------------------------------------------- кадры
    def update(self) -> None:                  # type: ignore[override]
        """Поменялся план или вид: тела нарисовать заново."""
        self.fresh = False
        self.touch()

    def touch(self) -> None:
        """Поменялось только то, что поверх тел."""
        self.frame = None
        super().update()

    def rest(self) -> None:
        self.busy = ""
        self.update()

    def stir(self, how: str) -> None:
        self.busy = how
        self.settle.start()

    def set_flow(self, mode: str, motion: bool) -> None:
        self.flow, self.motion = mode, motion
        self.update()
        self.pulse()

    def pulse(self) -> None:
        """Таймер идёт, только когда есть чему бежать и это видно."""
        on = bool(self.flow and self.motion and self.isVisible() and not self.measure and self.pl)
        if on != self.beat.isActive():
            self.ticked = monotonic()
            self.beat.start() if on else self.beat.stop()

    def tick(self) -> None:
        now = monotonic()
        self.clock += min(now - self.ticked, 0.2)
        self.ticked = now
        if any(r.q > 0 for r, _ in self.paths):
            super().update()

    def showEvent(self, e: Any) -> None:
        super().showEvent(e)
        self.pulse()

    def hideEvent(self, e: Any) -> None:
        super().hideEvent(e)
        self.pulse()

    # ---------------------------------------------------------------- проекция
    def base(self) -> tuple[P3, P3, P3]:
        """Вправо, вверх и вглубь экрана."""
        yaw, pitch = (0.0, 90.0) if self.flat else (self.yaw, self.pitch)
        cy, sy, cp, sp = cos(radians(yaw)), sin(radians(yaw)), cos(radians(pitch)), sin(radians(pitch))
        return (cy, sy, 0.0), (-sy * sp, cy * sp, cp), (-sy * cp, cy * cp, -sp)

    def prepare(self) -> None:
        pl = self.pl
        assert pl
        self.R, self.U, self.V = self.base()
        c = (pl.l / 2, pl.w / 2, 0.0 if self.flat else pl.h / 2)
        ps = [sub((x, y, z), c) for x in (0, pl.l) for y in (0, pl.w) for z in (0, pl.h)]
        w, h = 2 * max(dot(p, self.R) for p in ps), 2 * max(dot(p, self.U) for p in ps)
        m = 66 if self.flat else 46
        if self.flat:                                         # полотно двери открывается наружу
            w, h = w + (1.7 * pl.door.w if pl.door.wall in "EW" else 0), h + (1.7 * pl.door.w if pl.door.wall in "SN" else 0)
        self.k = max(min((self.width() - 2 * m) / max(w, 0.1), (self.height() - 2 * m) / max(h, 0.1)), 8.0) * self.zoom
        self.c = c
        self.o = QPointF(self.width() / 2, self.height() / 2) + self.pan

    def scr(self, p: P3) -> QPointF:
        q = (p[0] - self.c[0], p[1] - self.c[1], p[2] - self.c[2])
        return QPointF(self.o.x() + self.k * dot(q, self.R), self.o.y() - self.k * dot(q, self.U))

    def ground(self, pos: QPointF, z: float = 0.0) -> P3:
        """Точка под курсором на высоте z."""
        a, b = (pos.x() - self.o.x()) / self.k, -(pos.y() - self.o.y()) / self.k
        ux, uy, uz = self.U
        s = hypot(ux, uy)
        t = (b - (z - self.c[2]) * uz) / s if s > 0.05 else 0.0
        fx, fy = (ux / s, uy / s) if s > 0.05 else (0.0, 0.0)
        return self.c[0] + a * self.R[0] + t * fx, self.c[1] + a * self.R[1] + t * fy, z

    # ---------------------------------------------------------------- данные
    def show_plan(self, pl: Plan | None, rules: room.Rules | None) -> None:
        self.pl, self.rules = pl, rules
        self.numbers = {u.key: i for i, u in enumerate(pl.units, 1)} if pl else {}
        if pl and self.sel and not (pl.unit(self.sel) or pl.opening(self.sel)):
            self.sel = ""
        self.update()
        self.pulse()

    def set_flat(self, on: bool) -> None:
        self.flat = on
        self.whole()

    def look(self, name: str) -> None:
        self.yaw, self.pitch = VIEWS[name]
        self.whole()

    def whole(self) -> None:
        self.zoom, self.pan = 1.0, QPointF(0, 0)
        self.update()

    def clear_sizes(self) -> None:
        self.sizes.clear()
        self.points.clear()
        self.measured.emit()
        self.touch()

    def set_measure(self, on: bool) -> None:
        self.measure = on
        self.points.clear()
        self.cur = None
        self.setCursor(Qt.CursorShape.CrossCursor if on else Qt.CursorShape.ArrowCursor)
        self.touch()
        self.pulse()

    # ---------------------------------------------------------------- тела
    def unit_faces(self, u: Unit, fine: bool) -> list[Face]:
        sign = (C.dark, fine, u.x, u.y, u.rot, u.flip, u.l, u.b, u.h, len(u.solids), id(u.solids))
        got = self.cache.get(u.key)
        if got and got[0] == sign:
            return got[1]
        fs: list[Face] = []
        sysm = next((ln.sysm for ln in self.pl.links if ln.a == u.key + ".out"), "В1") if self.pl else "В1"
        for s in u.solids:
            if fine and s.tone in ("in", "out") and s.r:
                for a, b in gaps(s, u.things):               # труба внутри арматуры не видна
                    fs += tube(u.world(a), u.world(b), s.r, pipe_color("В0" if s.tone == "in" else sysm), u.key, 0.15)
            elif not (fine and s.rough):
                fs += self.solid(s, u, sysm)
        for t in u.things if fine else []:
            fs += mesh.faces(t, u.world, u.key)
        self.cache[u.key] = sign, fs
        return fs

    def solid(self, s: Solid, u: Unit, sysm: str) -> list[Face]:
        a, b = u.world(s.a), u.world(s.b)
        col = pipe_color("В0" if s.tone == "in" else sysm) if s.tone in ("in", "out") else TONES[s.tone]
        return tube(a, b, s.r, col, u.key) if s.r else box_faces(a, b, col, u.key)

    def hue(self, p: P3) -> str:
        """Фитинг — в цвет своей трубы, чуть светлее."""
        sysm = next((t.sysm for t in self.pl.trees if any(n.p == p for n in t.nodes)), "В0") if self.pl else "В0"
        c = QColor(pipe_color(sysm))
        return QColor(*(int(v + (255 - v) * 0.2) for v in (c.red(), c.green(), c.blue()))).name()

    def pipe_faces(self) -> list[Face]:
        """Трубы и фитинги подробно: прямые куски подрезаны под гнутые отводы."""
        pl = self.pl
        assert pl
        out: list[Face] = []
        cut: dict[tuple[P3, tuple[int, int, int]], float] = {}
        for i, d in enumerate(pl.parts):
            if d.kind in SUPPORTS:
                continue
            arms = [(room.piping.way(p, q), max(abs(a - b) for a, b in zip(p, q, strict=True)), r / 1.22) for p, q, r, _ in d.solids]
            p = d.solids[0][0] if d.solids else (0.0, 0.0, 0.0)
            ends = {room.piping.way(r.a, r.b) if r.a == p else room.piping.way(r.b, r.a) for r in self.runs if not r.own and p in (r.a, r.b)}
            if d.kind == "elbow" and len(arms) == 2 and all(w in ends for w, _, _ in arms):
                k = max(a[1] for a in arms)
                out += mesh.elbow(p, arms[0][0], arms[1][0], k, max(a[2] for a in arms), self.hue(p), f"m:{i}")
                for w, _, _ in arms:
                    cut[p, w] = k
            else:
                out += mesh.joint(d.solids, self.hue(p), f"m:{i}")
        for i, r in enumerate(self.runs):
            if r.own:
                continue
            w = room.piping.way(r.a, r.b)
            ka, kb = cut.get((r.a, w), 0.0), cut.get((r.b, (-w[0], -w[1], -w[2])), 0.0)
            if ka + kb < sum(abs(p - q) for p, q in zip(r.a, r.b, strict=True)):
                a, b = (tuple(p[j] + s * w[j] * k for j in range(3)) for p, s, k in ((r.a, 1, ka), (r.b, -1, kb)))
                out += tube(a, b, max(r.r, 0.012), pipe_color(r.sysm), f"r:{i}")       # type: ignore[arg-type]
        return out

    def faces(self, fine: bool = False) -> list[Face]:
        pl = self.pl
        assert pl
        out: list[Face] = []
        for u in pl.units:
            if u.placed:
                out += self.unit_faces(u, fine)
        if fine and self.pipes and not self.flat:
            out += self.pipe_faces()
        elif self.pipes and not self.flat:
            for r in pl.routes:
                col, rr = pipe_color(r.sysm), max(r.dn / 2000 + 0.004, 0.018)
                for p, q in zip(r.pts, r.pts[1:], strict=False):
                    out += tube(p, q, rr, col, "")
        for i, d in enumerate(pl.parts):
            if self.flat or not (self.supports if d.kind in SUPPORTS else self.pipes and not fine):
                continue
            for p, q, r, tone in d.solids:
                out += tube(p, q, r, TONES[tone] if tone in TONES else self.hue(p), f"m:{i}")
        for o in pl.openings:
            a, b = pl.point(o, -0.25), pl.point(o, 0.06)
            out += tube(a, b, max(o.dn / 2000 + 0.025, 0.05), pipe_color(o.sysm), o.key)
        return out

    # ---------------------------------------------------------------- рисование
    def paintEvent(self, _: Any) -> None:
        q = QPainter(self)
        q.fillRect(self.rect(), QColor(C.DESK))
        if not self.pl:
            q.setPen(QColor(C.MUT))
            q.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "План появится вместе со схемой")
            return
        q.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.frame is None or self.shot_at != self.now():
            self.prepare()
            pm = self.blank()
            p = QPainter(pm)
            p.setFont(self.font())
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.fillRect(self.rect(), QColor(C.DESK))
            self.paint_still(p)
            p.end()
            self.frame = pm
        q.drawPixmap(0, 0, self.frame)
        self.paint_flow(q)
        q.end()

    def now(self) -> tuple[Any, ...]:
        return self.width(), self.height(), self.devicePixelRatioF(), C.key

    def blank(self) -> QPixmap:
        pm = QPixmap(int(self.width() * self.devicePixelRatioF()), int(self.height() * self.devicePixelRatioF()))
        pm.setDevicePixelRatio(self.devicePixelRatioF())
        pm.fill(Qt.GlobalColor.transparent)
        return pm

    def paint_still(self, q: QPainter) -> None:
        """Всё, что не бежит."""
        self.pills = []
        self.paint_room(q)
        self.paint_shot(q)
        for key in dict.fromkeys((self.sel, self.hover)):
            self.paint_tint(q, key)
        if self.flat:
            self.paint_outline(q)
        self.paint_marks(q)
        self.paint_sizes(q)

    def paint_shot(self, q: QPainter) -> None:
        """Тела: готовой картинкой, если план и вид прежние."""
        at = self.now()
        if self.busy == "slide" and self.shot and self.shot_at == at:         # сдвиг и масштаб: та же картинка, резкость вернётся на остановке
            f = self.k / self.shot_k
            o = self.o - self.shot_o * f
            q.drawPixmap(QRectF(o.x(), o.y(), at[0] * f, at[1] * f), self.shot, QRectF(self.shot.rect()))
            return
        if not self.fresh or self.shot_at != at or not self.shot:
            fine = self.busy != "turn" or self.cost < HEAVY
            t0 = monotonic()
            pm = self.blank()
            assert self.pl
            self.runs = flow.runs(self.pl, self.flow == "fire") if fine else []
            p = QPainter(pm)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self.paint_bodies(p, fine)
            p.end()
            self.shot, self.shot_at, self.shot_k, self.shot_o, self.fresh = pm, at, self.k, self.o, True
            self.tints.clear()
            self.paths = self.seen() if self.flow and self.pipes and fine else []
            if fine:
                self.cost = (monotonic() - t0) * 1000
        q.drawPixmap(0, 0, self.shot)

    def paint_tint(self, q: QPainter, key: str) -> None:
        """Выбранное и то, что под курсором, подкрашены поверх картинки."""
        if not key or self.busy == "slide" or not self.shot:
            return
        pm = self.tints.get(key)
        if pm is None:
            pm = self.blank()
            p = QPainter(pm)
            c = QColor(C.ACC)
            p.setPen(QPen(c, 0.6))
            p.setBrush(c)
            for pg, own, _, _ in self.drawn:
                if own == key:
                    p.drawPolygon(pg)
            p.end()
            self.tints[key] = pm
        q.setOpacity((0.22 if self.flat else 0.42) if key == self.sel else 0.22)
        q.drawPixmap(0, 0, pm)
        q.setOpacity(1.0)

    # ---------------------------------------------------------------- поток
    def seen(self) -> list[tuple[flow.Run, list[bool]]]:
        """Куски труб и какие их места видны. В объёме ближние тела закрывают дальние стрелки; свой агрегат стрелок не прячет."""
        wet = [(r, ln) for r in self.runs if (ln := hypot(*self.lay(r))) > 9]
        if self.flat:                                        # в плане трубы лежат друг над другом: стрелки стоячей воды уступают текущей и верхней
            return [(r, [True]) for r, _ in wet if r.q > 0 or not any(o is not r and shadow(o, r) and (o.q > 0 or o.a[2] > r.a[2] + 0.01) for o, _ in wet)]
        im = QImage(self.width(), self.height(), QImage.Format.Format_RGB32)      # в каждой точке — номер ближней грани
        im.fill(0)
        p = QPainter(im)
        p.setPen(Qt.PenStyle.NoPen)
        for i, (pg, _, _, _) in enumerate(self.drawn, 1):
            p.setBrush(QColor.fromRgb(i))
            p.drawPolygon(pg)
        p.end()
        out = []
        for r, ln in wet:
            n = max(int(ln / 6), 1)
            vis = []
            for j in range(n):
                t = (j + 0.5) / n
                c = (r.a[0] + (r.b[0] - r.a[0]) * t, r.a[1] + (r.b[1] - r.a[1]) * t, r.a[2] + (r.b[2] - r.a[2]) * t)
                s = self.scr(c)
                x, y = int(s.x()), int(s.y())
                i = (im.pixel(x, y) & 0xFFFFFF) if 0 <= x < im.width() and 0 <= y < im.height() else 0
                if i:
                    _, own, ps, nn = self.drawn[i - 1]
                    vis.append(own == r.own != "" or dot(sub(self.hit(s, ps[0], nn), c), self.V) > -r.r - 0.05)
                else:
                    vis.append(True)
            out.append((r, vis))
        return out

    def then(self, pos: QPointF) -> QPointF:
        """Та же точка на готовой картинке: пока вид едет, она отстаёт."""
        return (pos - self.o) * (self.shot_k / self.k) + self.shot_o

    def lay(self, r: flow.Run) -> tuple[float, float]:
        a, b = self.scr(r.a), self.scr(r.b)
        return b.x() - a.x(), b.y() - a.y()

    def paint_flow(self, q: QPainter) -> None:
        """Белые стрелки — по ходу воды: чем больше скорость, тем быстрее бегут. Жёлтые стоят: воды сейчас нет, показано, куда она пойдёт."""
        if not self.paths:
            return
        clear = QRegion(self.rect())
        for b in self.pills:
            clear -= QRegion(b.toAlignedRect())
        q.setClipRegion(clear)
        q.setBrush(Qt.BrushStyle.NoBrush)
        for wet, pens in ((False, (("#5a3d00", 3.6), ("#ffd667", 1.7))), (True, (("#0b2a6b", 4.4), ("#ffffff", 2.0)))):
            path = self.arrows([(r, vis) for r, vis in self.paths if (r.q > 0) == wet], wet and self.motion)
            for col, w in pens:
                q.setPen(QPen(QColor(col), w, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                q.drawPath(path)

    def arrows(self, paths: list[tuple[flow.Run, list[bool]]], run: bool) -> QPainterPath:
        path = QPainterPath()
        for r, vis in paths:
            a = self.scr(r.a)
            dx, dy = self.lay(r)
            ln = hypot(dx, dy)
            if ln < 6:
                continue
            dx, dy = dx / ln, dy / ln
            f = max(ln / (self.k * sqrt(dot(sub(r.b, r.a), sub(r.b, r.a)))), 0.4)          # труба, уходящая вглубь, на экране короче
            gap = GAP * f
            h = min(max(r.r * self.k * 0.9, 3.6), 8.0)
            s = ((self.clock * min(max(r.v * PACE, 8.0), 150.0) * f if r.q > 0 else 0.0) + gap / 2) % gap
            if ln < gap and not run:
                s = ln / 2
            while s < ln:
                if h * 0.5 < s < ln - h * 0.5 and vis[min(int(s / ln * len(vis)), len(vis) - 1)]:
                    x, y = a.x() + dx * s, a.y() + dy * s
                    bx, by = x - dx * h * 0.55, y - dy * h * 0.55
                    path.moveTo(bx - dy * h, by + dx * h)
                    path.lineTo(x + dx * h * 0.55, y + dy * h * 0.55)
                    path.lineTo(bx + dy * h, by - dx * h)
                s += gap
        return path

    def poly(self, ps: list[P3]) -> QPolygonF:
        return QPolygonF([self.scr(p) for p in ps])

    def paint_room(self, q: QPainter) -> None:
        pl = self.pl
        assert pl
        floor = QColor("#f4f2ec" if not C.dark else "#2b2a28")
        line = QColor("#d8d4ca" if not C.dark else "#3a3835")
        q.setPen(QPen(line, 1))
        q.setBrush(floor)
        q.drawPolygon(self.poly([(0, 0, 0), (pl.l, 0, 0), (pl.l, pl.w, 0), (0, pl.w, 0)]))
        if self.walks and pl.walk:                            # зелёное — куда можно дойти от двери проходом нормальной ширины
            q.setRenderHint(QPainter.RenderHint.Antialiasing, False)
            q.setPen(Qt.PenStyle.NoPen)
            q.setBrush(QColor("#dff0dd" if not C.dark else "#2a3a2c"))
            for x0, y0, x1, y1 in pl.walk.rows:
                q.drawPolygon(self.poly([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)]))
            q.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            for z in pl.walk.zones:                           # место перед агрегатом, откуда его обслуживают
                x0, y0, x1, y1 = z.rect
                col = QColor(C.OK if z.ok else C.ERR)
                q.setPen(QPen(col, 1.1 if z.ok else 1.8, Qt.PenStyle.DashLine))
                col.setAlpha(0 if z.ok else 46)
                q.setBrush(col)
                q.drawPolygon(self.poly([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)]))
            q.setPen(QPen(line, 1))
        for i in range(1, int(pl.l + 0.99)):
            q.drawLine(self.scr((i, 0, 0)), self.scr((i, pl.w, 0)))
        for i in range(1, int(pl.w + 0.99)):
            q.drawLine(self.scr((0, i, 0)), self.scr((pl.l, i, 0)))
        if pl.pit and pl.pit.placed:
            x0, y0, x1, y1 = pl.pit.rect
            sel = self.sel == "pit"
            q.setPen(QPen(QColor(C.ACC if sel else "#8b8478"), 2 if sel else 1.2))
            q.setBrush(QBrush(QColor("#b9b2a4" if not C.dark else "#57534c"), Qt.BrushStyle.BDiagPattern))
            q.drawPolygon(self.poly([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)]))
        d, wall = pl.door, QColor("#8f897c" if not C.dark else "#8b867c")
        hot = "door" in (self.sel, self.hover)
        t = 0.2
        ends = {"S": ((0, 0), (pl.l, 0), (0, -1)), "N": ((0, pl.w), (pl.l, pl.w), (0, 1)), "W": ((0, 0), (0, pl.w), (-1, 0)), "E": ((pl.l, 0), (pl.l, pl.w), (1, 0))}
        for k, (a, b, n) in ends.items():
            ln = pl.side(k)
            ax = ((b[0] - a[0]) / ln, (b[1] - a[1]) / ln)

            def at(s: float, out: float, z: float, a: Any = a, ax: Any = ax, n: Any = n) -> P3:
                return a[0] + ax[0] * s + n[0] * out, a[1] + ax[1] * s + n[1] * out, z
            spans = [(-t, d.at), (d.at + d.w, ln + t)] if d.wall == k else [(-t, ln + t)]
            if self.flat:
                q.setPen(QPen(wall, 1))
                q.setBrush(QBrush(wall, Qt.BrushStyle.BDiagPattern))
                for s0, s1 in spans:
                    q.drawPolygon(self.poly([at(s0, 0, 0), at(s1, 0, 0), at(s1, t, 0), at(s0, t, 0)]))
                if d.wall == k:
                    q.setPen(QPen(QColor(C.ACC if hot else "#8f897c"), 2 if hot else 1.3))
                    q.setBrush(Qt.BrushStyle.NoBrush)
                    q.drawPolyline(QPolygonF([self.scr(at(d.at + d.w * (1 - cos(g * pi / 24)), t + d.w * sin(g * pi / 24), 0)) for g in range(13)]))
                    q.drawLine(self.scr(at(d.at + d.w, t, 0)), self.scr(at(d.at + d.w, t + d.w, 0)))
            elif dot((float(-n[0]), float(-n[1]), 0.0), self.V) < -0.02:             # дальние стены: видны изнутри
                q.setPen(QPen(wall, 1))
                q.setBrush(QColor("#e9e5db" if k in "SN" else "#e1dccf") if not C.dark else QColor("#353330" if k in "SN" else "#2f2d2b"))
                q.drawPolygon(self.poly([at(0, 0, 0), at(ln, 0, 0), at(ln, 0, pl.h), at(0, 0, pl.h)]))
                if d.wall == k:
                    q.setBrush(QColor(C.ACC_BG if hot else "#c9b79c" if not C.dark else "#574a3a"))
                    q.drawPolygon(self.poly([at(d.at, 0, 0), at(d.at + d.w, 0, 0), at(d.at + d.w, 0, d.h), at(d.at, 0, d.h)]))
            else:
                q.setPen(QPen(wall, 1.4))
                q.drawLine(self.scr(at(0, 0, 0)), self.scr(at(ln, 0, 0)))
                if d.wall == k:
                    q.setPen(QPen(QColor(C.ACC if hot else "#a08a68"), 1.6, Qt.PenStyle.DashLine))
                    q.setBrush(Qt.BrushStyle.NoBrush)
                    q.drawPolygon(self.poly([at(d.at, 0, 0), at(d.at + d.w, 0, 0), at(d.at + d.w, 0, d.h), at(d.at, 0, d.h)]))

    def bad(self) -> set[str]:
        return {k for a in self.pl.problems if a.level != "tip" for k in a.keys} if self.pl else set()

    def paint_bodies(self, q: QPainter, fine: bool = True) -> None:
        bad = self.bad()
        (vx, vy, vz), k, (cx, cy, cz) = self.V, self.k, self.c          # на кадр приходится до десяти тысяч граней: проекция развёрнута в строку
        rx, ry = self.R[0] * k, self.R[1] * k
        ux, uy, uz = (v * k for v in self.U)
        ox, oy = self.o.x() - rx * cx - ry * cy, self.o.y() + ux * cx + uy * cy + uz * cz
        see = []
        for ps, n, col, own in self.faces(fine):
            if n[0] * vx + n[1] * vy + n[2] * vz < -0.001:
                p, r = ps[0], ps[len(ps) // 2]                            # противоположные вершины: середина грани — между ними
                see.append(((p[0] + r[0]) * vx + (p[1] + r[1]) * vy + (p[2] + r[2]) * vz, ps, n, col, own))
        see.sort(key=lambda a: -a[0])
        self.drawn = []
        hues: dict[tuple[str, int, bool], tuple[QBrush, QPen]] = {}
        for _, ps, n, col, own in see:
            sh = int(8 * max(0.0, dot(n, LIGHT)) + 0.5)
            mark = own in bad
            got = hues.get((col, sh, mark))
            if got is None:
                c = QColor(col)
                f = 0.66 + 0.42 * sh / 8
                c = QColor(*(min(255, int(v * f)) for v in (c.red(), c.green(), c.blue())))
                if mark:
                    t, w = QColor(C.ERR), 0.38
                    c = QColor(int(c.red() * (1 - w) + t.red() * w), int(c.green() * (1 - w) + t.green() * w), int(c.blue() * (1 - w) + t.blue() * w))
                got = hues[col, sh, mark] = QBrush(c), QPen(c.darker(108), 0.6)
            q.setBrush(got[0])
            q.setPen(got[1])
            pg = QPolygonF([QPointF(ox + x * rx + y * ry, oy - x * ux - y * uy - z * uz) for x, y, z in ps])
            q.drawPolygon(pg)
            self.drawn.append((pg, own, ps, n))

    def paint_outline(self, q: QPainter) -> None:
        """В плане — ещё и габарит агрегата, по нему считаются проходы, и трубы линиями: сплошные — внизу, штрихом — под потолком."""
        assert self.pl
        for r in self.pl.routes if self.pipes else []:
            for a, b in zip(r.pts, r.pts[1:], strict=False):
                if abs(a[2] - b[2]) < 0.01:
                    q.setPen(QPen(QColor(pipe_color(r.sysm)), 2.2, Qt.PenStyle.DashLine if a[2] > 1.7 else Qt.PenStyle.SolidLine))
                    q.drawLine(self.scr(a), self.scr(b))
        bad = self.bad()
        q.setPen(QPen(QColor(C.MUT), 1.2))
        q.setBrush(QColor(C.SF))
        for d in self.pl.parts if self.supports else []:      # опоры и подвесы: треугольник на трубе
            if d.kind in SUPPORTS:
                p, r = d.solids[0][0], d.solids[0][1]
                c = self.scr(((p[0] + r[0]) / 2, (p[1] + r[1]) / 2, 0.0))
                q.drawPolygon(QPolygonF([c + QPointF(0, -4), c + QPointF(4, 3.5), c + QPointF(-4, 3.5)]))
        for u in self.pl.units:
            if not u.placed:
                continue
            x0, y0, x1, y1 = u.rect
            on = u.key in (self.sel, self.hover)
            q.setPen(QPen(QColor(C.ACC if on else C.ERR if u.key in bad else "#57534c" if not C.dark else "#b5b0a6"), 2 if on or u.key in bad else 1.1))
            q.setBrush(Qt.BrushStyle.NoBrush)
            q.drawPolygon(self.poly([(x0, y0, 0), (x1, y0, 0), (x1, y1, 0), (x0, y1, 0)]))

    def pill(self, q: QPainter, at: QPointF, text: str, back: str, ink: str, bold: bool = False, px: int = 12) -> QRectF:
        f = QFont(self.font())
        f.setPixelSize(px)
        f.setBold(bold)
        q.setFont(f)
        w = q.fontMetrics().horizontalAdvance(text) + 10
        h = q.fontMetrics().height() + 2
        r = QRectF(at.x() - w / 2, at.y() - h / 2, w, h)
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QColor(back))
        q.drawRoundedRect(r, 4, 4)
        self.pills.append(r)
        q.setPen(QColor(ink))
        q.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
        return r

    def paint_marks(self, q: QPainter) -> None:
        pl = self.pl
        assert pl
        for u in pl.units:
            if u.placed:
                x0, y0, x1, y1 = u.rect
                p = self.scr(((x0 + x1) / 2, (y0 + y1) / 2, 0.0 if self.flat else u.z + u.h + 0.12))
                self.pill(q, p, str(self.numbers.get(u.key, "")), C.ACC if u.key == self.sel else C.SF, C.ACT if u.key == self.sel else C.INK, True, 13)
        for o in pl.openings:
            p = self.scr(pl.point(o, -0.42))
            self.pill(q, p, o.sysm + (f" {o.key[2:]}" if o.key in ("in1", "in2") and pl.opening("in2") else ""), C.ACC if o.key == self.sel else C.SF, C.ACT if o.key == self.sel else pipe_color(o.sysm) if not C.dark else C.INK, False, 11)
        for a in pl.problems:
            if a.line and a.level == "norm":
                (ax, ay), (bx, by) = a.line
                q.setPen(QPen(QColor(C.ERR), 2, Qt.PenStyle.DashLine))
                q.drawLine(self.scr((ax, ay, 0.02)), self.scr((bx, by, 0.02)))
        for a in pl.problems:                                 # крест там, где тела пересеклись
            if a.p:
                p = self.scr((a.p[0], a.p[1], 0.0) if self.flat else a.p)
                for w in (5, 2.4):
                    q.setPen(QPen(QColor("#ffffff" if w == 5 else C.ERR), w))
                    q.drawEllipse(p, 9, 9)
                    q.drawLine(p + QPointF(-4, -4), p + QPointF(4, 4))
                    q.drawLine(p + QPointF(-4, 4), p + QPointF(4, -4))
        if self.flat and not self.measure:
            self.paint_ties(q)

    def ties(self) -> list[tuple[P3, P3]]:
        """Привязки выбранного: до ближайшего препятствия в каждую сторону."""
        pl = self.pl
        assert pl
        u = pl.unit(self.sel)
        if u and u.placed:
            x0, y0, x1, y1 = u.rect
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            rs = [v.rect for v in [*pl.units, *([pl.pit] if pl.pit else [])] if v.placed and v is not u and v.kind != "pit"]
            row, col = [r for r in rs if r[1] < y1 and r[3] > y0], [r for r in rs if r[0] < x1 and r[2] > x0]
            w = max([r[2] for r in row if r[2] <= x0 + 1e-6] or [0.0])
            e = min([r[0] for r in row if r[0] >= x1 - 1e-6] or [pl.l])
            s = max([r[3] for r in col if r[3] <= y0 + 1e-6] or [0.0])
            n = min([r[1] for r in col if r[1] >= y1 - 1e-6] or [pl.w])
            return [((w, cy, 0.0), (x0, cy, 0.0)), ((x1, cy, 0.0), (e, cy, 0.0)), ((cx, s, 0.0), (cx, y0, 0.0)), ((cx, y1, 0.0), (cx, n, 0.0))]
        o = pl.opening(self.sel)
        if o:
            a, side = pl.point(o), pl.side(o.wall)
            b0, b1 = (o.at, o.at + o.w) if o.key == "door" else (o.at, o.at)

            def on(v: float) -> P3:
                return (v, a[1], 0.0) if o.wall in "SN" else (a[0], v, 0.0)
            return [(on(0.0), on(b0)), (on(b1), on(side))]
        return []

    def paint_ties(self, q: QPainter) -> None:
        for a, b in self.ties():
            v = hypot(a[0] - b[0], a[1] - b[1])
            if v > 0.005:
                self.size(q, a, b, fmt(v, 2), C.ACC_INK, thin=True)

    def size(self, q: QPainter, a: P3, b: P3, text: str, col: str, thin: bool = False) -> None:
        p, r = self.scr(a), self.scr(b)
        q.setPen(QPen(QColor(col), 1.2 if thin else 1.8))
        q.drawLine(p, r)
        q.setBrush(QColor(col))
        for t in (p, r):
            q.drawEllipse(t, 2.4, 2.4)
        self.pill(q, (p + r) / 2, text, C.SF, col, not thin, 12)

    def paint_sizes(self, q: QPainter) -> None:
        items = list(self.sizes)
        if self.points and self.cur:
            items.append((self.points[0], self.cur[0]))
        for a, b in items:
            d = sub(b, a)
            ln = hypot(d[0], d[1]) if self.flat else sqrt(dot(d, d))
            legs = [v for v in d[:2 if self.flat else 3] if abs(v) > 0.005]
            if len(legs) > 1:                             # наклонный размер: ещё и катеты
                c = (b[0], a[1], a[2])
                q.setPen(QPen(QColor(C.ACC), 1, Qt.PenStyle.DotLine))
                e = (b[0], b[1], a[2])
                for s, t in ((a, c), (c, e), (e, b)):
                    q.drawLine(self.scr(s), self.scr(t))
                more = "  (" + " · ".join(f"{n} {fmt(abs(v), 2)}" for n, v in zip("XYZ", d, strict=True) if abs(v) > 0.005 and not (self.flat and n == "Z")) + ")"
            else:
                more = ""
            self.size(q, a, b, fmt(ln, 3, True) + " м" + more, C.ACC_INK)
        if self.measure and self.cur:
            p = self.scr(self.cur[0])
            q.setPen(QPen(QColor(C.ACC), 1.6))
            q.setBrush(Qt.BrushStyle.NoBrush)
            if self.cur[1]:
                q.drawRect(QRectF(p.x() - 5, p.y() - 5, 10, 10))
            else:
                q.drawEllipse(p, 4, 4)

    # ---------------------------------------------------------------- мышь
    def at(self, pos: QPointF) -> str:
        """Что под курсором."""
        pl = self.pl
        if not pl or not hasattr(self, "k"):
            return ""
        for o in pl.openings:
            a = self.scr(pl.point(o, -0.42))
            if abs(a.x() - pos.x()) < 18 and abs(a.y() - pos.y()) < 11:
                return o.key
        old = self.then(pos)
        for pg, own, _, _ in reversed(self.drawn):
            if own and pg.containsPoint(old, Qt.FillRule.OddEvenFill):
                return own
        if self.flat:
            x, y, _ = self.ground(pos)
            for u in [*pl.units, *([pl.pit] if pl.pit else [])]:
                if u.placed and u.rect[0] <= x <= u.rect[2] and u.rect[1] <= y <= u.rect[3]:
                    return u.key
            d = pl.door
            a, b = pl.point(d), {"S": (1, 0), "N": (1, 0), "E": (0, 1), "W": (0, 1)}[d.wall]
            s, out = (x - a[0]) * b[0] + (y - a[1]) * b[1], abs((x - a[0]) * b[1]) + abs((y - a[1]) * b[0])
            if 0 <= s <= d.w and out < 0.3:
                return "door"
            for i, r in enumerate(self.runs if self.pipes else []):
                (vx, vy), c = self.lay(r), pos - self.scr(r.a)
                q = vx * vx + vy * vy
                if not r.own and q > 1:
                    t = min(max((c.x() * vx + c.y() * vy) / q, 0.0), 1.0)
                    if hypot(c.x() - t * vx, c.y() - t * vy) < 5:
                        return f"r:{i}"
        else:
            d = pl.door
            a, b = pl.point(d), {"S": (1, 0), "N": (1, 0), "E": (0, 1), "W": (0, 1)}[d.wall]
            e = (a[0] + b[0] * d.w, a[1] + b[1] * d.w)
            if self.poly([(a[0], a[1], 0), (*e, 0), (*e, d.h), (a[0], a[1], d.h)]).containsPoint(pos, Qt.FillRule.OddEvenFill):
                return "door"
            p = pl.pit
            if p and p.placed:
                x, y, _ = self.ground(pos)
                if p.rect[0] <= x <= p.rect[2] and p.rect[1] <= y <= p.rect[3]:
                    return "pit"
        return ""

    def part(self, key: str) -> str:
        """Деталь или труба под курсором: сама по себе не двигается."""
        i = int(key[2:]) if key[:2] in ("m:", "r:") else -1
        if key.startswith("r:"):
            return self.runs[i].text() if i < len(self.runs) else ""
        return self.pl.parts[i].title if self.pl and 0 <= i < len(self.pl.parts) else ""

    def snap(self, pos: QPointF) -> tuple[P3, bool]:
        """Точка измерения: вершина рядом с курсором, иначе — точка на грани под ним, в плане — на ближайшем контуре."""
        pl = self.pl
        assert pl
        pts: list[P3] = [(x, y, z) for x in (0.0, pl.l) for y in (0.0, pl.w) for z in ((0.0,) if self.flat else (0.0, pl.h))]
        d = pl.door
        a, b = pl.point(d), (1, 0) if d.wall in "SN" else (0, 1)
        for s in (0.0, d.w):
            pts += [(a[0] + b[0] * s, a[1] + b[1] * s, z) for z in ((0.0,) if self.flat else (0.0, d.h))]
        for o in pl.openings:
            p = pl.point(o)
            pts.append((p[0], p[1], 0.0) if self.flat else p)
        for u in [*pl.units, *([pl.pit] if pl.pit else [])]:
            if not u.placed:
                continue
            x0, y0, x1, y1 = u.rect
            pts += [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in ((0.0,) if self.flat else (u.z, u.z + u.h))]
            for s in u.solids:
                if s.tone in ("motor", "tank", "meter") and s.r and abs(s.a[2] - s.b[2]) > 0.05:
                    p = u.world(s.b)
                    pts.append((p[0], p[1], 0.0) if self.flat else p)
        if not self.flat:
            pts += [p for r in pl.routes for p in r.pts]
        best = min(pts, key=lambda p: (self.scr(p) - pos).manhattanLength())
        if (self.scr(best) - pos).manhattanLength() < 14:
            return best, True
        if self.flat:
            g = self.ground(pos)
            lim = 10 / self.k
            for r in [(0.0, 0.0, pl.l, pl.w), *(u.rect for u in pl.units if u.placed)]:
                if r[1] - lim <= g[1] <= r[3] + lim:
                    for x in (r[0], r[2]):
                        if abs(g[0] - x) < lim:
                            return (x, round(g[1], 2), 0.0), False
                if r[0] - lim <= g[0] <= r[2] + lim:
                    for y in (r[1], r[3]):
                        if abs(g[1] - y) < lim:
                            return (round(g[0], 2), y, 0.0), False
            return (round(g[0], 2), round(g[1], 2), 0.0), False
        old = self.then(pos)
        for pg, _, ps, n in reversed(self.drawn):
            if pg.containsPoint(old, Qt.FillRule.OddEvenFill):
                return self.hit(pos, ps[0], n), False
        for n, p0 in (((0.0, 0.0, 1.0), (0.0, 0.0, 0.0)), ((1.0, 0.0, 0.0), (0.0, 0.0, 0.0)), ((-1.0, 0.0, 0.0), (pl.l, 0.0, 0.0)), ((0.0, 1.0, 0.0), (0.0, 0.0, 0.0)), ((0.0, -1.0, 0.0), (0.0, pl.w, 0.0))):
            if dot(n, self.V) < -0.02:
                p = self.hit(pos, p0, n)
                if -0.01 <= p[0] <= pl.l + 0.01 and -0.01 <= p[1] <= pl.w + 0.01 and -0.01 <= p[2] <= pl.h + 0.01:
                    return p, False
        return best, True

    def hit(self, pos: QPointF, p0: P3, n: P3) -> P3:
        """Пересечение луча взгляда с плоскостью."""
        a, b = (pos.x() - self.o.x()) / self.k, -(pos.y() - self.o.y()) / self.k
        p = (self.c[0] + a * self.R[0] + b * self.U[0], self.c[1] + a * self.R[1] + b * self.U[1], self.c[2] + b * self.U[2])
        t = dot(sub(p0, p), n) / dot(self.V, n)
        return p[0] + t * self.V[0], p[1] + t * self.V[1], p[2] + t * self.V[2]

    def mousePressEvent(self, e: Any) -> None:
        if not self.pl:
            return
        self.setFocus()
        self.press, self.moved = e.position(), False
        self.last = e.position()
        self.turning = not self.flat and e.button() == Qt.MouseButton.LeftButton and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier
        if self.measure and e.button() == Qt.MouseButton.LeftButton:
            return
        self.grab = self.at(e.position()) if e.button() == Qt.MouseButton.LeftButton else ""
        if self.part(self.grab):                              # фитинг сам по себе не двигается: он следует за трубой
            self.grab = ""
        self.sel = self.grab if e.button() == Qt.MouseButton.LeftButton else self.sel
        self.picked.emit(self.sel)
        if self.grab:
            u, o = self.pl.unit(self.grab), self.pl.opening(self.grab)
            z = o.z if o else 0.0
            g = self.ground(e.position(), z)
            if u and u.placed:
                self.start = g, u.x or 0.0, u.y or 0.0
            elif o:
                p = self.pl.point(o)
                self.start = g, p[0], p[1]
            else:
                self.grab = ""
            self.before, self.safe = {c.text for c in self.pl.clash}, self.spot()
        self.touch()

    def mouseMoveEvent(self, e: Any) -> None:
        if not self.pl or not hasattr(self, "k"):
            return
        pos = e.position()
        if self.press is None or self.measure and not self.moved and (pos - self.press).manhattanLength() < 5:
            if self.measure:
                self.cur = self.snap(pos)
                self.touch()
            else:
                h = self.at(pos)
                if h != self.hover:
                    self.hover = h
                    part = self.part(h)
                    self.setCursor(Qt.CursorShape.OpenHandCursor if h and not part else Qt.CursorShape.ArrowCursor)
                    u, o = self.pl.unit(h), self.pl.opening(h)
                    self.setToolTip(part or (u.name + (f"\n{u.size}" if u.size else "") if u else o.name if o else ""))
                    self.touch()
            return
        if not self.moved and (pos - self.press).manhattanLength() < 4:
            return
        self.moved = True
        d = pos - self.last
        self.last = pos
        if self.grab and not (not self.flat and self.pitch < 6):
            self.stir("turn")
            self.drag(pos, bool(e.modifiers() & Qt.KeyboardModifier.ShiftModifier))
        elif getattr(self, "turning", False):
            self.stir("turn")
            self.yaw = (self.yaw - d.x() * 0.4) % 360
            self.pitch = min(max(self.pitch + d.y() * 0.4, 0.0), 90.0)
        else:
            self.stir("slide")
            self.pan += d
        self.update()

    def drag(self, pos: QPointF, fine: bool) -> None:
        pl = self.pl
        assert pl and self.start and self.rules
        u, o = pl.unit(self.grab), pl.opening(self.grab)
        g = self.ground(pos, o.z if o else 0.0)
        x, y = self.start[1] + g[0] - self.start[0][0], self.start[2] + g[1] - self.start[0][1]
        step = 0.01 if fine else SNAP
        if o:
            self.slide(o, g[0], g[1], step)
        elif u and u.kind == "panel":
            self.hang(u, x + u.dims[0] / 2, y + u.dims[1] / 2, step)
        elif u:
            w, h = u.dims

            def stick(v: float, far: float) -> float:
                """К стене — на обычный зазор."""
                v = round(v / step) * step
                return v if fine else room.BACK if abs(v - room.BACK) < STICK else far if abs(far - v) < STICK else v
            x, y = stick(x, pl.l - w - room.BACK), stick(y, pl.w - h - room.BACK)
            u.x, u.y, u.manual = round(min(max(x, -w / 2), pl.l - w / 2), 3), round(min(max(y, -h / 2), pl.w - h / 2), 3), True
            if not fine:
                room.align(pl, u, 0.06)
        room.refresh(pl, self.rules, True)
        if not self.fresh_clash():
            self.safe = self.spot()
        self.moving.emit()

    def spot(self) -> tuple[Any, ...]:
        """Где сейчас то, что тянут."""
        u, o = (self.pl.unit(self.grab), self.pl.opening(self.grab)) if self.pl else (None, None)
        return (u.x, u.y, u.rot, u.manual) if u else (o.wall, o.at, o.z, o.manual) if o else ()

    def fresh_clash(self) -> list[str]:
        """Пересечения, которых до протяжки не было."""
        return [c.text for c in self.pl.clash if c.text not in self.before] if self.pl else []

    def land(self) -> None:
        """Отпустили: на коллизию поставить нельзя — вернуть на последнее свободное место."""
        pl = self.pl
        assert pl and self.rules
        o = pl.opening(self.grab)
        if self.loose and o and not o.out:                   # агрегаты ещё переставятся под новое место ввода и двери
            return
        room.refresh(pl, self.rules)
        why = self.fresh_clash()
        if not why:
            return
        u = pl.unit(self.grab)
        if u:
            u.x, u.y, u.rot, u.manual = self.safe
        elif o:
            o.wall, o.at, o.z, o.manual = self.safe
        room.refresh(pl, self.rules)
        self.refused.emit(why[0])

    def wall_of(self, x: float, y: float) -> tuple[str, float]:
        """Ближайшая стена и место вдоль неё."""
        pl = self.pl
        assert pl
        d = {"W": abs(x), "E": abs(pl.l - x), "S": abs(y), "N": abs(pl.w - y)}
        w = min(d, key=lambda k: d[k])
        return w, x if w in "SN" else y

    def slide(self, o: Opening, x: float, y: float, step: float) -> None:
        pl = self.pl
        assert pl
        w, a = self.wall_of(x, y)                          # середина проёма — под курсором
        a -= o.w / 2
        o.wall, o.at, o.manual = w, round(min(max(round(a / step) * step, 0.0 if o.w else 0.1), pl.side(w) - (o.w or 0.1)), 3), True

    def hang(self, u: Unit, x: float, y: float, step: float) -> None:
        """Щит всегда на стене: переходит на ближайшую и поворачивается к ней спиной."""
        pl = self.pl
        assert pl
        w, a = self.wall_of(x, y)
        a = round(min(max(round((a - u.l / 2) / step) * step, 0.0), pl.side(w) - u.l), 3)
        u.rot = {"S": 0, "E": 90, "N": 180, "W": 270}[w]
        u.x, u.y = {"S": (a, 0.0), "N": (a, pl.w - u.b), "W": (0.0, a), "E": (pl.l - u.b, a)}[w]
        u.manual = True

    def mouseReleaseEvent(self, e: Any) -> None:
        if self.press is None:
            return
        moved, self.press = self.moved, None
        if self.measure and not moved and e.button() == Qt.MouseButton.LeftButton:
            p = self.snap(e.position())[0]
            self.points.append(p)
            if len(self.points) == 2:
                self.sizes.append((self.points[0], self.points[1]))
                self.points.clear()
                self.measured.emit()
        elif self.grab and moved:
            self.land()
            self.dropped.emit(self.grab)
        self.grab, self.moved = "", False
        if moved:
            self.settle.stop()
            self.rest()
        self.touch()

    def mouseDoubleClickEvent(self, e: Any) -> None:
        if not self.measure and not self.at(e.position()):
            self.whole()

    def wheelEvent(self, e: Any) -> None:
        if not self.pl or not hasattr(self, "k"):
            return
        f = 1.15 ** (e.angleDelta().y() / 120)
        z = min(max(self.zoom * f, 0.4), 12.0)
        f, self.zoom = z / self.zoom, z
        p = e.position() - QPointF(self.width() / 2, self.height() / 2)
        self.pan = p - (p - self.pan) * f
        self.stir("slide")
        self.update()

    def nudge(self, dx: float, dy: float) -> None:
        """Стрелки: сдвиг на 5 см, с Shift — на 1 см."""
        pl = self.pl
        u, o = (pl.unit(self.sel), pl.opening(self.sel)) if pl else (None, None)
        if u and u.placed and u.kind != "panel":
            u.x, u.y, u.manual = round((u.x or 0) + dx, 3), round((u.y or 0) + dy, 3), True
        elif u and u.placed and pl:
            along = dx if u.rot % 180 == 0 else dy
            w = u.dims
            u.x, u.y, u.manual = round(min(max((u.x or 0) + (along if u.rot % 180 == 0 else 0), 0), pl.l - w[0]), 3), round(min(max((u.y or 0) + (along if u.rot % 180 else 0), 0), pl.w - w[1]), 3), True
        elif o and pl:
            o.at, o.manual = round(min(max(o.at + (dx if o.wall in "SN" else dy), 0.0), pl.side(o.wall) - o.w), 3), True
        else:
            return
        self.dropped.emit(self.sel)

    def keyPressEvent(self, e: Any) -> None:
        k, K = e.key(), Qt.Key
        s = 0.01 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else SNAP
        step = {K.Key_Left: (-s, 0.0), K.Key_Right: (s, 0.0), K.Key_Up: (0.0, s), K.Key_Down: (0.0, -s)}.get(k)
        if step and self.sel:
            self.nudge(*step)
        elif k == K.Key_R and self.sel:
            self.turned.emit(self.sel)
        elif k == K.Key_Escape:
            if self.points:
                self.points.clear()
            else:
                self.sel = ""
                self.picked.emit("")
            self.update()
        else:
            super().keyPressEvent(e)
