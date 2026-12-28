"""Схема строится при любых данных; что не заполнено — видно и правится на месте."""
import copy
import random

import pytest
from test_docs import accept, words

from vkcore import docs, gaps, sheet, water, water_forms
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


def mixed(env):
    """Две зоны жилья, контора и полив; числа — из расчёта, сделанного другой программой."""
    p = env.load("two")
    v = "Жилой дом с ваннами длиной от 1500 мм и душем"
    p.data["consumers"] = [{"type": v, "name": "Жильё, зона 1", "zone": 1, "u": 157, "n": 250}, {"type": v, "name": "Жильё, зона 2", "zone": 2, "u": 156, "n": 250},
                           {"type": "Административное здание, офис", "name": "Контора", "zone": 1, "u": 30, "n": 20}, {"type": "Полив зелёных насаждений, газонов, цветников", "zone": 1, "u": 1000, "n": None, "norm": {"qu": 3.0}}]
    p.set("gvs.q_ht", 87425.0)
    r = env.run(p)
    return p.on(r.data), r.x["water"]


def test_flow_form_matches_other_program(env):
    """Форма «Расчёт расходов»: NP, α, сутки, часы и секунды — как в независимом расчёте того же состава."""
    p, t = mixed(env)
    rows = water_forms.make(p, t, "flows").flows
    assert [a.title for a in rows if a.kind == "head"] == ["Холодная вода", "Горячая вода", "Холодная и горячая вода"] and len(water_forms.FLOW_COLS) == 13

    def num(a, k):
        return [float(v.replace(",", ".").replace("\u00a0", "")) if v != "-" else None for v in a.cells[k]]
    cold = [a for a in rows[:rows.index(next(a for a in rows if a.title == "Горячая вода"))] if a.kind != "head"]
    want = {"Жильё, зона 1": (1.112, 4.004, 1.027, 2.211, 17.270, 2.211, 1.027), "Жильё, зона 2": (1.105, 3.978, 1.024, 2.202, 17.160, 2.202, 1.024), "Контора": (0.192, 1.150, 0.441, 1.046, 0.225, 0.314, 0.221),
            "Хозяйственно-питьевые нужды": (2.409, 9.132, 1.608, 3.868, 34.655, 3.527, 1.544), "ИТОГО": (2.409, 9.132, 1.608, 3.868, 37.655, 3.527, 1.544)}
    for name, (np, nph, a, ah, day, hr, s) in want.items():
        c = next(b for b in cold if b.title == name)
        got = (*num(c, 7), *num(c, 8), num(c, 9)[0], num(c, 10)[0], num(c, 11)[0])
        assert got == pytest.approx((np, nph, a, ah, day, hr, s), rel=0.005), name
    total = rows[-1]
    assert total.title == "ИТОГО" and num(total, 9)[0] == 59.7 and num(total, 11)[0] == pytest.approx(2.988, rel=1e-3) and num(total, 1) == [1343, 343]
    assert t.heat_hr == pytest.approx(378840, rel=1e-3) and "0,327 Гкал/ч" in water_forms.make(p, t, "flows").tail[0]


def test_balance_form(env):
    p, t = mixed(env)
    b = water_forms.make(p, t, "balance").balance
    assert len(water_forms.BAL_COLS) == 19 and all(len(a) == 19 for a in b)
    assert b[0][5] == "СП 30.13330.2020 табл. А.2 п.1.6" and b[0][8] == b[0][9] == b[0][14] == "28,26" and not b[0][13]
    assert b[3][5] == "Норма задана в проекте" and b[3][13] == "3" and not b[3][14]
    assert (b[-1][1], b[-1][8], b[-1][13], b[-1][14]) == ("ИТОГО", "59,7", "3", "56,7")


def test_every_norm_has_a_clause(env):
    assert set(water_forms.CLAUSE) == {a["name"] for a in env.norms.v("consumers")} and len(set(water_forms.CLAUSE.values())) == len(water_forms.CLAUSE)


def test_water_files(env, tmp_path):
    from openpyxl import load_workbook
    p, t = mixed(env)
    water_forms.xlsx(p, t, tmp_path / "a.xlsx")
    ws = load_workbook(tmp_path / "a.xlsx")["Баланс"]
    row = next(r for r in ws.iter_rows() if r[1].value == "ИТОГО")
    assert row[8].value == pytest.approx(59.7) and row[14].value == pytest.approx(56.7)
    for w in ("flows", "balance"):
        water_forms.docx(water_forms.make(p, t, w), tmp_path / f"{w}.docx")
    assert "Городская канализация" in words(tmp_path / "balance.docx") and "Безвозвратные потери" in words(tmp_path / "flows.docx")


def test_no_hot_water_gives_one_section(env):
    p = env.load("none")
    r = env.run(p)
    assert [a.title for a in water_forms.make(p.on(r.data), r.x["water"], "flows").flows if a.kind == "head"] == ["Холодная вода"]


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
