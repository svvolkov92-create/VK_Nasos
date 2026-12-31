"""Модули раздела 4 ТЗ против ручного расчёта. Допуск ТЗ: 1 % по расходам, 2 % по напорам."""
from math import log10, pi

import pytest

from vkcore import flows as FL
from vkcore import hydraulics as HY
from vkcore import pumps as P
from vkcore.engine import jets_by_norm
from vkcore.norms import interp
from vkcore.units import LS, M3H, elev, fmt, parse, sig


def test_flows_published_example(env):
    """Опубликованный пример hubproekt.ru: 600 жителей + офис 80 человек. q_hr = 7,43 м³/ч, q_hr,min = 0,51 м³/ч."""
    t = env.norms.v("alpha")
    g = [FL.Group("дом", 600, 600, 130, 8.2, 0.2, 100, 24), FL.Group("офис", 80, 80, 12, 4, 0.14, 80, 8)]
    f = FL.calc(g, t)
    assert f.q0hr == pytest.approx(98.5, rel=0.01)
    assert f.p_hr == pytest.approx(0.078, rel=0.01)
    assert f.alpha_hr == pytest.approx(15.086, rel=0.01)
    assert f.q_hr / M3H == pytest.approx(7.43, rel=0.01)
    assert f.q_day * 86400 == pytest.approx(78.96, rel=1e-6)
    assert f.q_t / M3H == pytest.approx(3.37, rel=0.01)
    q, kmax, _ = FL.min_hour(f, env.norms.v("kmin"))
    assert kmax == pytest.approx(2.20, rel=0.01)
    assert q / M3H == pytest.approx(0.51, rel=0.02)


def test_flow_by_hand(env):
    """270 жителей, 324 прибора: NP = 11,6·270/(3600·0,3) = 2,9; α = (1,763 + 1,840)/2 = 1,8015; q = 2,702 л/с."""
    f = FL.calc([FL.Group("", 270, 324, 180, 11.6, 0.3, 300)], env.norms.v("alpha"))
    assert f.np_ == pytest.approx(2.9)
    assert f.q_s / LS == pytest.approx(5 * 0.3 * 1.8015, rel=1e-4)


def test_alpha_table(env):
    t = env.norms.v("alpha")
    assert all(a[0] < b[0] and a[1] < b[1] for a, b in zip(t, t[1:], strict=False))
    assert FL.alpha(t, 0.001) == 0.2
    assert FL.alpha(t, 0.95) == pytest.approx(0.9425)
    assert FL.alpha(t, 2000) > 400                      # за таблицей — по наклону, а не «полка»


def test_flow_table_b1(env):
    """P > 0,1 при N ≤ 200 — табл. Б.1. 10 приборов, P = 0,2: α = 1,25; между строками и столбцами — линейно."""
    t, b1 = env.norms.v("alpha"), env.norms.v("alpha1")
    assert FL.alpha_b1(b1, 0.2, 10) == 1.25 and FL.alpha_b1(b1, 0.2, 100) == 6.50 and FL.alpha_b1(b1, 0.2, 1) == 0.2
    assert FL.alpha_b1(b1, 0.225, 11) == pytest.approx((1.25 + 1.38 + 1.41 + 1.57) / 4)
    g = FL.Group("", 24, 10, 500, 60, 0.2, 100)                               # P = 60·24/(3600·0,2·10) = 0,2
    f = FL.calc([g], t, b1)
    assert f.p == pytest.approx(0.2) and f.b1[0] and f.q_s / LS == pytest.approx(5 * 0.2 * 1.25)
    assert f.q_s < FL.calc([g], t).q_s                                        # Б.2 давала запас
    big = FL.calc([FL.Group("", 2400, 1000, 500, 60, 0.2, 100)], t, b1)       # N > 200 — табл. Б.2
    assert not any(big.b1) and big.alpha == pytest.approx(FL.alpha(t, 200))
    for k in range(10):                                                       # по N коэффициент только растёт
        col = [row[k + 1] for row in b1["rows"]]
        assert all(a <= b for a, b in zip(col, col[1:], strict=False))


