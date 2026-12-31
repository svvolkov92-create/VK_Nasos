"""Электродвигатели: данные в базе, оценка недостающего, задание ЭОМ, дополнение базы пользователя."""
import json
import shutil

import pytest

from vkcore import docs, info, select
from vkcore.equipdb import EquipDB
from vkcore.motor import motor, settle, short, typical
from vkcore.project import Project


def rec(env, kind, model):
    return next(a for a in env.db.items(kind) if a["model"] == model)


def eom(env, p):
    return {k: v for k, _, v in docs.tasks(p, env.run(p))["ЭОМ"]}


def test_every_pump_has_motor(env):
    """У каждого насоса базы есть питание, частота, ток и источник; ток согласован с мощностью."""
    for r in env.db.items("pump"):
        m = motor(r)
        assert r["u"] and r["f"] == 50 and r["ph"] in (1, 3) and r["i"] and r["msrc"], r["model"]
        if m.wet:
            assert abs(m.p1 * 1000 / (m.i * m.u * (3 ** .5 if m.ph == 3 else 1)) - .85) < .22, r["model"]
        else:
            assert m.i == pytest.approx(m.p1 * 1000 / (3 ** .5 * m.u * m.cos), rel=.03 if r["maker"] != "Wilo" else .1), r["model"]
            assert m.p1 > m.n and 5 < m.ik < 9 and m.start > 5 * m.i
    assert all(r["i"] and r["f"] == 50 for r in env.db.items("drain")) and all(r["ip"] for r in env.db.items("evalve"))


@pytest.mark.parametrize("model,i,est", [("MLV 10-6", 4.73, True), ("TD40-26G/2", 6.0, False), ("RV 125-270/4", 28.77, False), ("Helix V 1604", 5.5, False), ("NKV 32/4", 20.2, False), ("RWS 25-80S", 1.1, False)])
def test_source_values(env, model, i, est):
    """Числа из каталогов; у Антаруса ток посчитан и совпадает с табличкой в руководстве (2,2 кВт, 4,73 А)."""
    m = motor(rec(env, "pump", model))
    assert m.i == i and ("i" in m.est) == est and (m.text("i", 2) or "").startswith("≈") == est


def test_own_pump_is_estimated():
    """Свой насос без данных двигателя: ток есть, но с пометкой; между ступенями ряда — тоже, вне ряда — нет."""
    m = motor({"model": "X", "n": 4.0, "u": 380, "ie": "IE3"})
    assert m.i == pytest.approx(7.84, abs=.03) and m.est >= {"i", "cos", "eff", "ik", "p1"} and m.supply == "3 × 380 В, 50 Гц"
    assert 7.84 < motor({"model": "X", "n": 5.0, "u": 380, "ie": "IE3"}).i < 10.65 and motor({"model": "X", "n": 90.0, "u": 380}).i is None
    assert typical({"model": "Y/4", "n": 5.5})["rpm"] == 1460 and motor({}).supply is None and short({"n": 1.1}) == ""


def test_settle_drops_mark():
    new = {"i": 4.9, "cos": .85, "est": "i cos"}
    settle({"i": 4.73, "cos": .85}, new)
    assert new["est"] == "cos"


def test_task_columns(env, tmp_path):
    p = env.load("two")
    t = eom(env, p)
    assert t["zone1.i"] == "≈ 4,73" and t["zone1.u"] == "3 × 380 В, 50 Гц" and "рабочая частота около 4" in t["zone1.reg"] and t["zone1.si"] == "≈ 9,5" and t["zone1.ip"] == "IP55, изоляция F, IE2"
    assert t["fire.reg"] == "без преобразователя частоты" and t["circ.p1"] == "0,245" and t["circ.u"].startswith("1 × 220")
    r = env.run(p)
    d = next(a for a in docs.preview(p, r, env.norms, env.root / "data") if a.key == "task:ЭОМ")
    h = d.html()
    assert "Хоз.-питьевая В1.1</th>" in h and "Циркуляционный насос ГВС</th>" in h and "сверьте их с табличкой" in h and "fill:ЭОМ|dr.p" in h
    p.selection["fire"] = rec(env, "pump", "TD40-36G/2")
    docs.write_tasks(p, r, env.root / "data/templates", tmp_path, {"ЭОМ"})
    docs.write_tasks(p, env.run(p), env.root / "data/templates", tmp_path, {"ЭОМ"})
    assert p.tasks["ЭОМ"]["rev"] == 1 and p.tasks["ЭОМ"]["rows"]["fire.i"][1] == "10,6"


