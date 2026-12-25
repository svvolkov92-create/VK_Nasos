"""Коллизии: ничто в помещении не проходит сквозь другое, а если инженер так поставил — документы не выпускаются."""
import random
from itertools import product

import pytest
from conftest import Env

from vkcore import clash, docs, room
from vkcore.clash import Body, hit
from vkcore.result import ERROR


@pytest.fixture(scope="module")
def e():
    v = Env()
    yield v
    v.db.close()


def project(e, name="two", change=None, ln=8.0, w=5.0, h=2.8):
    p = e.load(name, True)
    for g, vs in (change or {}).items():
        p.data[g].update(vs)
    p.data["room"].update(l=ln, w=w, h=h, sheet=True)
    return p


def inside(b, p, eps=0.004):
    """Точка внутри тела — прямо по определению, без формул проверки."""
    if not b.r:
        return all(b.lo[k] + eps < p[k] < b.hi[k] - eps for k in range(3))
    d = [b.hi[k] - b.lo[k] for k in range(3)]
    k = d.index(max(d))
    return b.lo[k] < p[k] < b.hi[k] and sum((p[i] - b.lo[i]) ** 2 for i in range(3) if i != k) < (b.r - eps) ** 2


def points(b, n=5):
    x = [[b.box[k] + (b.box[k + 3] - b.box[k]) * (i + 0.5) / m for i in range(m)] for k in range(3) for m in [max(n, int((b.box[k + 3] - b.box[k]) / 0.05))]]
    return [p for p in product(*x) if inside(b, p)]


# ---------------------------------------------------------------- сама проверка
@pytest.mark.parametrize("a,b,yes", [
    (Body("", "", (0, 0, 0), (4, 0, 0), 0.05), Body("", "", (2, -1, 0.09), (2, 1, 0.09), 0.05), True),              # крест: до касания сантиметр
    (Body("", "", (0, 0, 0), (4, 0, 0), 0.05), Body("", "", (2, -1, 0.11), (2, 1, 0.11), 0.05), False),
    (Body("", "", (0, 0, 0), (4, 0, 0), 0.05), Body("", "", (1, 0.07, 0.08), (3, 0.07, 0.08), 0.05), False),        # рядом по диагонали: габариты пересекаются, трубы — нет
    (Body("", "", (0, 0, 0), (4, 0, 0), 0.05), Body("", "", (1, 0.04, -1), (2, 1, 1)), True),
    (Body("", "", (0, 0, 0), (4, 0, 0), 0.05), Body("", "", (1, 0.05, -1), (2, 1, 1)), False),                      # касание
    (Body("", "", (0, 0, 0), (0, 0, 1), 0.3), Body("", "", (0, 0, 1.1), (1, 0, 1.1), 0.05), False),                 # торец толстого цилиндра плоский
    (Body("", "", (0, 0, 0), (1, 1, 1)), Body("", "", (0.5, 0.5, 0.5), (2, 2, 2)), True)])
def test_two_bodies(a, b, yes):
    assert hit(a, b) is yes and hit(b, a) is yes


def test_random_bodies_agree_with_points():
    """Формула против точек: тысяча случайных пар."""
    rnd, both = random.Random(1), 0
    for _ in range(1000):
        pair = []
        for _ in range(2):
            a = tuple(rnd.uniform(0, 1) for _ in range(3))
            if rnd.random() < 0.6:
                k = rnd.randrange(3)
                pair.append(Body("", "", a, tuple(v + (rnd.uniform(0.3, 1) if i == k else 0) for i, v in enumerate(a)), rnd.uniform(0.03, 0.2)))
            else:
                pair.append(Body("", "", a, tuple(v + rnd.uniform(0.1, 0.6) for v in a)))
        if any(inside(pair[1], p) for p in points(pair[0])):
            both += 1
            assert hit(*pair)
    assert both > 100


# ---------------------------------------------------------------- программа сама коллизий не создаёт
CASES = [("two", {}), ("one", {}), ("none", {}), ("two", {"inlet": {"count": 2}}), ("two", {"tu": {"direct_ban": True}}), ("two", {"fire": {"jockey": True}}), ("two", {"fire": {"zoning": "zones"}}), ("two", {"ps": {"n_work": 6}}), ("two", {"ps": {"unit": False}}), ("two", {"gvs": {"place": ""}})]


@pytest.mark.parametrize("name,change", CASES)
@pytest.mark.parametrize("ln,w", [(None, None), (6.0, 4.0), (9.0, 6.0)])
def test_auto_layout_has_no_collisions(e, name, change, ln, w):
    pl = e.run(project(e, name, change, ln, w)).x["room"]
    assert not pl.clash, [c.text for c in pl.clash]
    assert len(pl.routes) == sum(room.end(pl, a.a) is not None and room.end(pl, a.b) is not None for a in pl.links)


@pytest.mark.parametrize("wall,at,z", [("S", 6.0, 0.3), ("N", 1.0, 0.8), ("W", 2.5, 2.1), ("E", 3.0, 1.5)])
def test_any_inlet_place_has_no_collisions(e, wall, at, z):
    p = project(e)
    p.layout = {"ports": {"in1": {"wall": wall, "at": at, "z": z}}}
    pl = e.run(p).x["room"]
    assert not pl.clash and not pl.unplaced