def test_hour_people_and_day_only(env):
    """В час максимума людей меньше, чем за сутки; полив — только в сутках."""
    t = env.norms.v("alpha")
    a = FL.calc([FL.Group("", 1188, 12, 12, 12, 0.3, 300, 12, 220)], t)
    assert a.np_ == pytest.approx(12 * 220 / (3600 * 0.3)) and a.q_day * 86400 == pytest.approx(14.256) and a.q_t / M3H == pytest.approx(1.188)
    b = FL.calc([FL.Group("", 270, 324, 180, 11.6, 0.3, 300), FL.Group("полив", 800, 0, 6, 0, 0, 0, float("inf"))], t)
    c = FL.calc([FL.Group("", 270, 324, 180, 11.6, 0.3, 300)], t)
    assert b.q_s == c.q_s and b.q_t == c.q_t and (b.q_day - c.q_day) * 86400 == pytest.approx(4.8)


def test_empty_flow(env):
    assert FL.calc([], env.norms.v("alpha")).q_s == 0
    assert FL.calc([FL.Group("", 0, 0, 1, 1, 1, 1)], env.norms.v("alpha")).q_s == 0


PE = HY.Pipe("ПЭ", 65, 0.075, 0.0045, 1e-5, "polymer", 10)
ST = HY.Pipe("Ст", 50, 0.060, 0.0035, 2e-4, "steel", 16)


def test_velocity_and_loss():
    v = HY.velocity(3e-3, ST.d)
    assert v == pytest.approx(4 * 3e-3 / (pi * 0.053 ** 2))
    re = v * ST.d / HY.viscosity(10)
    lam = 0.11 * (2e-4 / 0.053 + 68 / re) ** 0.25
    assert HY.friction(ST, 3e-3) == pytest.approx(lam)
    assert HY.loss(ST, 3e-3, 10, zeta=5) == pytest.approx((lam * 10 / 0.053 + 5) * v * v / (2 * 9.80665))
    assert HY.loss(ST, 0, 10) == 0


@pytest.mark.parametrize("q", [1e-3, 3e-3, 8e-3])
def test_polymer_close_to_colebrook(q):
    """СП 40-102 против независимой формулы Колбрука — Уайта: расхождение не больше 6 %."""
    re = HY.velocity(q, PE.d) * PE.d / HY.viscosity(10)
    lam = 0.02
    for _ in range(50):
        lam = (-2 * log10(PE.ke / PE.d / 3.7 + 2.51 / (re * lam ** 0.5))) ** -2
    assert HY.friction(PE, q) == pytest.approx(lam, rel=0.06)


def test_choose_diameter(env):
    ps = [HY.pipe_from(r) for r in env.db.items("pipe") if r["mat"] == "Сталь оцинкованная"]
    p = HY.choose(ps, 3e-3, 1.5)
    assert HY.velocity(3e-3, p.d) <= 1.5
    smaller = [a for a in ps if a.d < p.d]
    assert all(HY.velocity(3e-3, a.d) > 1.5 for a in smaller)
    assert HY.choose(ps, 1.0, 1.5) is None


def test_physical_props():
    assert HY.viscosity(10) == pytest.approx(1.31e-6, rel=0.02)
    assert HY.vapor_pressure(20) == pytest.approx(2339, rel=0.01)
    assert HY.vapor_pressure(65) == pytest.approx(25040, rel=0.01)


C = [[0.001, 50.0], [0.002, 48.0], [0.003, 44.0], [0.004, 38.0], [0.005, 30.0]]


def test_pump_curve():
    assert P.at(C, 0.0025) == pytest.approx(46)
    assert P.at(C, 0) == 50 and P.at(C, 0.0051) is None
    assert P.shutoff(C) == pytest.approx(50 + 2 / 3)      # парабола через первые две точки


def test_working_point():
    s = P.System(20, 1e6)
    q, h = P.working_point(C, 1, s)
    assert h == pytest.approx(20 + 1e6 * q * q)
    assert P.at(C, q) == pytest.approx(h, abs=1e-6)
    q2, _ = P.working_point(C, 2, s)
    assert q < q2 < 2 * q                                  # два насоса параллельно дают меньше удвоенной подачи
    assert P.working_point(C, 1, P.System(60, 1e6)) is None
    assert P.working_point(C, 1, P.System(0, 0)) is None


