"""Три контрольных объекта ТЗ, ручная проверка напоров, правила схемы и журнал."""
import pytest

from vkcore.result import ERROR, INFO, WARN
from vkcore.units import LS, M3H


def codes(r, level=None):
    return {c.code for c in r.journal if level in (None, c.level)}


def test_two(env):
    p = env.load("two")
    r = env.run(p)
    assert r.ok and r.count(ERROR) == 0
    assert "fire:reserve" in codes(r, WARN)                 # ТЗ, раздел 11: нулевой запас В2 — предупреждение
    x, z = r.x, r.zones[1]
    # напор 2-й зоны вручную от отметки ТУ, ведущая система Т3
    rd = (x["q_in"] * 3600 / 45) ** 2 * 10.197                 # регулятор на вводе DN65, Kv 45: максимум в сети 48 м, на оси насосов 49,8 > 45
    assert x["prv_main"] and x["dh_prv"] == pytest.approx(rd, rel=1e-3) and x["cut"] == 0
    hand = (52.1 + 0.9) + x["dh_in"] + x["dh_m"] + x["dh_prv"] + 5.0 + (1.0 + 2.0) + 6.5 + 20
    assert z.lead == "Т3" and z.h_req == pytest.approx(hand)
    assert z.h_pump == pytest.approx(hand - 40 + 2.8)
    assert x["h_fire"] == pytest.approx(52.35 + 0.9 + x["dh_in_f"] + x["dh_m_f"] + x["dh_prv_f"] + 3.0 + 4.0 + 0.13 * 101.9716, rel=1e-6)
    assert [g.sysm for g in r.groups] == ["В1.1", "В1.2", "В2", "Т4"]
    for g in r.groups[:2]:
        assert g.point[1] == pytest.approx(g.h)              # ЧРП держит требуемую точку


def test_one_zone(env):
    r = env.run(env.load("one"))
    assert r.ok and len([g for g in r.groups if g.key.startswith("zone")]) == 1
    g = r.groups[0]
    assert g.sysm == "В1" and g.point[1] >= g.h - 1e-6
    assert g.tank_v and g.tank_v > g.tank_w


def test_no_pumps(env):
    r = env.run(env.load("none"))
    assert r.ok and not r.groups and "zone0:nopump" in codes(r)
    assert not [e for e in r.scheme.els if e.kind == "pump"]


def test_deterministic(env):
    p = env.load("two")
    a, b = env.run(p), env.run(p)
    assert [(s.title, s.result) for s in a.steps] == [(s.title, s.result) for s in b.steps]
    assert [(e.key, e.x, e.y, e.pos) for e in a.scheme.els] == [(e.key, e.x, e.y, e.pos) for e in b.scheme.els]


def test_missing_field_is_conditional(env):
    """Без гарантированного напора схема есть, но условная: в журнале ошибка с полем, которое её снимает."""
    p = env.load("two")
    p.set("tu.h_gar", None)
    r = env.run(p)
    assert r.scheme and [g.key for g in r.missing] == ["tu.h_gar"] and "in:tu.h_gar" in codes(r, ERROR)
    assert next(c for c in r.journal if c.code == "in:tu.h_gar").fix == "tu.h_gar"
    assert p.data["tu"]["h_gar"] is None                                      # условное значение в проект не попадает


def test_empty_project(env):
    from vkcore.project import Project
    r = env.run(Project())
    assert r.scheme and {g.key for g in r.missing} == {"bld.floors", "tu.h_gar", "zone0.h_c", "new0.u"} and r.count(ERROR) == 4


def test_override(env):
    p = env.load("two")
    p.over["q_s_tot"] = 6 * LS
    r = env.run(p)
    assert r.x["q_in"] == pytest.approx(6 * LS)
    v = next(v for v in r.vals if v.key == "q_s_tot")
    assert v.manual and v.computed == pytest.approx(4.237 * LS, rel=0.001) and "man:q_s_tot" in codes(r)


def test_electro_bypass(env):
    """Маленький счётчик, большой пожарный расход → электрозатвор, потери счётчика при пожаре не учитываются."""
    p = env.load("two")
    p.selection["meter"] = next(m for m in env.db.items("meter") if m["model"] == "ВСКМ 90-50 ДГ")
    r = env.run(p)
    assert r.x["bypass_electro"] and r.x["dh_m_f"] == 0 and r.scheme.el("in1.ez")
    assert 0.144 * 9.4375 ** 2 > 10


def test_turbine_fire_limit_is_five(env):
    r = env.run(env.load("two"))
    assert r.positions["meter"].chosen.metrics["lim_fire"] == 5


def test_two_inlets(env):
    p = env.load("two")
    p.set("inlet.count", 2)
    p.set("inlet.node", "each")
    r = env.run(p)
    assert r.scheme.el("jumper") and r.scheme.el("in2.m")
    assert next(s for s in r.scheme.spec if "in1.m" in s.keys).qty == 2


def test_reservoir(env):
    p = env.load("two")
    base = env.run(p).zones[0].h_pump
    p.set("tu.direct_ban", True)
    r = env.run(p)
    assert r.x["reservoir"] and r.scheme.el("res") and r.zones[0].h_pump > base


