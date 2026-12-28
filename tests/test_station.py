"""Узел с общим счётчиком, пожарная насосная, свои узлы учёта, обозначения и водомерная вставка."""
import json
import shutil
from pathlib import Path

import pytest
from test_docs import accept, words
from test_scheme import CASES

from vkcore import docs, insert, paths, sheet
from vkcore.norms import Norms
from vkcore.rules import Rules
from vkcore.units import LS


def make(env, case):
    name, ch = CASES[case]
    p = env.load(name)
    for k, v in ch.items():
        p.data["zones"][int(k[4:])].update(v) if k.startswith("zone") else p.set(k, v)
    return p


def keys(r):
    return {e.key for e in r.scheme.els}


def codes(r):
    return {c.code for c in r.journal}


# ------------------------------------------------------------------ вводы
def test_common_meter(env):
    """Два ввода: по умолчанию один счётчик на перемычке, четыре затвора, мимо него — закрытые задвижки."""
    p = env.load("two")
    p.set("inlet.count", 2)
    r = env.run(p)
    k = keys(r)
    assert "in1.m" in k and "in2.m" not in k and "jumper" not in k
    assert {"in1.va", "in1.vb", "in2.va", "in2.vb", "in1.bv", "in2.bv"} <= k
    assert docs.meters(p, r) == 1
    p.set("inlet.node", "each")
    r = env.run(p)
    assert {"in1.m", "in2.m", "jumper"} <= keys(r) and docs.meters(p, r) == 2


def test_common_electro(env):
    """Счётчик не пропускает пожарный расход — затворы с приводом на обеих линиях."""
    p = env.load("two")
    p.set("inlet.count", 2)
    p.set("aupt.on", True)
    p.set("aupt.q", 0.03)
    p.set("aupt.h", 30.0)
    p.selection["meter"] = next(a for a in env.db.items("meter") if a["model"] == "ВСХНд-40")
    r = env.run(p)
    assert r.x["bypass_electro"] and {"in1.ez", "in2.ez"} <= keys(r)
    eo = dict((k, v) for k, _, v in docs.tasks(p, r)["ЭОМ"])
    assert eo["ez.n"] == "2"


# ------------------------------------------------------------------ пожарная насосная
def test_heads_by_checkbox(env):
    """Головки — только по галочке; если норма их требует, а галочки нет, программа предупреждает."""
    p = env.load("two")
    r = env.run(p)
    assert r.x["q_pk"] / LS < 10 and "fire:heads" not in codes(r) and "fire.gm1" not in keys(r)
    p.set("fire.jets", 5)                                                   # 5 × 2,6 = 13 л/с
    r = env.run(p)
    assert "fire:heads" in codes(r) and "fire.gm1" not in keys(r)
    p.set("fire.heads", True)
    r = env.run(p)
    assert "fire:heads" not in codes(r) and {"fire.gm1", "fire.gm2"} <= keys(r) and "fire.gm3" not in keys(r)


@pytest.mark.parametrize("n, lines, inlets", [(None, 2, False), (11, 1, False), (12, 2, True)])
def test_lines_by_cranes(env, n, lines, inlets):
    p = env.load("two")
    p.set("fire.n_pk", n)
    r = env.run(p)
    assert r.x["fire_lines"] == lines and ("fire.sv2" in keys(r)) == (lines == 2)
    assert ("fire:inlets" in codes(r)) == inlets
    p.set("fire.lines", "1")
    r = env.run(p)
    assert r.x["fire_lines"] == 1 and ("fire:lines" in codes(r)) == (lines == 2)


