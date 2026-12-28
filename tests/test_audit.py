"""Аудит 0.6.0: нормы по действующей редакции, доставка исправлений в базу пользователя, резервуар, подпор пожарных насосов."""
import json

import pytest

from vkcore import docs, sheet
from vkcore.norms import Norms, fire_height, jet_height, jets_by_norm
from vkcore.project import ASSUMED, Project
from vkcore.rules import Rules
from vkcore.scheme import overlaps
from vkcore.units import LS


def codes(r, level=None):
    return {c.code for c in r.journal if level is None or c.level == level}


def row(env, name):
    return next(a for a in env.norms.v("consumers") if a["name"].startswith(name))


# ---------------------------------------------------------------- нормы
def test_consumer_norms_of_current_edition(env):
    """СП 30.13330.2020 в редакции 17.01.2025, табл. А.2: часовые нормы спортзала — 4,5 и 9 л, а не 50 и 100."""
    for name, want in (("Спортзал с душем", (50, 25, 4.5, 2.5)), ("Спортзал, спортсмены", (100, 51, 9, 4.3)), ("Бассейн, спортсмены", (100, 51, 9, 4.3)), ("Школа с душами", (10, 2.5, 3.1, 0.85)), ("Прачечная механизированная", (75, 21.3, 0, 0))):
        a = row(env, name)
        assert (a["qu"], a["qu_h"], a["qhr"], a["qhr_h"]) == want
    # физика: за час на человека не уходит больше суточной нормы
    assert all(a["qhr"] <= a["qu"] + 1e-9 and a["qhr_h"] <= max(a["qu_h"], 0) + 1e-9 for a in env.norms.v("consumers"))


def test_jets_by_height_and_seats(env):
    t = env.norms.v("jets")
    assert jets_by_norm(t, "Ф1.3", 11, None, False) == 0
    assert jets_by_norm(t, "Ф1.3", 11, None, False, 34.0) == 1                  # 11 высоких этажей: решает высота
    assert jets_by_norm(t, "Ф1.3", 11, None, True, 34.0) == 2
    assert jets_by_norm(t, "Ф1.3", 16, None, False, 50.5) == 2
    assert jets_by_norm(t, "Ф4.3", 10, None, False, 30.0) == 1
    assert [jets_by_norm(t, "Ф2.1", 2, None, False, None, n) for n in (None, 300, 301)] == [2, 2, 4]


def test_jet_height(env):
    t = env.norms.v("jet_h_min")
    assert [jet_height(t, "Ф1.3", h) for h in (30, 50, 50.1)] == [6, 6, 8] and [jet_height(t, "Ф4.3", h) for h in (50, 51)] == [6, 16]
    assert fire_height({"height": None, "floors": 18, "floor_h": 3.0}) == 52.5
    p = env.load("two")
    r = env.run(p)
    assert r.data["fire"]["jet_h"] == 8 and r.data["fire"]["q_jet"] == pytest.approx(2.9 * LS) and "fire:jeth" not in codes(r)
    p.set("fire.jet_h", 6.0)
    c = next(c for c in env.run(p).journal if c.code == "fire:jeth")
    assert c.level == "ошибка" and c.fix == "fire.jet_h"
    p.set("bld.height", 49.0)
    assert "fire:jeth" not in codes(env.run(p))


def test_old_project_takes_norm_jet(env):
    """В проектах до 0.6.0 струя 6 м стояла по умолчанию. Нетронутое значение теперь берётся по норме, заданное — остаётся."""
    raw = env.load("two").to_dict()
    raw["data"]["fire"].update(jet_h=6.0, q_jet=0.0026)
    raw["meta"].update({"fire.jet_h": {"status": ASSUMED, "source": ""}, "fire.q_jet": {"status": ASSUMED, "source": ""}})
    assert Project.from_dict(raw).data["fire"]["jet_h"] is None and env.run(Project.from_dict(raw)).data["fire"]["jet_h"] == 8
    raw["meta"]["fire.jet_h"]["status"] = "задано"
    assert Project.from_dict(raw).data["fire"]["jet_h"] == 6.0


def test_two_inlets_by_flats(env):
    p = env.load("one")
    p.set("bld.flats", 400)
    assert "inlet:flats" not in codes(env.run(p))
    p.set("bld.flats", 401)
    assert "inlet:flats" in codes(env.run(p), "предупреждение")
    p.set("inlet.count", 2)
    assert "inlet:flats" not in codes(env.run(p))