def test_ground_rules(env):
    p = env.load("two")
    p.set("tu.q_day", 50 / 86400)
    p.set("ps.n_res", 0)
    p.set("bld.near_living", True)
    p.set("fire.jets", 1)
    r = env.run(p)
    assert {"tu:day", "zone0:res", "fire:jets"} <= codes(r, ERROR)
    assert "ps:living" in codes(r, WARN)


def test_bad_pump_is_error(env):
    p = env.load("two")
    p.selection["zone1"] = next(a for a in env.db.items("pump") if a["model"] == "TD32-14G/2")
    r = env.run(p)
    assert "zone1:bad" in codes(r, ERROR)
    assert "ниже требуемого" in "; ".join(r.positions["zone1"].chosen.reasons)


def test_npsh_and_verified(env):
    p = env.load("one")
    m = {**env.run(p).positions["zone0"].chosen.rec, "qnpsh": [[1, 40], [20, 45]], "verified": True}
    p.selection["zone0"] = m
    r = env.run(p)
    assert "zone0:npsh" in codes(r, ERROR)
    m["qnpsh"] = [[1, 1], [20, 3]]
    r = env.run(p)
    assert not {"zone0:npsh", "zone0:npsh0"} & codes(r)


def test_pn_error(env):
    p = env.load("two")
    p.set("tu.h_max", 110.0)
    p.set("pref.pn", 10)
    r = env.run(p)
    assert "pn:inlet" in codes(r, ERROR)


def test_zone_regulator_only_when_it_helps(env):
    p = env.load("one")
    r = env.run(p)
    assert r.zones[0].regs and not r.zones[0].prv                     # верхнему прибору нужно больше, чем можно нижнему: регуляторы по этажам


def test_combined_fire_system(env):
    p = env.load("two")
    sep = env.run(p).x["fire_group"].q
    p.set("fire.system", "joint")
    r = env.run(p)
    assert r.x["fire_group"].q == pytest.approx(sep + r.x["q_in"])


def test_segments(env):
    p = env.load("one")
    p.data["zones"][0]["segments"] = [{"l": 40, "dn": 50, "mat": "Сталь оцинкованная", "zeta": 6, "q": 1.9e-3, "sys": "c"}]
    r = env.run(p)
    assert 0.5 < r.zones[0].h_c - (25.1 + .9 + r.zones[0].dh_common + 20) < 3


@pytest.mark.parametrize("n_work,ctl", [(1, "vfd"), (2, "cascade"), (3, "vfd"), (4, "cascade")])
def test_variants(env, n_work, ctl):
    p = env.load("two")
    p.set("ps.n_work", n_work)
    p.set("ps.control", ctl)
    r = env.run(p)
    assert r.ok and r.scheme
    assert sum(1 for e in r.scheme.els if e.key.startswith("zone0.") and e.block == "NASOS") == n_work + 1


def test_ready_flows(env):
    p = env.load("one")
    p.set("cons.mode", "ready")
    for k, v in {"q_day": 28.8 / 86400, "q_hr": 4.43 * M3H, "q_s": 1.97 * LS, "q_s_h": 1.19 * LS, "q_hr_h": 2.6 * M3H}.items():
        p.set("cons." + k, v)
    p.data["zones"][0].update(q_s=1.97 * LS, q_s_h=1.19 * LS)
    r = env.run(p)
    assert r.ok and r.groups[0].q == pytest.approx(1.97 * LS)


def test_reservoir_is_sized(env):
    """Резервуар нужен — объём и размеры посчитаны, в журнале они сообщением."""
    p = env.load("two")
    p.set("tu.direct_ban", True)
    r = env.run(p)
    assert "res:volume" in codes(r, INFO) and r.x["tank"].v > 0


def test_independent_hand_calculation(env):
    """Дом с двумя зонами, зона 2: весь путь пересчитан здесь заново, без функций ядра. Допуск ТЗ: 1 % и 2 %."""
    from math import log10, pi
    r = env.run(env.load("two"))
    np_ = 11.6 * 540 / (3600 * 0.3)                                   # 5,8: между 5,5 → 2,726 и 6 → 2,891
    q = 5 * 0.3 * (2.726 + (np_ - 5.5) / 0.5 * (2.891 - 2.726))
    assert r.x["q_in"] / LS == pytest.approx(q, rel=0.01)
    d = 0.075 - 2 * 0.0045
    v = 4 * q / 1000 / (pi * d * d)
    re, lam = v * d / 1.52e-6, 0.02                                   # вязкость воды при 5 °C — справочник
    for _ in range(30):
        lam = (-2 * log10(1e-5 / d / 3.7 + 2.51 / (re * lam ** 0.5))) ** -2
    h_in = lam * 18 / d * v * v / 19.62 * 1.3
    h_m = (q / (26 / 3.6)) ** 2                                       # ВСХНд-40: 1 м при 26 м³/ч
    h_r = (q * 3.6 / 45) ** 2 * 10.197                                # регулятор Kv 45
    h = 52.1 + 0.9 + h_in + h_m + h_r + 5 + 3 + 6.5 + 20 - 40 + 2.8
    assert r.zones[1].h_pump == pytest.approx(h, rel=0.02)
