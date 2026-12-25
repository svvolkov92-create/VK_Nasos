"""Обвязка по плану: фитинги, опоры, материалы и потери меняются вместе с местом агрегатов и доходят до насосов и спецификации."""
from collections import Counter
from math import ceil

import pytest
from conftest import ROOT, Env

from vkcore import docs, piping, room, sheet
from vkcore import hydraulics as HY
from vkcore.project import Project
from vkcore.why import why


@pytest.fixture(scope="module")
def e():
    v = Env()
    yield v
    v.db.close()


def big(e, name="two", **ps):
    p = e.load(name, True)
    p.data["room"].update(l=9.0, w=6.0, h=3.0)
    p.data["ps"].update(ps)
    return p


def count(pl, kind):
    return sum(a.qty for a in pl.bom if a.kind == kind)


def tubes(e, mat="Сталь оцинкованная"):
    return [HY.pipe_from(a) for a in e.db.items("pipe") if a["mat"] == mat]


def bare(e, links, ends, mat="Сталь оцинкованная", insul=True, l=12.0, w=12.0, h=3.0):          # noqa: E741
    """Одно дерево труб без агрегатов: линии из точки (1, 1, 1) в точки ends."""
    pl = room.Plan(l, w, h, [], [], room.Opening("door", "Дверь", "E", 5.0, w=0.9, h=2.1), links)
    t = piping.Tree("a", "В0", [piping.Node((1.0, 1.0, 1.0))])
    pl.trees = [t]
    for i, b in enumerate(ends):
        piping.grow(t, i, b, 2.5, [], [])
    f = piping.Fitter(pl, mat, tubes(e, mat), {}, e.norms, insul)
    f.tree(t)
    pl.parts, pl.bom = f.parts, f.bom()
    return pl, f, t


# ---------------------------------------------------------------- сеть и фитинги
def test_one_line_by_hand(e):
    """Подъём на 1,5 м, 6 м и 4 м под потолком, спуск на 1,5 м: 13 м трубы, 3 отвода."""
    pl, f, t = bare(e, [room.Link("a", "b", "В0", 50, "", 0.003, 0.003)], [(7.0, 5.0, 1.0)])
    assert pl.pipes() == {("В0", 50): pytest.approx(13.0)}
    assert count(pl, "elbow") == 3 and count(pl, "tee") == 0
    p = next(a for a in tubes(e) if a.dn == 50)
    v = HY.velocity(0.003, p.d)
    assert piping.line(f, t, 0, False) == pytest.approx(HY.friction(p, 0.003) * 13.0 / p.d * v * v / 19.61 + 3 * 0.3 * v * v / 19.61, rel=1e-3)


def test_second_line_taps_into_the_first(e):
    """Вторая линия врезается, а не идёт от начала: тройник, магистраль — своим диаметром, расход на общем куске складывается."""
    a, b = room.Link("a", "b", "В0", 50, "", 0.002, 0.0, 80), room.Link("a", "c", "В0", 40, "", 0.001, 0.0, 80)
    pl, f, t = bare(e, [a, b], [(9.0, 1.0, 1.0), (5.0, 4.0, 1.0)])
    assert pl.pipes() == {("В0", 80): pytest.approx(1.5 + 4.0), ("В0", 50): pytest.approx(4.0 + 1.5), ("В0", 40): pytest.approx(3.0 + 1.5)}
    assert count(pl, "tee") == 1 and count(pl, "reducer") == 1 and count(pl, "elbow") == 3
    n = next(n for n in t.nodes if len(n.links) == 2 and n.up >= 0)
    assert piping.flow_of(pl, n, False) == pytest.approx(0.003)
    assert piping.line(f, t, 0, False) < piping.line(f, t, 0, True) + 1.0


def test_names_follow_material(e):
    ln = [room.Link("a", "b", "В0", 50, "", 0.003)]
    got = {m: bare(e, ln, [(7.0, 5.0, 1.0)], m)[0].bom for m in ("Сталь оцинкованная", "Сталь электросварная", "Полипропилен PP-R SDR6")}
    one = {m: next(a for a in v if a.kind == "elbow") for m, v in got.items()}
    assert one["Сталь оцинкованная"].doc == "ГОСТ 8946-75" and one["Сталь электросварная"].doc == "ГОСТ 17375-2001" and one["Полипропилен PP-R SDR6"].doc == "ГОСТ 32415-2013"


def test_joints_between_devices():
    def n(*row):
        return Counter(a.kind for a in piping.joints(list(row)))
    assert n(("wafer", 65)) == {"flange": 2, "kit": 1}                              # дисковый затвор: два фланца, одна стяжка
    assert n(("flange", 50)) == {"flange": 2, "kit": 2}
    assert n(("flange", 50), ("flange", 50)) == {"flange": 2, "kit": 3}             # между собой — напрямую
    assert n(("thread", 25), ("thread", 25)) == {"union": 2}
    assert n(("flange", 65), ("flange", 50)) == {"flange": 4, "kit": 4}             # разные DN — через кусок трубы


