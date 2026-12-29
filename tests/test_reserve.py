"""Насосы ночью, резервуар и диафрагмы."""
import pytest

from vkcore import reserve, sheet
from vkcore.reserve import Night, disk_hole, disk_loss, phi
from vkcore.units import LS, M3H, M_PER_MPA


def codes(r, level):
    return {c.code for c in r.journal if c.level == level}


@pytest.mark.parametrize(("k", "v"), [(2.0, 0.25), (2.5, 0.326), (3.0, 0.385)])
def test_regulating_volume_by_the_norm(k, v):
    """СП 30.13330.2020, прил. Д: равномерная подача, коэффициенты 2; 2,5; 3."""
    assert phi(1.0, k) == pytest.approx(v, abs=0.002)


@pytest.mark.parametrize(("bore", "q", "dh", "d"), [(50, 2.7, 40, 14.0), (65, 5.0, 30, 20.0)])
def test_disk_by_the_nomogram(bore, q, dh, d):
    """СП 10.13130.2020, прил. Б: две точки номограммы, округление до 0,5 мм."""
    hole = min((d_ / 2 for d_ in range(16, 80)), key=lambda x: abs(disk_loss(x, bore, q * LS) - dh))
    assert hole == pytest.approx(d, abs=0.5) and disk_loss(disk_hole(dh, bore, q * LS), bore, q * LS) <= dh


def test_night_tank(env):
    """Бак держит столько воды, сколько нужно на заданное число включений."""
    p = env.load("two")
    r = env.run(p)
    z = r.zones[0]
    n = z.night
    assert n.bad and z.group.tank_v == 0.3 and n.v < 0.3 and "zone0:sleep" in codes(r, "сообщение")
    stop, run = n.cycle(n.v)
    assert 60 / (stop + run) == pytest.approx(n.starts, rel=0.01)
    p.set("ps.starts", 20)
    assert env.run(p).zones[0].night.v == pytest.approx(n.v * 8 / 20, rel=1e-6)
    p.set("ps.tank_v", 0.05)
    assert "zone0:tank" in codes(env.run(p), "предупреждение")
    p.set("ps.q_low", 0.1 * M3H)                                 # изготовитель разрешил меньше
    r = env.run(p)
    assert not r.zones[0].night.bad and not codes(r, "предупреждение") & {"zone0:tank", "zone0:night"}


def test_small_night_pump(env):
    p = env.load("two", True)
    p.set("ps.night", "small")
    r = env.run(p)
    z = r.zones[0]
    assert z.small.q >= 1.0 * M3H and z.small.h == z.group.h and not z.group.tank_v
    assert r.scheme.el("zone0.j.p").name.startswith("Ночной насос") and r.scheme.el("zone0.tank").params["v"] is None          # остаётся малый бак установки
    assert "night0" in r.positions and not r.x["room"].clash and all(u.kind != "tank" for u in r.x["room"].units)


def test_leave_as_is(env):
    p = env.load("two")
    p.set("ps.night", "none")
    r = env.run(p)
    assert {"zone0:night", "zone1:night"} <= codes(r, "предупреждение")


def test_reservoir(env):
    """Запас на пожар — час работы струй; сеть слабее дома — резервуар не наполнится."""
    p = env.load("two")
    p.set("ps.reservoir", "yes")
    r = env.run(p)
    t = r.x["tank"]
    assert t.fire == pytest.approx(5.8 * 3.6, rel=0.001) and t.v == pytest.approx(1.1 * t.w + t.fire) and t.n == 2
    assert t.length * t.width * t.level >= t.one - 1e-9
    p.set("ps.res_fill", 3 * M3H)
    r = env.run(p)
    assert "res:fill" in codes(r, "ошибка")
    p.set("ps.res_fill", None)
    p.set("ps.res_hours", 200000 / 10)
    assert env.run(p).x["tank"].fire > t.fire


@pytest.mark.parametrize("per", [None, 1, 2, 4])
def test_disks_keep_every_floor(env, per):
    """После диафрагмы на каждом этаже и не больше предела, и не меньше нужного крану."""
    p = env.load("two")
    p.set("fire.disk_n", per)
    p.set("fire.n_floor", 3)
    r = env.run(p)
    lim = 0.45 * M_PER_MPA
    over = [a for a in r.x["pk_rows"] if a["over"]]
    assert over and all(r.x["h_pk"] - 1e-6 <= a["after"] <= lim + 1e-6 for a in over)
    assert sum(a.n for a in r.x["disks"]) == 3 * len(over) and all(len(a.floors) <= 4 for a in r.x["disks"])
    names = [a["name"] for a in sheet.extras(p, r)]
    assert sum(t.startswith("Диафрагма") for t in names) == len(r.x["disks"])


def test_night_numbers():
    n = Night(0.2 * M3H, 0.9 * M3H, 5 * M3H, 0.9, True, drop=8.0, out=60.0)
    reserve.tank(n)
    a = (52 + reserve.ATM) / (60 + reserve.ATM)
    assert n.w == pytest.approx(0.2 * (1 - 0.04) / 8) and n.v == pytest.approx(n.w * 1.2 / (1 - a))
