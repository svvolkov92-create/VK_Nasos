"""Регуляторы давления: на вводе, на зоне, по этажам, после пожарных насосов и у ПК."""
import pytest

from vkcore import docs, sheet
from vkcore.units import M3H, M_PER_MPA, ranges


def codes(r, level=None):
    return {c.code for c in r.journal if level is None or c.level == level}


def test_inlet_regulator_costs_head(env):
    """Насосы добирают и потери в регуляторе, и то, что он срезал: напор на выходе установки тот же."""
    p = env.load("two")
    p.set("inlet.prv", "no")
    a = env.run(p)
    assert not a.x["prv_main"] and a.scheme.el("prv_main") is None
    p.set("inlet.prv", "yes")
    p.set("inlet.prv_set", 25.0)
    b = env.run(p)
    assert b.x["cut"] == pytest.approx(a.x["h_in_min"] - b.x["dh_prv"] - 25) and b.x["h_in_min"] == pytest.approx(25) and b.x["h_in_max"] == 25
    for u, v in zip(a.zones, b.zones, strict=True):
        assert v.h_pump - u.h_pump == pytest.approx(b.x["dh_prv"] + b.x["cut"]) and v.h_out == pytest.approx(u.h_out)
    assert b.x["fire_group"].h > a.x["fire_group"].h
    assert b.groups[0].npsh_a < a.groups[0].npsh_a                              # на всасе давления стало меньше


def test_auto_does_not_steal_guaranteed_head(env):
    """В сети гарантировано больше 45 м: регулятор на вводе отнял бы напор у насосов, поэтому сам он не ставится."""
    p = env.load("two")
    p.set("tu.h_gar", 60.0)
    p.set("tu.h_max", 65.0)
    r = env.run(p)
    assert not r.x["prv_main"] and all(z.h_low <= 45 or z.regs or z.prv for z in r.zones)


@pytest.mark.parametrize("over", [{}, {"inlet.prv": "yes", "inlet.prv_set": 20.0}, {"inlet.count": 2}, {"wt.on": True, "wt.q": 12 / 3600, "wt.dh": 5.0}])
def test_pressure_only_falls_before_pumps(env, over):
    """По ходу воды до насосов давление на манометрах не растёт."""
    p = env.load("two")
    for k, v in over.items():
        p.set(k, v)
    s = env.run(p).scheme
    h = [s.el(k).params["h"] for k in ("in1.pg1", "in1.pg2", "in1.pg3", "prv_main.pg", "zone0.pgs") if s.el(k)]
    assert len(h) >= 4 and all(a >= b - 1e-6 for a, b in zip(h, h[1:], strict=False)), h


def test_floor_regulators_by_hand(env):
    """Зона 1: на выходе H, на этаже n прибор на (n−1)·3 + 1,1. Регулятор нужен, пока напор больше 45 м."""
    p = env.load("two")
    r = env.run(p)
    z = r.zones[0]
    want = [n for n in range(1, 10) if z.h_out - 2.7 - ((n - 1) * 3 + 1.1) > 45]
    assert [a["floor"] for a in z.regs] == want == [1, 2, 3, 4, 5]
    assert [a["floor"] for a in r.zones[1].regs] == [10, 11, 12, 13, 14, 15]
    c = next(c for c in r.journal if c.code == "zone0:low")
    assert c.level == "сообщение" and "эт. 1–5" in c.title                      # решено, комментарий не нужен
    assert any("рег. давления эт. 1–5" in t.s for t in r.scheme.txts)
    p.set("ps.prv_n", 4)
    r = env.run(p)
    assert "40 шт." in r.zones[0].reg_text                                      # 5 этажей × 4 × (В1 и Т3)
    p.set("ps.prv_floor", "no")
    r = env.run(p)
    assert "zone0:low" in codes(r, "предупреждение") and not r.zones[0].regs
    p.set("ps.prv_floor", "floor")
    p.set("ps.prv_floor_set", 50.0)
    assert "ps:prv_set" in codes(env.run(p), "предупреждение")


def test_zone_regulator_after_cascade_pumps(env):
    """Без частотного привода насосы на нулевом расходе дают больше: общий регулятор срезает до расчётного напора."""
    p = env.load("one")
    p.set("ps.control", "cascade")
    z = p.data["zones"][0]
    z.update(z=13.1, z_low=7.1, h_c=2.0, h_h=2.0, floors="3–5")
    p.set("fire.on", False)
    r = env.run(p)
    q = r.zones[0]
    assert q.pumped and q.h_low > 45 and q.prv and not q.regs and q.h_after <= 45
    assert q.prv_set == pytest.approx(q.h_out - 2.0)
    s = r.scheme
    assert s.el("zone0.prv").params["set"] == q.prv_set and s.el("zone0.pg0") and s.el("zone0.ov2") and s.el("zone0.pgo").params["h"] <= q.prv_set
    p.set("ps.control", "vfd")
    assert not env.run(p).zones[0].prv                                          # частотный привод сам держит напор