def test_fire_zones(env):
    p = make(env, "fire zones")
    r = env.run(p)
    a, b = r.x["fire_zones"]
    assert (a.code, b.code) == ("В2.1", "В2.2") and {g.key for g in r.groups} >= {"fire0", "fire1", "jockey0", "jockey1"}
    assert b.h_req - a.h_req == pytest.approx((52.35 - 25.35) + (4.0 - 3.0))
    assert [row[0] for row in sheet.indicators(p, r)][-2:] == ["В2.1", "В2.2"]
    p.data["zones"][1]["z_pk"] = None
    r = env.run(p)                                                         # пусто — берётся этаж диктующего прибора
    assert r.scheme and r.x["fire_zones"][1].z_pk == pytest.approx(52.35) and not r.missing


def test_jockey(env):
    p = env.load("two")
    p.set("fire.jockey", True)
    r = env.run(p)
    g, m = next(g for g in r.groups if g.key == "jockey"), r.x["fire_group"]
    assert g.h == pytest.approx((m.point[1] if m.point else m.h) + 5) and g.q == pytest.approx(0.4 * LS) and g.tank_v == pytest.approx(0.04)
    assert {"fire.j.p", "fire.j.tank"} <= keys(r)


def test_combined_with_sprinklers(env):
    """Совмещённая система: расходы складываются, узлы управления на обеих линиях, отдельного отвода АУПТ нет."""
    p = make(env, "apt")
    r = env.run(p)
    assert r.x["fire_group"].q == pytest.approx(r.x["q_pk"] + 0.012)
    assert {"fire.uu1", "fire.uu2"} <= keys(r) and not any(k.startswith("aupt") for k in keys(r))
    p.set("aupt.on", False)
    r = env.run(p)
    assert r.scheme and [g.key for g in r.missing] == ["aupt.on"]


# ------------------------------------------------------------------ хоз.-питьевые насосы
def test_pump_bypass(env):
    p = env.load("two")
    assert {"zone0.bv", "zone0.bchk", "zone1.bv", "fire.bv", "fire.bchk"} <= keys(env.run(p))          # так принято в схемах мастерской
    p.set("ps.bypass", False)
    assert "zone0.bv" not in keys(env.run(p)) and "fire.bv" in keys(env.run(p))
    p.set("fire.bypass", False)
    assert "fire.bv" not in keys(env.run(p))
    p.set("ps.bypass", True)
    p.set("tu.direct_ban", True)                                           # после резервуара напора ввода нет
    r = env.run(p)
    assert "zone0.bv" not in keys(r)


def test_own_meters(env):
    p = env.load("two")
    was = env.run(p).zones[0].h_req
    p.data["zones"][0].update(use="com", meter=True)
    p.set("gvs.meter", "pick")
    r = env.run(p)
    z = r.zones[0]
    assert {"zone0.wm", "zone0.gm", "zone1.gm"} <= set(r.positions) and "zone1.wm" not in r.positions
    assert z.dh_own > 0 and z.h_req > was
    m = r.scheme.el("zone0.wm.m")
    assert m.model == r.positions["zone0.wm"].chosen.rec["model"] and r.scheme.el("zone0.gvs.m").model
    assert any("нежилые помещения" in t.s for t in r.scheme.txts)


# ------------------------------------------------------------------ листы
def test_legend(env):
    """В таблице — ровно те системы, что есть на схеме, и обозначения из неё."""
    p = env.load("two")
    r = env.run(p)
    items = sheet.legend(p, r.scheme)
    assert [a[1] for a in items if a[0] == "pipe"] == ["В0", "В1.1", "В1.2", "В2", "Т4", "К"]
    blocks = {e.block for e in r.scheme.els}
    assert {a[1] for a in items if a[0] == "sym"} <= blocks | {"VORONKA"}
    pg = sheet.compose(p, r)
    assert any(t.s == "Условные обозначения" for q in pg for t in q.txts)
    p.set("pref.legend", False)
    pg = sheet.compose(p, env.run(p))
    assert not any(t.s == "Условные обозначения" for q in pg for t in q.txts) and any("PG — манометр" in t.s for t in pg[0].txts)


