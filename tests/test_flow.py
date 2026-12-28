"""Направление воды и подробные детали для показа."""
import pytest
from test_station import make

from vkapp import mesh
from vkcore import flow, room


def plan(e, case="two"):
    p = make(e, case)
    r = e.run(p)
    return r, r.x["room"]


def balance(rs):
    """В каждой точке: сколько воды пришло минус сколько ушло. Не ноль — источник или потребитель."""
    out = {}
    for r in rs:
        for p, s in ((r.a, -1), (r.b, 1)):
            k = next((k for k in out if max(abs(x - y) for x, y in zip(k, p, strict=True)) < 0.012), tuple(p))
            out[k] = out.get(k, 0.0) + s * r.q
    return {k: v for k, v in out.items() if abs(v) > 1e-7}


@pytest.mark.parametrize("fire", [False, True])
@pytest.mark.parametrize("case", ["two", "two inlets", "each", "one line"])
def test_water_goes_from_inlets_to_outlets(env, case, fire):
    r, pl = plan(env, case)
    left = balance(flow.runs(pl, fire))

    def at(o):
        x, y, _ = pl.point(o)
        return sum(v for k, v in left.items() if abs(k[0] - x) + abs(k[1] - y) < 0.03)
    assert -sum(at(o) for o in pl.openings if o.key.startswith("in")) == pytest.approx(r.x["q_in"] + (r.x["q_fire"] if fire else 0.0), rel=1e-6)
    for o in pl.openings:                                    # в каждый вывод вода приходит, и ровно столько, сколько по расчёту
        if o.out:
            ln = next(a for a in pl.links if a.b == o.key)
            assert at(o) == pytest.approx(ln.qf if fire else ln.q, abs=1e-9), o.key
    known = [pl.point(o)[:2] for o in pl.openings] + [pl.unit("node").world(pl.unit("node").ports["out"])[:2]]       # зоны берут максимум не одновременно: сумма веток больше расхода ввода
    assert all(any(abs(k[0] - x) + abs(k[1] - y) < 0.03 for x, y in known) for k in left)


def test_idle_pumps_have_no_flow(env):
    _, pl = plan(env)
    for u in pl.units:
        if u.kind == "pumps":
            n = sum(t.kind in ("stage", "inline", "wet") for t in u.things)
            busy = sum(1 for s in u.streams if s.a[1] != s.b[1] and s.qf)
            assert 0 < busy < n                              # резерв стоит
    assert not [s for s in pl.unit("fire").streams if s.q]          # без пожара пожарные насосы стоят
    assert any(s.qf for s in pl.unit("fire").streams)


def test_direction_is_shown_on_idle_pipes(env):
    """Было: в обычном режиме на В2 стрелок не было вовсе. Направление известно и у стоячей воды: от насосов к выводам."""
    _, pl = plan(env)
    rs = flow.runs(pl, False)
    b2 = [r for r in rs if r.sysm == "В2"]
    assert b2 and all(r.q == 0 and "без пожара вода стоит" in r.idle or "запасная" in r.idle for r in b2)
    for key in ("o:fire", "o2:fire"):
        x, y, _ = pl.point(pl.opening(key))
        assert any(abs(r.b[0] - x) + abs(r.b[1] - y) < 0.03 for r in b2), key          # кусок кончается в выводе, а не начинается в нём
    on = [r for r in flow.runs(pl, True) if r.sysm == "В2"]
    assert any(r.q > 0 and not r.idle for r in on) and [(r.a, r.b) for r in on] == [(r.a, r.b) for r in b2]


def test_speed_and_hint(env):
    _, pl = plan(env)
    a = next(r for r in flow.runs(pl) if r.q and not r.own)
    assert a.v == pytest.approx(a.q / (3.14159265 / 4 * pl.fitter(pl).pipe(a.dn).d ** 2), rel=1e-6)
    assert "л/с" in a.text() and "м/с" in a.text()
    assert "запасная линия" in next(r for r in flow.runs(pl) if not r.q and r.sysm == "В0").text()


def test_details_stay_inside_collision_bodies(env):
    """Подробная деталь не вылезает за тело, по которому ищутся коллизии: допуск — болты и кромки."""
    _, pl = plan(env)
    kinds = set()
    for u in pl.units:
        body = []
        for s in u.solids:
            grow = [0.0 if not s.r or abs(s.a[i] - s.b[i]) > 1e-9 else s.r for i in range(3)]
            body.append(([min(s.a[i], s.b[i]) - grow[i] for i in range(3)], [max(s.a[i], s.b[i]) + grow[i] for i in range(3)]))
        for t in u.things:
            kinds.add(t.kind)
            fs = mesh.faces(t, lambda q: q, u.key)
            assert fs, t.kind
            for ps, _, _, _ in fs:
                for q in ps:
                    assert min(max(max(lo[i] - q[i], q[i] - hi[i], 0.0) for i in range(3)) for lo, hi in body) < 0.021, (u.key, t.kind)
    assert {"gate", "ball", "check", "flex", "meter", "stage", "panel"} <= kinds


@pytest.mark.parametrize("kind", sorted(mesh.FORMS))
def test_every_part_has_a_shape(kind):
    size = (0.6, 0.6, 1.2) if kind in ("tank", "panel", "res", "wt", "skid") else (0.1, 0.5, 0.9, 0.18, 0.24)
    for way in "xyz":
        for conn in ("flange", "thread"):
            fs = mesh.faces(room.Thing(kind, (0.0, 0.0, 0.0), way, 0.25, 50, conn, size=size), lambda q: q, "k")
            assert len(fs) > 10
            assert all(abs(sum(v * v for v in n) - 1) < 1e-6 and own == "k" for _, n, _, own in fs)


def test_electric_bypass_takes_the_fire_flow(env):
    p = make(env, "electro")
    p.selection["meter"] = next(a for a in env.db.items("meter") if a["model"] == "ВСХНд-40")
    r = env.run(p)
    assert r.x["bypass_electro"]
    u = r.x["room"].unit("node")
    main = [s for s in u.streams if s.a[0] != s.b[0] and s.b[0] - s.a[0] > u.l / 2]
    assert any(s.q and not s.qf for s in main)               # через счётчик — обычный расход, при пожаре вода идёт мимо
    assert any(s.qf and not s.q for s in main)
