"""Каталог, выпуск 3: приборы, дренажные насосы, пожарное оборудование и то, как они подбираются."""
import re

import pytest
from test_station import make

from vkcore import select
from vkcore.units import M3H


def filled(e, case, **more):
    p = make(e, case)
    for k, v in more.items():
        p.set(k.replace("__", "."), v)
    r = e.run(p)
    select.fill_empty(p.elements, r, e.db.items)
    return p, e.run(p)


def test_only_bespoke_positions_stay_empty(env):
    """Без марки остаётся то, что по заданию смежников, по данным изготовителя или без исходных данных."""
    _, r = filled(env, "two")
    left = {r.scheme.el(a.keys[0]).block for a in r.scheme.spec if not r.scheme.el(a.keys[0]).model}
    assert left == {"SCHETCHIK", "BAK", "NASOS"}


def test_fire_regulator_has_a_range(env):
    _, r = filled(env, "two")
    e = r.scheme.el("fire.prv")
    rec = next(a for a in env.db.items("prv") if a["model"] == e.model)
    assert rec["pmin"] <= e.params["set"] / select.M_BAR <= rec["pmax"] and rec["qmin"] <= e.params["q"] / M3H <= rec["qmax"]


def test_instruments_match_what_they_measure(env):
    _, r = filled(env, "station")
    recs = {(a["maker"], a["model"]): a for a in env.db.items("kip")}
    seen = set()
    for e in r.scheme.els:
        if e.kind != "kip":
            continue
        a, q = recs[e.maker, e.model], e.params
        seen.add(q["itype"])
        assert a["itype"] == q["itype"], e.key
        if "range" in q:
            assert a["pmax"] == pytest.approx(q["range"] * 10)
        if q.get("at"):
            assert a["pmin"] <= q["at"] / select.M_BAR <= a["pmax"]
        if q.get("top"):
            assert q["top"] / select.M_BAR <= a["pmax"]
        if q["itype"] == "расходомер":
            assert a["dn"] == e.dn and a["qmin"] <= q["q"] / M3H <= a["qmax"]
    assert seen == {"манометр", "реле давления", "датчик давления", "датчик температуры", "расходомер"}


def test_drain_pump_by_curve(env):
    p, r = filled(env, "two")
    e = r.scheme.el("drain.p")
    assert not e.model and all(o.ok for o in select.candidates(env.db.items("drain"), e))      # без подачи и напора — все, выбирает инженер
    p, r = filled(env, "two", room__drain_q=6 * M3H, room__drain_h=8.0)
    e = r.scheme.el("drain.p")
    rec = next(a for a in env.db.items("drain") if a["model"] == e.model)
    assert dict(map(tuple, rec["qh"]))[6] >= 8 and rec["maker"] == e.maker
    assert "по опросному листу" not in e.note
    p, r = filled(env, "two", room__drain_q=60 * M3H, room__drain_h=30.0)
    assert not r.scheme.el("drain.p").model
    assert all(a["maker"] != "Wellmix" for a in env.db.items("pump"))                            # в хозяйственные группы дренажные не попадают


def test_fire_parts(env):
    _, r = filled(env, "apt")
    assert r.scheme.el("fire.gm1").model.startswith("ГМ-80")
    items = env.db.items("fire")
    assert {a["ftype"] for a in items} == {"узел управления", "головка"} and all(a.get("xi") for a in items if a["ftype"] == "узел управления")


def test_curves_scale_with_stages(env):
    """Перенос таблиц DAB проверяется физикой: напор на одну ступень у серии одинаков."""
    by = {}
    for a in env.db.items("pump"):
        m = re.fullmatch(r"NKV (\d+)/(\d+)", a["model"])
        if m:
            by.setdefault(m[1], []).append([h / int(m[2]) for _, h in a["qh"]])
    assert len(by) == 7
    for rows in by.values():
        for col in zip(*rows, strict=True):
            assert max(col) - min(col) < 0.09 * max(col) + 0.1


def test_new_records_name_their_source(env):
    for k in ("pump", "drain", "kip", "fire", "prv", "flex", "valve", "evalve", "check", "filter", "tank"):
        for a in env.db.items(k):
            assert a["source"] and str(a["url"]).startswith("http") and not a["verified"], a["model"]
            if a.get("qh"):
                q = [t[0] for t in a["qh"]]
                assert q == sorted(set(q))


def test_series_of_new_marks():
    for model, s in (("ТМ-510Р 0–1,0 МПа", "ТМ-510Р"), ("MBS4003R 0–16 бар", "MBS4003R"), ("ПД100-ДИ1,6-171-0,5", "ПД100-ДИ-171-0,5"), ("WAV16-300", "WAV16"), ("С101-R 2–16 бар DN50", "С101-R 2–16 бар"), ("Питерфлоу РС50-36", "Питерфлоу РС"),
                     ("УУ-С100/1,6В-ВФ.О4 «Прямоточный-100»", "УУ-С/1,6В-ВФ.О4 «Прямоточный»"), ("NRV EF DN40", "NRV EF"), ("WAV-100", "WAV")):
        assert select.series_of(model) == s


def test_shipped_update_brings_new_kinds(env, tmp_path):
    from vkcore.equipdb import EquipDB
    d = EquipDB(tmp_path / "own.sqlite")
    d.con.execute("PRAGMA user_version = 2")
    n = d.update_from(env.root / "data/equipment.sqlite")
    assert n > 300 and d.items("drain") and d.items("fire") and d.items("kip")
    d.close()