# ---------------------------------------------------------------- опоры
@pytest.mark.parametrize("insul,ln,n", [(True, 10.0, 4), (False, 10.0, 2), (True, 3.0, 1), (True, 0.4, 0)])
def test_hangers_by_table(e, insul, ln, n):
    """DN 50: через 3 м в изоляции и через 5 м без неё."""
    f = piping.Fitter(room.Plan(12, 12, 3, [], [], room.Opening("door", "", "E", 1)), "Сталь оцинкованная", tubes(e), {}, e.norms, insul)
    f.hang((1.0, 5.0, 2.5), (1.0 + ln, 5.0, 2.5), 50)
    assert sum(a.kind == "hanger" for a in f.items) == n == len(f.parts)
    assert f.rods["М8"] == pytest.approx(0.5 * n)


def test_plastic_is_hung_more_often(e):
    f = piping.Fitter(room.Plan(12, 12, 3, [], [], room.Opening("door", "", "E", 1)), "Полипропилен PP-R SDR6", tubes(e, "Полипропилен PP-R SDR6"), {}, e.norms, True)
    assert f.step(50) == 1.4 and f.step(100) == 1.6


def test_low_pipe_stands_on_floor_or_wall(e):
    f = piping.Fitter(room.Plan(12, 12, 3, [], [], room.Opening("door", "", "E", 1)), "Сталь оцинкованная", tubes(e), {}, e.norms, True)
    f.hang((3.0, 0.2, 0.8), (5.0, 0.2, 0.8), 50)
    f.hang((3.0, 5.0, 0.8), (5.0, 5.0, 0.8), 50)
    assert [a.kind for a in f.items] == ["bracket", "stand"]


def test_clash_is_found(e):
    pl = room.Plan(9, 9, 3, [], [], room.Opening("door", "", "E", 1), [room.Link("a", "b", "В0", 50, ""), room.Link("c", "d", "В2", 50, "")])
    for i, (a, b, s) in enumerate((((1.0, 2.0, 2.0), (5.0, 2.0, 2.0), "В0"), ((3.0, 1.0, 2.0), (3.0, 5.0, 2.0), "В2"))):
        pl.trees.append(piping.Tree(s, s, [piping.Node(a), piping.Node(b, 0, {i})], {i: 1}))
    assert [c[:2] for c in piping.clashes(pl, lambda dn: 0.03)] == [("В0", "В2")]
    pl.trees[1].nodes[0].p, pl.trees[1].nodes[1].p = (3.0, 1.0, 2.2), (3.0, 5.0, 2.2)
    assert not piping.clashes(pl, lambda dn: 0.03)


# ---------------------------------------------------------------- всё пересчитывается вместе
def far(e, on):
    """Пожарные насосы рядом с узлом учёта и вводом или в дальнем углу; вывод В2 — на одном и том же месте относительно них."""
    p = big(e)
    p.data["room"].update(l=14.0)
    p.data["fire"]["lines"] = "1"
    room.keep(p, e.run(p).x["room"])
    p.layout["units"]["node"].update(x=1.0, y=0.15, rot=0)
    x = 10.0 if on else 4.5
    p.layout["units"]["fire"].update(x=x, y=1.8, rot=0)
    p.layout["ports"] = {"in1": {"wall": "S", "at": 0.6, "z": 0.8}, "o:fire": {"wall": "N", "at": x + 1.2, "z": 2.4}}
    return e.run(p)


def test_moving_a_unit_changes_pipes_fittings_and_pumps(e):
    a, b = far(e, False), far(e, True)
    pa, pb = a.x["room"], b.x["room"]
    assert sum(pb.pipes().values()) > sum(pa.pipes().values()) + 3
    assert count(pb, "pipe") > count(pa, "pipe") and count(pb, "hanger") > count(pa, "hanger")
    assert pb.loss["fire"].total > pa.loss["fire"].total + 0.5
    ga, gb = (next(g for g in r.groups if g.key == "fire") for r in (a, b))
    assert gb.h - ga.h == pytest.approx(b.x["hint"]["fire"] - a.x["hint"]["fire"], abs=1e-6) and gb.h > ga.h
    assert gb.npsh_a < ga.npsh_a
    assert sheet.extras(big(e), a) != sheet.extras(big(e), b)


@pytest.mark.parametrize("ps", [{}, {"unit": False}, {"n_work": 4}, {"reservoir": "yes"}, {"control": "cascade"}])
def test_calculation_agrees_with_the_plan(e, ps):
    """Напор насосов посчитан с теми потерями, которые даёт план с этими самыми насосами."""
    r = e.run(big(e, **ps))
    for k, v in r.x["hint"].items():
        lo = r.x["room"].loss[k]
        assert v == pytest.approx(ceil(lo.total * 10 - 1e-6) / 10), k
        assert lo.total > 0 and lo.suction < lo.total
    assert {s.title.split(":")[0] for s in r.steps if s.section == "Обвязка насосной"} == {g.sysm for g in r.groups if g.key != "circ"}


