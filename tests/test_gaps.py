"""Схема строится при любых данных; что не заполнено — видно и правится на месте."""
import copy
import random

import pytest
from test_docs import accept, words

from vkcore import docs, gaps, sheet, water
from vkcore.project import Project
from vkcore.schema import FIELDS, ZONE, new_zone, visible
from vkcore.units import LS


def ok(env, p):
    before = copy.deepcopy(p.data)
    r = env.run(p)
    assert r.ok and r.scheme and sheet.compose(p, r), [c.title for c in r.journal if c.level == "ошибка"]
    assert p.data == before                                                   # данные проекта расчёт не меняет
    return r


@pytest.mark.parametrize("name", ["two", "one", "none"])
def test_any_field_empty(env, name):
    """Любое поле можно стереть: схема остаётся, а замечание указывает на это поле."""
    p = env.load(name)
    for key, f in FIELDS.items():
        if not visible(f, p.data) or f.kind == "bool":
            continue
        g, k = key.split(".")
        was, p.data[g][k] = p.data[g][k], None
        r = ok(env, p)
        if f.required:
            assert [a.key for a in r.missing] == ([] if key == "bld.floors" else [key])          # этажность видна по отметкам зон
        elif was not in (None, ""):
            assert not r.missing, key
        p.data[g][k] = was
    for f in ZONE:
        z = p.data["zones"][0]
        was, z[f.key] = z.get(f.key), None
        r = ok(env, p)
        assert bool(r.missing) == (f.key == "h_c"), f.key
        z[f.key] = was


def test_random_empty_projects(env):
    """Новый проект с любыми галочками, числом зон и дырами в данных."""
    rnd = random.Random(7)
    sw = {"fire.on": [True, False], "fire.system": ["sep", "joint", "aupt"], "fire.zoning": ["one", "zones"], "fire.heads": [True, False], "fire.jockey": [True, False], "fire.lines": ["auto", "1", "2"], "aupt.on": [True, False], "wt.on": [True, False],
          "gvs.scheme": ["closed", "open", "none"], "gvs.meter": ["tm", "pick"], "inlet.count": [1, 2], "inlet.node": ["common", "each"], "cons.mode": ["list", "ready"], "tu.direct_ban": [True, False], "ps.bypass": [True, False], "ps.reservoir": ["auto", "yes", "no"], "inlet.prv": ["auto", "yes", "no"], "inlet.prv_set": [None, 20.0], "fire.prv": ["auto", "no"], "fire.cut": ["disk", "prv"], "ps.prv_floor": ["flat", "floor", "no"], "ps.control": ["vfd", "cascade"], "bld.fclass": ["Ф1.3", "Ф4.3", "Ф5.1", "другое"]}
    for _ in range(60):
        p = Project()
        for k, vs in sw.items():
            p.set(k, rnd.choice(vs))
        p.data["zones"] = [{**new_zone(i + 1), "meter": rnd.random() < .3, "use": rnd.choice(["res", "com"])} for i in range(rnd.randint(1, 4))]
        for key in ("bld.floors", "tu.h_gar", "bld.z_pump", "inlet.z"):
            if rnd.random() < .5:
                p.set(key, {"bld.floors": rnd.randint(1, 25), "tu.h_gar": rnd.choice([5.0, 25.0, 60.0]), "bld.z_pump": -3.0, "inlet.z": -2.5}[key])
        if rnd.random() < .5:
            p.data["consumers"] = [{"type": rnd.choice(env.norms.v("consumers"))["name"], "zone": rnd.choice([1, 2, 9, None]), "u": rnd.choice([None, 0, 5, 400]), "n": rnd.choice([None, 0, 60])} for _ in range(rnd.randint(1, 3))]
        r = ok(env, p)
        assert all(gaps.page_of(g.key) in ("bld", "tu", "inlet", "zones", "cons", "gvs", "fire", "wt", "ps", "obj", "room") for g in r.gaps)


def test_text_fields_do_not_block(env, tmp_path):
    """Без шифра, названия, адреса, ТУ и фамилий комплект выпускается: комментарии к пустым полям не нужны."""
    p = env.load("two")
    for k in ("obj.code", "obj.name", "obj.address", "obj.gip", "obj.author", "tu.number", "tu.date", "tu.q_day", "bld.volume", "inlet.length"):
        p.set(k, None)
    r = env.run(p)
    soft = [c for c in r.journal if c.soft]
    assert not r.missing and {c.fix for c in soft} >= {"obj.code", "tu.number", "inlet.length"}
    assert not any(c.soft for c in r.open_warnings({}))
    accept(p, r)
    rec = docs.issue(p, r, env.norms, env.root / "data", tmp_path)
    from pathlib import Path
    text = "\n".join(words(f) for f in Path(rec["folder"]).rglob("*.docx"))
    assert "None" not in text and "не заполнено" in text
    assert p.data["obj"]["code"] is None and len(p.issues) == 1 and p.tasks


def test_conditional_scheme_is_not_issued(env, tmp_path):
    p = env.load("two")
    p.set("tu.h_gar", None)
    r = env.run(p)
    accept(p, r)
    with pytest.raises(docs.IssueError, match="Не хватает: Гарантированный напор"):
        docs.issue(p, r, env.norms, env.root / "data", tmp_path)