def test_legend_never_grows_sheet(env):
    for name in ("two", "one", "none", "each"):
        p = make(env, name)
        r = env.run(p)
        p.set("pref.legend", False)
        small = sheet.compose(p, r)[0].fmt
        p.set("pref.legend", True)
        assert sheet.compose(p, r)[0].fmt == small


def test_insert_by_hand(env):
    """DN40 на вводе DN65: 70 + 120 + 200 + 50 + 70 + две прокладки по 3 мм."""
    p = env.load("two")
    r = env.run(p)
    i = insert.make(p, r)
    assert (r.x["inlet_pipe"].dn, r.x["meter"]["dn"]) == (65, 40)
    assert i.total == 516
    assert i.mass == pytest.approx(2 * 3.42 + 2 * 0.4 + 0.46 + 2 * 1.96 + 7.8 + 0.19)
    n = {t: q for t, _, q, *_ in i.rows()}
    assert n["Гайка М16"] == 16 and n["Болт М16×60"] == 8 and sum(q for t, q in n.items() if t.startswith("Прокладка")) == 4


def test_bolt_length():
    assert insert.bolt_length(19, 16) == 60                                # два фланца DN50 PN16


def test_insert_any_meter(env):
    """Лист строится для любого счётчика базы, на листе ничего не выходит за рамку."""
    p = env.load("two")
    for pn in (10, 16):
        p.set("pref.pn", pn)
        for m in env.db.items("meter"):
            for dn in (50, 100, 150):
                p.selection["meter"] = m
                p.set("inlet.dn", dn)
                r = env.run(p)
                pg = insert.page(p, r)
                if pg is None:
                    assert m["dn"] not in insert.BOLTS
                    continue
                for ln in pg.lines:
                    assert all(20 <= x <= 415 and 5 <= y <= 292 for x, y in ln.pts), (m["model"], dn)
                i = insert.make(p, r)
                assert (i.total is None) == ("резьб" in m["conn"] or any(a.len is None for a in i.parts))


def test_issue_station(env, tmp_path):
    """Все документы по самым полным составам."""
    for case in ("station", "fire zones", "apt", "com", "electro"):
        p = make(env, case)
        r = env.run(p)
        accept(p, r)
        rec = docs.issue(p, r, env.norms, env.root / "data", tmp_path / case.replace(" ", "_"))
        text = "\n".join(words(f) for f in Path(rec["folder"]).rglob("*.docx"))
        assert "{{" not in text and "None" not in text
        if case == "station":
            assert "ГМ-80" in text and "Жокей-насос" in text and "п. 12.18" in text
        if case == "com":
            assert "Счётчик узла учёта В1.1" in text


# ------------------------------------------------------------------ обновление с прежней версии
def test_old_base(tmp_path):
    """База 0.2.0: новые нормы и правила появляются сами, свои значения остаются; нетронутый текст ПЗ обновляется."""
    ship = paths.data_dir()
    for f in ("norms.json", "rules.json"):
        shutil.copyfile(ship / f, tmp_path / f)
    n = json.loads((tmp_path / "norms.json").read_text("utf-8"))
    del n["heads_q"]
    n["pk_two_lines"]["value"] = 6
    (tmp_path / "norms.json").write_text(json.dumps(n), "utf-8")
    ru = [a for a in json.loads((tmp_path / "rules.json").read_text("utf-8")) if a["action"] != "fire_heads"]
    (tmp_path / "rules.json").write_text(json.dumps(ru), "utf-8")
    norms = Norms.load(tmp_path / "norms.json")
    assert norms.v("heads_q") == 10 and norms.v("pk_two_lines") == 6
    assert any(a["action"] == "fire_heads" for a in Rules.load(tmp_path / "rules.json").rows)
    (tmp_path / "note.txt").write_text("# Свой текст\n", "utf-8")
    paths.seed(tmp_path)
    assert (tmp_path / "note.txt").read_text("utf-8") == "# Свой текст\n"