# ---------------------------------------------------------------- исправления доходят до базы пользователя
def test_corrected_norms_reach_old_base(env, tmp_path):
    f = tmp_path / "norms.json"
    old = json.loads((env.root / "data/norms.json").read_text("utf-8"))
    rows = old["consumers"]["value"]
    for a in rows:
        if a["name"] == "Спортзал с душем":
            a.update(qhr=50.0, qhr_h=25.0)                                      # так было в поставке 0.4–0.5
        if a["name"].startswith("Школа с душами"):
            a.update(qu=16.0, qu_h=5.0, qhr=3.3, qhr_h=1.2)                     # правка пользователя: такой записи в поставке не было
    old["consumers"]["verified"] = old["h_free"]["verified"] = True
    old["h_free"]["value"] = 18                                                 # и это его число
    f.write_text(json.dumps(old, ensure_ascii=False), "utf-8")
    n = Norms.load(f)
    got = {a["name"]: a for a in n.v("consumers")}
    assert got["Спортзал с душем"]["qhr"] == 4.5 and next(a for k, a in got.items() if k.startswith("Школа с душами"))["qhr"] == 3.3
    assert not n.data["consumers"]["verified"] and n.v("h_free") == 18 and n.data["h_free"]["verified"]


def test_corrected_rules_reach_old_base(env, tmp_path):
    f = tmp_path / "rules.json"
    rows = json.loads((env.root / "data/rules.json").read_text("utf-8"))
    for a in rows:
        if a["action"] == "drain":
            a.update(result="Дренажный насос и опорожнение", enabled=False)     # правило поставки 0.1–0.5, выключенное пользователем
        if a["action"] == "bypass":
            a["result"] += " (своё)"
    f.write_text(json.dumps(rows, ensure_ascii=False), "utf-8")
    got = Rules.load(f).rows
    d = next(a for a in got if a["action"] == "drain")
    assert "резервный" in d["result"] and d["enabled"] is False and len(got) == len(rows)
    assert all(a["result"].endswith("(своё)") for a in got if a["action"] == "bypass")


# ---------------------------------------------------------------- резервуар и подпор
def test_reservoir_two_suction_lines(env):
    """СП 30.13330.2020, п. 13.24: не меньше двух всасывающих линий; у пожарных насосов вторая идёт отдельно."""
    for name, over in (("two", {}), ("one", {}), ("two", {"fire.on": False}), ("two", {"inlet.count": 2, "fire.n_pk": 6})):
        p = env.load(name)
        p.set("ps.reservoir", "yes")
        for k, v in over.items():
            p.set(k, v)
        r = env.run(p)
        s = r.scheme
        assert s.el("res.v1") and s.el("res.v2") and not overlaps(s), (name, over)
        assert r.x["fire_lines"] == 2 or not r.x["fire_zones"]


def test_direct_zone_bypasses_reservoir(env):
    """Зона, которой хватает напора сети, берёт воду до резервуара, иначе она осталась бы без давления."""
    p = env.load("two")
    for k, v in {"ps.reservoir": "yes", "tu.h_gar": 66.0, "tu.h_max": 70.0}.items():
        p.set(k, v)
    r = env.run(p)
    s = r.scheme
    assert not r.zones[0].pumped and r.zones[1].pumped and not overlaps(s)
    res, v = s.el("res"), s.el("zone0.v1")
    feed = [g for g in s.segs if g.mod == "zone0" and g.pts[0][0] == g.pts[-1][0] < res.x and g.pts[0][1] == 0 and g.pts[-1][1] == pytest.approx(v.y)]
    assert feed, "труба к зоне 1 должна отходить левее резервуара"
    assert s.el("zone0.pg").params["h"] > 50


def test_reservoir_switch(env):
    p = env.load("two")
    p.set("tu.direct_ban", True)
    assert env.run(p).x["reservoir"]
    p.set("ps.reservoir", "no")
    r = env.run(p)
    assert not r.x["reservoir"] and "ps:reservoir" in codes(r, "предупреждение")
    q = env.load("none")                                                        # насосов нет — ставить не перед чем
    q.set("ps.reservoir", "yes")
    assert not env.run(q).x["reservoir"]


def test_ban_covers_fire_pumps(env):
    """Хоз.-питьевых насосов нет, пожарные есть: запрет прямого отбора касается и их."""
    p = env.load("one")
    for k, v in {"fire.on": True, "tu.h_gar": 68.0, "tu.h_max": 70.0, "tu.h_gar_fire": 25.0, "fire.z_pk": 25.35, "fire.h_net": 4.0, "tu.direct_ban": True}.items():
        p.set(k, v)
    r = env.run(p)
    assert not r.zones[0].pumped and r.x["fire_pumped"] and r.x["reservoir"]


def test_fire_suction_is_checked(env):
    p = env.load("two")
    p.set("tu.h_gar_fire", 18.0)
    r = env.run(p)
    assert 0 < r.x["h_in_fire"] < 10 and "fire:rest" in codes(r, "предупреждение")
    p.set("tu.h_gar_fire", 5.0)
    r = env.run(p)
    c = next(c for c in r.journal if c.code == "fire:rest")
    assert r.x["h_in_fire"] < 0 and c.level == "ошибка" and c.fix == "ps.reservoir"
    p.set("ps.reservoir", "yes")
    assert "fire:rest" not in codes(env.run(p))