def test_zone_regulator_from_network(env):
    """Напора сети хватает, но без расхода внизу больше 45 м: регулятор на ответвлении зоны."""
    p = env.load("none")
    p.set("tu.h_gar", 55.0)
    p.set("tu.h_max", 60.0)
    r = env.run(p)
    z = r.zones[0]
    assert not z.pumped and z.prv and z.h_after <= 45 and z.h_low > 45
    # после регулятора верхнему прибору хватает свободного напора: настройка − подъём − сеть
    left = z.prv_set + r.x["z_axis"] - z.z_dev - z.h_net
    assert left >= z.h_free - 1e-6


def test_fire_regulator_after_pumps(env):
    p = env.load("two")
    p.set("fire.prv", "no")
    a = env.run(p)
    assert "fire:static" in codes(a, "предупреждение") and a.scheme.el("fire.prv") is None
    p.set("fire.prv", "auto")
    b = env.run(p)
    f, g = b.x["fire_zones"][0], b.x["fire_group"]
    assert "fire:static" not in codes(b) and f.prv_set + b.x["z_axis"] - f.z_low == pytest.approx(0.9 * M_PER_MPA)
    assert f.prv_dh == pytest.approx((g.q / M3H / 27) ** 2 * 10.197, rel=1e-3)     # DN50, Kv 27
    assert g.h - a.x["fire_group"].h == pytest.approx(f.prv_dh)
    s = b.scheme
    assert all(s.el(k) for k in ("fire.prv", "fire.prv2", "fire.pgo", "fire.pgr", "fire.pgr2", "fire.rv", "fire.rv2"))
    assert s.el("fire.pgr").params["h"] == pytest.approx(s.el("fire.pgo").params["h"] - f.prv_dh)
    assert len([q for q in b.groups if q.key == "fire"]) == 1 and len(b.steps) == len({(q.title, q.subst) for q in b.steps})


def test_fire_regulator_cannot_help(env):
    """Верхнему крану нужно больше, чем можно нижнему: регулятор не ставится, нужны зоны."""
    p = env.load("two")
    p.set("fire.z_pk", 100.0)
    r = env.run(p)
    assert r.x["fire_zones"][0].prv_set is None and "fire:zones" in codes(r, "предупреждение") and r.scheme.el("fire.prv") is None


def test_hydrant_regulators_instead_of_diaphragms(env):
    p = env.load("two")
    r = env.run(p)
    assert "fire:diaphragm" in codes(r, "сообщение") and r.x["disks"]
    p.set("fire.cut", "prv")
    r = env.run(p)
    assert "fire:diaphragm" in codes(r, "сообщение") and not r.x.get("disks")
    assert any("регуляторы давления: В2 — эт." in t for t in sheet.notes(p.on(r.data), r))


def test_unknown_kv_is_reported(env):
    """Регулятора на диаметр трубы в базе нет — потери не выдумываются, программа предупреждает."""
    p = env.load("two")
    env.db.items = (lambda get: lambda kind: [a for a in get(kind) if kind != "prv" or a["dn"] < 40])(env.db.items)
    r = env.run(p)
    assert r.x["prv_main"] and r.x["dh_prv"] == 0 and {"prv:loss", "fire:prvloss"} <= codes(r, "предупреждение")


def test_chosen_regulator_changes_heads(env):
    """Выбран регулятор с другим Kv — напор насосов пересчитан."""
    p = env.load("two")
    a = env.run(p)
    p.elements["prv_main"] = {"model": "10BIS DN80", "maker": "Danfoss"}
    b = env.run(p)
    assert b.x["dh_prv"] < a.x["dh_prv"] and b.zones[0].h_pump < a.zones[0].h_pump


def test_regulator_documents(env, tmp_path):
    from test_docs import accept, words
    p = env.load("two")
    r = env.run(p)
    q = p.on(r.data)
    rows = docs.regulators(q, r)
    assert len(rows) == 3 and rows[0][3] == "0,44"
    title, sheet_rows = next(a for a in docs.questionnaires(q, r) if a[0] == "Регуляторы давления")
    assert any("эт. 1–5" in str(v) for _, _, v in sheet_rows)
    accept(p, r)
    from pathlib import Path
    rec = docs.issue(p, r, env.norms, env.root / "data", tmp_path)
    text = "\n".join(words(f) for f in Path(rec["folder"]).rglob("*.docx"))
    assert "с настройкой 0,44 МПа" in text and "Напор без регулятора" in text


def test_ranges():
    assert ranges([1, 2, 3, 5]) == "1–3, 5" and ranges([7]) == "7"