def test_same_input_gives_same_result(e):
    a, b = e.run(big(e)), e.run(big(e))
    assert a.x["hint"] == b.x["hint"] and [x.qty for x in a.x["room"].bom] == [x.qty for x in b.x["room"].bom]


def test_own_number_wins_and_no_room_means_assumption(e):
    p = big(e)
    p.set("ps.h_int", 3.5)
    assert set(e.run(p).x["hint"].values()) == {3.5}
    p = e.load("one", True)
    r = e.run(p)
    assert set(r.x["hint"].values()) == {2.0} and any(c.code == "room:size" for c in r.journal) and "room" not in r.x
    p.data["room"].update(l=5.0, w=4.0)
    r = e.run(p)
    assert r.x["hint"]["zone0"] != 2.0 and not any(c.code == "room:size" for c in r.journal)


def test_breakdown_leads_to_the_plan(e):
    r = e.run(big(e))
    part = next(a for a in why(r, "h_fire").parts if a[0] == "Обвязка насосной")
    assert part[1] == r.x["hint"]["fire"] and part[2] == "room"


def test_packaged_unit_brings_its_own_fittings(e):
    a, b = e.run(big(e)).x["room"], e.run(big(e, unit=False)).x["room"]
    assert not a.unit("zone0").tubes and b.unit("zone0").tubes
    assert sum(i.qty for i in b.unit("zone0").items if i.kind == "tee") == 2 * 2                 # три насоса: по два тройника на каждый коллектор
    assert count(b, "kit") > count(a, "kit")
    f = [i for i in a.bom if i.kind == "frame"]
    assert len(f) == 4 and sum("в поставке" in i.note for i in f) == 3 and all(i.mass > 5 for i in f)
    assert not any("в поставке" in i.note for i in b.bom)


def test_every_part_of_the_model_is_in_the_list(e):
    """Что видно в 3D, то и посчитано."""
    pl = e.run(big(e)).x["room"]
    seen, listed = Counter(a.kind for a in pl.parts), {k: count(pl, k) for k in ("hanger", "bracket", "stand", "clip")}
    assert {k: v for k, v in listed.items() if v} == {k: seen[k] for k in listed if seen[k]}
    inner = Counter(i.kind for u in pl.units for i in u.items for _ in range(int(i.qty)))
    assert all(count(pl, k) == seen[k] + inner[k] for k in ("elbow", "tee"))
    assert count(pl, "sleeve") == len(pl.openings)
    assert all(d.solids for d in pl.parts if d.kind in ("elbow", "tee", "hanger"))


# ---------------------------------------------------------------- спецификация и старые проекты
def test_materials_go_to_the_specification(e, tmp_path):
    p = big(e)
    r = e.run(p)
    rows = sheet.spec_rows(r.scheme.spec, sheet.extras(p, r))
    assert any(a[1] == "Трубы, фитинги и крепления в помещении" for a in rows)
    assert {"м", "шт."} == {a[5] for a in rows if a[0]}
    p.pipes = [{"name": "Труба своя", "len": 3.0}]
    r = e.run(p)
    rows = sheet.spec_rows(r.scheme.spec, sheet.extras(p, r))
    assert rows[-1][1] == "Труба своя" and rows[-2][1] == "Трубы, вписанные вручную" and any(c.code == "room:pipes" for c in r.journal)
    p.data["room"]["bom"] = False
    r = e.run(p)
    assert len(sheet.extras(p, r)) == 1
    docs.spec_xlsx(big(e), e.run(big(e)), tmp_path / "s.xlsx")


def test_old_default_becomes_the_plan(e):
    raw = e.load("two", True).to_dict()
    raw["data"]["ps"]["h_int"], raw["meta"]["ps.h_int"] = 2.0, {"status": "допущение", "source": ""}
    assert Project.from_dict(raw).data["ps"]["h_int"] is None
    raw["meta"]["ps.h_int"] = {"status": "задано", "source": ""}
    assert Project.from_dict(raw).data["ps"]["h_int"] == 2.0                    # своё число остаётся


def test_numbers_come_from_the_norms_reference(e):
    d = e.norms.data
    assert d["hang_steel"]["clause"] == "п. 6.1.8, табл. 2" and [50, 5, 3] in d["hang_steel"]["value"]
    assert (ROOT / "data/norms.json").read_text("utf-8").count('"zeta_') == 10


def test_port_snaps_to_the_axis(e):
    p = big(e)
    pl = e.run(p).x["room"]
    u = pl.unit("fire")
    a, b = room.end(pl, "node.out"), room.end(pl, "fire.in")
    u.x += a[0] - b[0] + 0.04
    assert room.align(pl, u, 0.06) and room.end(pl, "fire.in")[0] == pytest.approx(a[0], abs=2e-3)
    assert not room.align(pl, u, 0.0001)