def test_speed_laws():
    s = P.speed(C, 1, 0.002, 30)
    assert P.at(C, 0.002 / s) * s * s == pytest.approx(30, abs=1e-6)
    assert P.speed(C, 1, 0.002, 60) is None


def test_power_npsh_tank():
    assert P.shaft_power(0.01, 50, 0.7) / 1000 == pytest.approx(7.0, rel=0.01)
    assert P.npsh_available(101325, 5, 1228, 1) == pytest.approx((101325 - 1228) / 9806.65 + 5 + 1 / 19.6133)
    w, v = P.tank_volume(10 / 3600, 10, 0.75, 1.2)
    assert w == pytest.approx(0.25) and v == pytest.approx(1.2)


def test_jets(env):
    t = env.norms.v("jets")
    assert jets_by_norm(t, "Ф1.3", 9, None, True) == 0
    assert jets_by_norm(t, "Ф1.3", 14, None, False) == 1
    assert jets_by_norm(t, "Ф1.3", 14, None, True) == 2
    assert jets_by_norm(t, "Ф1.3", 25, None, False) == 2
    assert jets_by_norm(t, "Ф3.1", 2, 3000, False) == 1
    assert jets_by_norm(t, "Ф3.1", 2, None, False) == 0


def test_units():
    assert parse(" −2,500 ") == -2.5
    assert elev(-2.5) == "−2,500" and elev(3) == "+3,000" and elev(0) == "0,000"
    assert fmt(1.005, 1) == "1,0" and fmt(None) == "—" and fmt(-0.001, 1) == "0,0"
    assert sig(0.01917) == "0,0192"
    assert interp([[0, 0], [1, 10]], 0.5) == 5


def test_aged_steel():
    """Неновые стальные трубы: формула Шевелёва, СНиП 2.04.02-84*, прил. 10. Нержавейка и полимеры не зарастают."""
    old = HY.Pipe("Ст", 50, 0.060, 0.0035, 2e-4, "old", 16)
    for v in (0.5, 1.0, 1.5, 3.0):
        q = v * pi * old.d ** 2 / 4
        lam = 0.0179 / old.d ** 0.3 * (1 + 0.867 / v) ** 0.3 if v < 1.2 else 0.021 / old.d ** 0.3
        assert HY.friction(old, q) == pytest.approx(lam) and 1.4 < lam / HY.friction(ST, q) < 2.1
    rec = {"method": "steel", "mat": "Сталь оцинкованная"}
    assert HY.aged(rec)["method"] == "old" and rec["method"] == "steel"
    for r in ({"method": "steel", "mat": "Сталь нержавеющая"}, {"method": "polymer", "mat": "Полиэтилен"}):
        assert HY.aged(r) is r


def test_aged_reaches_every_loss(env):
    """Галочка меняет ввод, обвязку насосной и сеть дома, а выключенная — ничего."""
    def run(on, mat="Сталь оцинкованная"):
        p = env.load("two", True)
        for g, k in (("inlet", "mat"), ("pref", "mat"), ("net", "mat_main"), ("net", "mat_riser"), ("net", "mat_flat")):
            p.data[g][k] = mat
        p.data["net"]["on"] = True
        p.data["pref"]["aged"] = on
        return env.run(p)
    a, b = run(False), run(True)
    assert 1.4 < b.x["dh_in"] / a.x["dh_in"] < 2.2
    assert {t["method"] for t in b.x["db_pipes"]} == {"old"} and {t["method"] for t in a.x["db_pipes"]} == {"steel"}
    for k, h in a.x["house"].items():
        assert b.x["house"][k].total > h.total * 1.2
    assert any("Шевел" in s.ref for s in b.steps) and not any("Шевел" in s.ref for s in a.steps)
    c, d = run(False, "Сталь нержавеющая"), run(True, "Сталь нержавеющая")
    assert c.x["dh_in"] == d.x["dh_in"]