def test_cascade_pump_reaches_stop_pressure(env):
    p = env.load("one")
    r = env.run(p)
    g = r.groups[0]
    p.set("ps.p_low", g.dead - g.h - 1)
    assert "zone0:stop" not in codes(env.run(p))
    p.set("ps.p_low", g.dead - g.h + 3)
    c = next(c for c in env.run(p).journal if c.code == "zone0:stop")
    assert c.level == "предупреждение" and c.fix == "ps.p_low"


def test_zone_tolerance():
    from vkcore.select import off_zone
    assert off_zone(0.46) == off_zone(1.19) == off_zone(None) == 0 and off_zone(0.4) == 0.1 and off_zone(1.3) > 0


def test_one_note_when_fire_needs_zones(env):
    p = env.load("two")
    p.set("fire.z_pk", 100.0)
    got = codes(env.run(p))
    assert "fire:zones" in got and "fire:static" not in got


# ---------------------------------------------------------------- состав и задания
def test_two_drain_pumps(env):
    r = env.run(env.load("two"))
    row_ = next(a for a in r.scheme.spec if "drain.p" in a.keys)
    assert row_.qty == 2 and "1 раб. + 1 рез." in row_.note


def test_tasks_follow_fire_station_rules(env):
    p = env.load("two")
    r = env.run(p)
    t = {k: dict((a, v) for a, _, v in rows) for k, rows in docs.tasks(p, r).items()}
    assert t["ЭОМ"]["dr.n"] == "1 / 1" and t["ЭОМ"]["fire.c"].startswith("I ") and t["ЭОМ"]["zone0.c"].startswith("III")          # 4,24 л/с < 5
    assert "+35" in t["ОВ"]["t"] and "п. 12.11" in t["АР"]["sep"] and "п. 12.14" in t["АК"]["tel"]
    p.data["consumers"][0]["u"] = p.data["consumers"][1]["u"] = 600
    r = env.run(p)
    assert r.x["q_in"] > 5 * LS and dict((a, v) for a, _, v in docs.tasks(p, r)["ЭОМ"])["zone0.c"].startswith("II ")


def test_heat_loss_hint(env):
    p = env.load("two")
    p.set("gvs.q_ht", None)
    c = next(c for c in env.run(p).journal if c.code == "circ:none")
    assert "30–40 %" in c.hint and "кВт" in c.hint


def test_relayout_keeps_other_sheets(env):
    """При протяжке мышью перерисовывается только первый лист."""
    p = env.load("two")
    r = env.run(p)
    a = sheet.compose(p, r)
    b = sheet.compose(p, r, a[0].fmt, a[1:])
    assert len(b) == len(a) and b[1:] == a[1:] and [t.s for t in b[0].txts] == [t.s for t in a[0].txts]


# ---------------------------------------------------------------- 0.6.1: много насосов и числа вне пределов
def test_many_pumps_are_drawn(env):
    """Было: больше пяти рабочих насосов программа молча считала пятью."""
    p = env.load("two")
    for n in (6, 8, 10):
        p.set("ps.n_work", n)
        r = env.run(p)
        drawn = [e for e in r.scheme.els if e.key.startswith("zone0.") and e.kind == "pump"]
        assert r.groups[0].n_work == n and len(drawn) == n + 1 and not r.wrong and not overlaps(r.scheme) and sheet.compose(p, r)


def test_scheme_fits_with_most_pumps(env):
    """Четыре зоны по 10 + 3 насоса и зонный В2: чертёж большой, но он есть."""
    import copy
    p = env.load("two")
    for k, v in {"ps.n_work": 10, "ps.n_res": 3, "fire.zoning": "zones"}.items():
        p.set(k, v)
    for n in (3, 4):
        z, c = copy.deepcopy(p.data["zones"][-1]), copy.deepcopy(p.data["consumers"][-1])
        z["n"] = c["zone"] = n
        p.data["zones"].append(z)
        p.data["consumers"].append(c)
        pg = sheet.compose(p, env.run(p))[0]
        x0, y0, x1, y1 = pg.scheme.bounds()
        assert x1 - x0 < pg.w - 25 and y1 - y0 < pg.h - 20


def test_out_of_range_value_is_reported(env):
    p = env.load("two")
    p.set("ps.n_work", 12)
    r = env.run(p)
    g = r.wrong[0]
    assert g.key == "ps.n_work" and g.used == "не больше 10" and "12" in g.hint and r.groups[0].n_work == 10
    assert "in:ps.n_work" in codes(r, "ошибка") and not r.missing
    p.set("ps.n_work", 0)
    assert env.run(p).wrong[0].used == "не меньше 1"


def test_every_data_file_is_packed(env):
    """Файл в data, которого нет в сборке, ломает установленную программу, а тесты из исходников этого не видят. icon.png программа не читает: в сборку идёт icon.ico."""
    spec = (env.root / "installer/vk.spec").read_text("utf-8")
    assert [f.name for f in (env.root / "data").iterdir() if f"\"{f.name}\"" not in spec and f.name not in ("examples", "icon.png")] == []