@pytest.mark.parametrize("name,change", CASES[:2] + CASES[5:7])
def test_no_pipe_is_inside_anything_by_points(e, name, change):
    """Независимо от проверки: ни одна точка оси трубы не попала в чужое тело, дверь или стену."""
    pl = e.run(project(e, name, change)).x["room"]
    solid = [(u.key, b) for u in pl.units for b in clash.unit_bodies(u)]
    seen = 0
    for k, r in enumerate(pl.routes):
        for a, b in zip(r.pts, r.pts[1:], strict=False):
            n = max(2, int(sum(abs(x - y) for x, y in zip(a, b, strict=True)) / 0.03))
            for i in range(n + 1):
                q = tuple(x + (y - x) * i / n for x, y in zip(a, b, strict=True))
                seen += 1
                assert -1e-6 <= q[0] <= pl.l + 1e-6 and -1e-6 <= q[1] <= pl.w + 1e-6 and 0 < q[2] < pl.h
                assert not inside(clash.door_body(pl), q), r.name
                for key, s in solid:
                    if inside(s, q):                         # только у своего патрубка
                        assert any(sum((x - y) ** 2 for x, y in zip(q, p, strict=True)) < 0.2 ** 2 for u in pl.units if u.key == key for p in map(u.world, u.ports.values())), (r.name, key)
        for j, o in enumerate(pl.routes[k + 1:], k + 1):
            if o.sysm != r.sysm:
                for a, b in zip(r.pts, r.pts[1:], strict=False):
                    for c, d in zip(o.pts, o.pts[1:], strict=False):
                        assert not hit(Body("", "", a, b, 0.02), Body("", "", c, d, 0.02)), (r.name, pl.routes[j].name)
    assert seen > 200


def test_allowed_moves_never_collide(e):
    """Куда агрегат можно поставить с проходами, туда можно и подвести трубы."""
    rnd, ru = random.Random(3), room.Rules(e.norms, True)
    pl, n = e.run(project(e, ln=9.0, w=6.0)).x["room"], 0
    for _ in range(250):
        u = rnd.choice([a for a in pl.units if a.kind != "panel"])
        old = u.x, u.y, u.rot
        u.rot = rnd.choice((0, 90, 180, 270))
        w, h = u.dims
        u.x, u.y = round(rnd.uniform(0.1, pl.l - w - 0.1), 2), round(rnd.uniform(0.1, pl.w - h - 0.1), 2)
        if not ru.fits(pl, u, [v for v in pl.units if v is not u]):
            u.x, u.y, u.rot = old
            continue
        n += 1
        room.refresh(pl, ru)
        assert not pl.clash, (u.key, u.x, u.y, u.rot, [c.text for c in pl.clash])
    assert n > 8


def test_no_cramped_bends(e):
    """Два отвода подряд не вплотную: между соседними, но не смежными кусками одной линии есть просвет."""
    for name, change in CASES[:7]:
        pl = e.run(project(e, name, change)).x["room"]
        f = pl.fitter(pl)
        for r in pl.routes:
            t = [Body("", "", a, b, f.rad(r.dn)) for a, b in zip(r.pts, r.pts[1:], strict=False)]
            assert not any(hit(a, b) for i, a in enumerate(t) for b in t[i + 2:]), r.name


# ---------------------------------------------------------------- поставили рукой
def placed(e, **units):
    p = project(e, ln=9.0, w=6.0)
    room.keep(p, e.run(p).x["room"])
    for k, v in units.items():
        p.layout["units"][k].update(v)
    return p


def test_collision_is_an_error_and_stops_the_issue(e):
    p = placed(e)
    assert not any(c.code == "room:clash" for c in e.run(p).journal)
    a = p.layout["units"]["zone0"]
    p.layout["units"]["zone1"].update(x=a["x"] + 0.3, y=a["y"] + 0.2, rot=a["rot"])
    r = e.run(p)
    c = next(c for c in r.journal if c.code == "room:clash")
    assert c.level == ERROR and c.page == "room" and "стоят друг на друге" in c.actual
    assert any("Коллизии" in t for t in docs.blockers(p, r))


def test_pipe_through_a_panel_is_seen(e):
    """Щит повесили прямо на ввод."""
    p = placed(e)
    pl = e.run(p).x["room"]
    o = pl.opening("in1")
    p.layout["ports"] = {"in1": {"wall": "S", "at": o.at, "z": 1.2}}
    p.layout["units"]["panel"].update(x=o.at - 0.3, y=0.0, rot=0)
    r = e.run(p)
    assert any("проходит сквозь щит" in c.text and "panel" in c.keys for c in r.x["room"].clash)


def test_low_ceiling_and_inlet_in_the_door(e):
    p = placed(e)
    p.data["room"]["h"] = 1.0
    assert any("не помещается по высоте" in c.text for c in e.run(p).x["room"].clash)
    p = placed(e)
    p.layout["door"] = {"wall": "S", "at": 4.0}
    p.layout["ports"] = {"in1": {"wall": "S", "at": 4.4, "z": 0.5}}
    assert any("попадает в дверь" in c.text for c in e.run(p).x["room"].clash)


def test_supports_step_aside(e):
    """На месте подвеса уже есть труба — он встаёт рядом, а не сквозь неё."""
    for name, change in CASES[:2] + CASES[3:]:
        pl = e.run(project(e, name, change, 9.0, 6.0)).x["room"]
        assert any(d.kind in clash.SUPPORTS for d in pl.parts)
        assert not any(c.a.startswith("part") or c.b.startswith("part") for c in pl.clash)


def test_second_inlet_avoids_the_door(e):
    p = project(e, "two", {"inlet": {"count": 2}}, 9.0, 6.0)
    p.layout = {"ports": {"in1": {"wall": "S", "at": 2.0, "z": 0.5}}, "door": {"wall": "S", "at": 2.3}}
    pl = e.run(p).x["room"]
    o = pl.opening("in2")
    assert o.wall == "S" and not 2.15 < o.at < 3.35 and not pl.clash