def test_derived_values(env):
    """Отметки берутся по этажности: 18 этажей по 3 м, зоны 1–9 и 10–18."""
    p = env.load("two")
    want = [z["z"] for z in p.data["zones"]]
    for z in p.data["zones"]:
        z["z"] = None
    p.set("fire.z_pk", None)
    r = env.run(p)
    assert [z["z"] for z in r.data["zones"]] == pytest.approx(want) and r.data["fire"]["z_pk"] == pytest.approx(52.35)
    p.set("bld.floors", None)
    for z, v in zip(p.data["zones"], want, strict=True):
        z["z"] = v
    assert env.run(p).data["bld"]["floors"] == 18


def test_out_of_range_is_clipped(env):
    p = env.load("two")
    p.set("bld.floors", 500)
    r = ok(env, p)
    c = next(c for c in r.journal if c.code == "in:bld.floors")
    assert c.level == "ошибка" and c.actual == "500" and r.data["bld"]["floors"] == 100


def test_put_and_resolve():
    p = Project()
    gaps.put(p, "tu.h_gar", 30.0)
    gaps.put(p, "zone0.h_c", 4.0)
    gaps.put(p, "new0.u", 160)
    assert p.data["tu"]["h_gar"] == 30 and p.status("tu.h_gar") == "задано" and p.data["zones"][0]["h_c"] == 4
    assert p.data["consumers"] == [{"type": "", "zone": 1, "u": 160, "n": None}]
    assert gaps.resolve(p.data, "cons0.u")[1] is p.data["consumers"][0] and gaps.resolve(p.data, "cons5.u") is None


def test_every_fix_key_exists(env):
    d = env.load("two").data
    assert all(gaps.resolve(d, k) for k in gaps.FIX.values())
    assert all(gaps.resolve(d, f"zone0.{k}") for k in gaps.FIX_ZONE.values())


# ------------------------------------------------------------------ расчёт потребителей
def test_water_matches_scheme(env):
    """Модуль потребителей и расчёт схемы дают одни и те же расходы; баланс сходится."""
    p = env.load("two")
    p.data["consumers"].append({"type": "Полив зелёных насаждений, газонов, цветников", "zone": 1, "u": 800, "n": None})
    r = env.run(p)
    t = r.x["water"]
    assert t.total["tot"].q_s == r.x["q_in"] and t.zones[1]["tot"].q_s == pytest.approx(r.zones[0].tot.q_s)
    m3 = 1 / 86400
    assert t.total["tot"].q_day / m3 == pytest.approx(540 * .18 + 4.8) and t.drain / m3 == pytest.approx(540 * .18)
    last = water.balance_rows(t)[-1]
    assert last[0] == "Итого" and last[5] == "102,00" and last[8] == "97,20" and last[9] == "4,80"
    q = t.total["hot"]
    assert t.heat_hr == pytest.approx(1.16 * q.q_hr * 3600 * 60 * 1000 + (p.data["gvs"]["q_ht"] or 0))


def test_no_devices_means_people(env):
    """Число приборов неизвестно — N = U (СП 30.13330.2020, п. 5.4)."""
    p = env.load("one")
    p.data["consumers"][0]["n"] = None
    r = env.run(p)
    assert not r.missing and r.x["water"].lines[0].n == 160


def test_helpers():
    assert water.residents([10, 20, 5, 0]) == 10 * 2 + 20 * 3 + 5 * 4
    assert water.dishes(50, 2.0, 12, 0.45) == (1188, 220)


def test_all_consumers(env):
    """Каждая строка справочника считается и не ломает документы."""
    for a in env.norms.v("consumers"):
        p = env.load("one")
        p.data["consumers"].append({"type": a["name"], "zone": 1, "u": 50, "n": 10})
        r = env.run(p)
        t = r.x["water"]
        f = t.lines[1].flow["tot"]
        assert not r.missing and (f.q_s > 0) == (not a["mode"]) and f.q_day == pytest.approx(50 * a["qu"] / 1000 / 86400), a["name"]
        assert f.q_s / LS >= a["q0"] * 0.999                                  # не меньше расхода одного прибора (п. 5.3)
        assert a["cat"] and a["qhr_h"] <= a["qhr"] and a["qu_h"] <= a["qu"]


def test_water_files(env, tmp_path):
    from openpyxl import load_workbook
    p = env.load("two")
    r = env.run(p)
    water.xlsx(r.x["water"], "Т", tmp_path / "a.xlsx")
    ws = load_workbook(tmp_path / "a.xlsx")["Баланс"]
    assert ws.cell(ws.max_row, 1).value == "Итого" and ws.cell(ws.max_row, 6).value == pytest.approx(97.2)
    docs.water_docx(p.on(r.data), r, env.root / "data/templates", tmp_path / "a.docx")
    assert "Водоотведение" in words(tmp_path / "a.docx")


def test_old_base_gets_consumers(env, tmp_path):
    """Справочник 0.3.0: новые потребители дописываются, исправленные нормы пользователя остаются."""
    import json

    from vkcore.norms import Norms
    n = json.loads((env.root / "data/norms.json").read_text("utf-8"))
    rows = n["consumers"]["value"][:3]
    n["consumers"]["value"] = [{k: v for k, v in a.items() if k not in ("cat", "mode")} for a in rows]
    n["consumers"]["value"][0]["qu"] = 200
    del n["alpha1"]
    (tmp_path / "norms.json").write_text(json.dumps(n), "utf-8")
    got = Norms.load(tmp_path / "norms.json").v("consumers")
    assert len(got) == len(env.norms.v("consumers")) and got[0]["qu"] == 200 and got[0]["cat"] == "Жильё"
