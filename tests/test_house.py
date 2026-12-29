"""Сеть дома: участки, расходы, диаметры и что они меняют в напоре насосов."""
import pytest

from vkcore import house
from vkcore import hydraulics as HY
from vkcore.norms import interp
from vkcore.units import LS


def net(r, zone=0, sysm="В1"):
    return r.x["house"][zone, sysm]


def test_first_segment_by_hand(env):
    """Первый участок зоны 1: 108 квартир, расход — вероятностный метод, потери — формула трубы. Без функций house."""
    p = env.load("two")
    r = env.run(p)
    s = net(r).segs[0]
    np_ = 5.1 * 270 / (3600 * 0.2)                              # 108 квартир по 2,5 жителя, холодная вода
    q = 5 * 0.2 * interp(env.norms.data["alpha"]["value"], np_)
    assert s.units == 108 and s.q / LS == pytest.approx(q, rel=0.005)
    pipe = next(HY.pipe_from(a) for a in env.db.items("pipe") if a["mat"] == "Сталь оцинкованная" and a["dn"] == s.pipe.dn)
    v = s.q / (3.14159265 / 4 * pipe.d ** 2)
    assert v <= 1.5 and s.h == pytest.approx(HY.friction(pipe, s.q, 5) * 12 / pipe.d * 1.3 * v * v / 19.62, rel=0.002)


def test_path_is_whole(env):
    """Длины складываются в путь до прибора, расход по ходу воды не растёт, скорость в пределах."""
    r = env.run(env.load("two"))
    for (zone, sysm), n in r.x["house"].items():
        d = r.data
        if sysm == "В2":
            continue
        z = d["zones"][zone]
        up = sum(s.length for s in n.segs if s.part == "riser")
        z0 = d["bld"]["z_pump"] + d["ps"]["axis"]
        assert up == pytest.approx(z["z_low"] - z0 + (n.f2 - n.f1) * d["bld"]["floor_h"])
        assert sum(s.length for s in n.segs if s.part == "main") == pytest.approx(12 + 5 * 8)
        qs = [s.q for s in n.segs]
        assert all(a >= b - 1e-12 for a, b in zip(qs, qs[1:], strict=False)) and all(s.v <= 1.5 + 1e-9 for s in n.segs if s.pipe)
        assert [s.units for s in n.segs if s.part == "main"] == [108, 90, 72, 54, 36, 18]


def test_switch_changes_the_pumps_as_promised(env):
    """Страница обещает новый напор до включения расчёта: после включения он ровно такой."""
    p = env.load("two")
    a = env.run(p)
    say = [z.group.h + house.compare(z, p.data["zones"][z.idx], a.x["house"])["h_net"] for z in a.zones]
    p.set("net.on", True)
    b = env.run(p)
    assert [z.group.h for z in b.zones] == pytest.approx(say, abs=1e-6)
    back = [z.group.h + house.compare(z, p.data["zones"][z.idx], b.x["house"])["h_num"] for z in b.zones]
    assert back == pytest.approx([z.group.h for z in a.zones], abs=1e-6)
    assert "alpha" in env.norms.used and any(s.section == "Сеть дома" for s in b.steps) and not any(s.section == "Сеть дома" for s in a.steps)


def test_own_diameter(env):
    """Диаметр вручную: участок помечен, остальные те же, потери упали; неизвестный диаметр не ломает расчёт."""
    p = env.load("two")
    a = net(env.run(p))
    p.data["zones"][0]["net_dn"] = {"c:m0": 50, "c:m1": 7}
    b = net(env.run(p))
    assert b.segs[0].manual and b.segs[0].pipe.dn == 50 and b.segs[0].h < a.segs[0].h / 4
    assert [s.h for s in b.segs[1:]] == pytest.approx([s.h for s in a.segs[1:]]) and not b.segs[1].manual


def test_other_layouts(env):
    p = env.load("two")
    end = net(env.run(p)).total
    p.set("net.place", "mid")
    assert net(env.run(p)).total < end
    p.set("net.scheme", "floors")
    n = net(env.run(p))
    assert [s.part for s in n.segs].count("main") == 1 and n.segs[-3].length == 25


def test_circulation_raises_hot_water(env):
    """K_cir по прил. Г СП 30.13330.2020: мал запас над циркуляцией — первый участок Т3 несёт больше."""
    p = env.load("two")
    a = net(env.run(p), sysm="Т3")
    p.set("gvs.q_ht", 60000.0)
    b = net(env.run(p), sysm="Т3")
    assert a.k_cir < b.k_cir <= 0.57 and b.segs[0].q == pytest.approx(a.segs[0].q / (1 + a.k_cir) * (1 + b.k_cir), rel=1e-6)


def test_fire_network(env):
    p = env.load("two")
    p.set("net.on", True)
    p.set("net.fire", True)
    r = env.run(p)
    n = r.x["house"][0, "В2"]
    assert r.x["fire_zones"][0].h_net == pytest.approx(n.total) and all(s.pipe.dn >= 50 and s.v <= 3 for s in n.segs)