def test_task_drain_and_valve(env):
    """Мощность дренажного насоса и затвора берётся из выбранной марки."""
    p = env.load("two")
    p.set("room.drain_q", 2 / 3600)
    p.set("room.drain_h", 5.0)
    r = env.run(p)
    e = r.scheme.el("drain.p")
    p.elements["drain.p"] = select.element_edit(e, rec(env, "drain", "NOVA 300 M-A"))
    t = eom(env, p)
    assert t["dr.p"] == "0,22" and t["dr.p1"] == "0,35" and t["dr.i"] == "1,6" and t["dr.u"] == "1 × 230 В, 50 Гц"


def test_card_shows_current(env):
    r = env.run(env.load("two"))
    rows = dict(info.element(r, r.scheme.el("zone1.1.p")))
    assert "≈ 4,73 А" in rows["Питание"] and rows["Пусковой ток"].startswith("≈ 36 А") and "IP55" in rows["Исполнение"]


def test_old_copy_in_project(env):
    """В старом проекте лежит копия насоса без двигателя: данные дописываются из базы. Мощность другая — не дописываются."""
    p = env.load("two")
    old = {k: v for k, v in rec(env, "pump", "TD40-36G/2").items() if k not in ("i", "f", "ph", "cos", "eff", "ik", "ip", "ins", "ie", "est", "msrc", "starts", "rpm")}
    p.selection["fire"] = old
    assert eom(env, Project.from_dict(p.to_dict()))["fire.i"] == "10,6"
    p.selection["fire"] = {**old, "n": 7.5}
    assert eom(env, p)["fire.i"].startswith("≈")


def test_users_base_gets_motors(env, tmp_path):
    """Обновление дописывает двигатели к старым записям и не трогает то, что человек ввёл сам."""
    f = tmp_path / "own.sqlite"
    shutil.copy(env.root / "data/equipment.sqlite", f)
    d = EquipDB(f)
    keep = {"series", "q", "h", "n", "qh", "qn", "qnpsh", "t_max", "approx"}
    for r in d.con.execute("SELECT id, model, extra FROM equipment WHERE kind = 'pump'").fetchall():
        x = {k: v for k, v in json.loads(r["extra"]).items() if k in keep} | {"u": 380}
        if r["model"] == "MLV 10-6":
            x["i"] = 5.1
        if r["model"] == "MLV 10-5":
            x["n"] = 3.0
        d.con.execute("UPDATE equipment SET extra = ? WHERE id = ?", (json.dumps(x), r["id"]))
    d.con.execute("PRAGMA user_version = 3")
    d.con.commit()
    assert d.update_from(env.root / "data/equipment.sqlite") > 480
    at = {r["model"]: r for r in d.items("pump")}
    assert at["TD40-26G/2"]["i"] == 6.0 and at["Helix V 1604"]["u"] == 400 and at["NKV 10/4"]["u"] == 400
    assert at["MLV 10-6"]["i"] == 5.1 and "i" not in at["MLV 10-6"]["est"].split() and at["MLV 10-6"]["ip"] == "IP55"
    assert not at["MLV 10-5"].get("i") and d.update_from(env.root / "data/equipment.sqlite") == 0
    d.close()


def test_excel_keeps_marks(env, tmp_path):
    f, x = tmp_path / "own.sqlite", tmp_path / "p.xlsx"
    shutil.copy(env.root / "data/equipment.sqlite", f)
    d = EquipDB(f)
    d.export_xlsx("pump", x)
    a, u, err = d.import_xlsx("pump", x)
    assert not a and u > 300 and all("меньше 5 точек" in t for t in err)
    r = next(r for r in d.items("pump") if r["model"] == "MLV 10-6")
    assert r["est"] == "cos eff ik i" and r["ip"] == "IP55" and r["i"] == 4.73
    d.close()
