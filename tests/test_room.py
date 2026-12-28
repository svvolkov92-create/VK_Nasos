"""Компоновка помещения: габариты, расстановка, проходы, правки мышью, лист плана."""
import copy
import json

import pytest
from conftest import ROOT, Env

from vkcore import room, sizes
from vkcore.project import Project
from vkcore.sheet import compose


@pytest.fixture(scope="module")
def e():
    v = Env()
    yield v
    v.db.close()


def plan(e, p):
    r = e.run(p)
    return room.make(p, r, e.norms, e.db.items)


def norm(pl):
    return [a for a in pl.problems if a.level == "norm"]


def big(e, name="two", ln=9.0, w=6.0):
    p = e.load(name, True)
    p.data["room"].update(l=ln, w=w, h=3.0)
    return p


# ---------------------------------------------------------------- габариты
def test_every_pump_of_the_base_has_a_size(e):
    data = sizes.shipped()
    for a in e.db.items("pump"):
        g = sizes.pump(a, a.get("dn") or 40, a.get("n"))
        assert a["model"] in data["pumps"], a["model"]
        assert 0.1 <= g.l <= 1.0 and 0.1 <= g.w <= 0.9 and 0.1 <= g.h <= 2.5, a["model"]
        assert 0 <= g.axis < g.h and 0 <= g.motor < g.h, a["model"]
        assert g.source


def test_sizes_from_catalogs():
    data = sizes.shipped()["pumps"]
    assert data["TD80-29G/2"][:3] == [400, 318, 683]            # CNP: монтажная длина, ширина, высота
    assert data["RV 80-350/2"][0] == 440 and data["RV 80-350/2"][2] == 757
    assert data["MLV 20-5"][2] == 983 and data["MLV 10-6"][2] == 813
    assert data["Helix V 2205"][0] == 300 and data["Helix V 2205"][2] == 1114


def test_own_size_in_the_base_wins():
    g = sizes.pump({"model": "MLV 20-5", "size": "L=500, B=400, H=1200 мм"}, 50, 5.5)
    assert (g.l, g.w, g.h, g.exact) == (0.5, 0.4, 1.2, True)
    g = sizes.pump({"model": "неизвестный"}, 50, 5.5)
    assert not g.exact and g.h > 0.8


# ---------------------------------------------------------------- расстановка
@pytest.mark.parametrize("name", ["two", "one", "none"])
def test_auto_layout_keeps_all_passages(e, name):
    p = e.load(name, True)
    p.data["room"].update(l=None, w=None, h=None)
    pl = plan(e, p)
    assert pl.auto_size and not pl.unplaced and not norm(pl)
    assert all(u.placed for u in pl.units)


def test_units_do_not_overlap_and_stay_inside(e):
    pl = plan(e, big(e))
    us = pl.units
    for i, a in enumerate(us):
        x0, y0, x1, y1 = a.rect
        assert x0 >= -1e-6 and y0 >= -1e-6 and x1 <= pl.l + 1e-6 and y1 <= pl.w + 1e-6
        for b in us[i + 1:]:
            assert room.gap(a.rect, b.rect) >= 0


def test_fire_unit_stands_a_meter_from_walls(e):
    pl = plan(e, big(e))
    assert min(room.sides(pl, pl.unit("fire").rect).values()) >= 1.0 - 1e-6


def test_circulation_stands_in_itp_by_default(e):
    p = big(e)
    pl = plan(e, p)
    assert {"circ", "gvs0"} <= {k for k, _ in pl.off}
    p.layout = {"units": {"circ": {"off": False}}}
    assert plan(e, p).unit("circ").placed
    p.layout = {"units": {"zone0": {"off": True}}}
    pl = plan(e, p)
    assert pl.unit("zone0") is None and not any("zone0" in a.a + a.b for a in pl.links)


def test_small_room_says_what_does_not_fit(e):
    pl = plan(e, big(e, ln=3.0, w=2.5))
    assert pl.unplaced and any("не помещается" in a.text for a in pl.problems)


def test_length_of_the_unit_grows_with_pumps(e):
    p = big(e)
    a = plan(e, p).unit("zone0").l
    p.data["ps"]["n_work"] = 4
    b = plan(e, p).unit("zone0").l
    assert b - a == pytest.approx(0.6, abs=0.1)                # две штуки с шагом 0,3 м


def test_separate_pumps_are_set_with_norm_gaps(e):
    p = big(e, ln=12.0, w=8.0)
    p.data["ps"]["unit"] = False
    pl = plan(e, p)
    xs = room.pitch(50, 0.3, False, 4, room.Rules(e.norms, True))
    d = [b - a for a, b in zip(xs, xs[1:], strict=False)]
    assert d == pytest.approx([0.55, 1.0, 0.55])               # парами: 0,25 м внутри, 0,7 м вокруг
    assert room.pitch(125, 0.5, False, 2, room.Rules(e.norms, True))[1] == pytest.approx(0.25 + 1.5)
    assert pl.unit("zone0").l > 1.5


# ---------------------------------------------------------------- проверка мест, заданных рукой
def moved(e, key, x, y, rot=0, **kw):
    p = big(e, **kw)
    pl = plan(e, p)
    room.keep(p, pl)
    p.layout["units"][key].update(x=x, y=y, rot=rot)
    return p, plan(e, p)


def test_manual_place_is_kept_and_others_do_not_jump(e):
    p = big(e)
    was = plan(e, p)
    room.keep(p, was)
    p.layout["units"]["fire"]["x"] += 0.3
    now = plan(e, p)
    for u in was.units:
        v = now.unit(u.key)
        assert (v.x, v.y, v.rot) == (pytest.approx(u.x + (0.3 if u.key == "fire" else 0)), pytest.approx(u.y), u.rot)
    p.data["ps"]["n_work"] = 3                                 # пересчёт мест не сбивает
    assert plan(e, p).unit("fire").x == now.unit("fire").x


def test_overlap_wall_and_passage_are_reported(e):
    p, pl = moved(e, "zone0", 0.0, 0.0)
    room.keep(p, pl)
    p.layout["units"]["zone1"].update(x=0.1, y=0.1, rot=0)
    assert any("стоят друг на друге" in a.text and {"zone0", "zone1"} == set(a.keys) for a in plan(e, p).problems if a.level == "clash")
    _, pl = moved(e, "zone0", -0.5, 1.0)
    assert any("выходит за стену" in a.text for a in pl.problems if a.level == "clash")
    _, pl = moved(e, "fire", 0.4, 2.0)
    a = next(a for a in norm(pl) if a.keys == ["fire"])
    assert "0,4 м" in a.text and "СП 10.13130.2020, п. 12.16" in a.ref


def test_gap_between_pump_groups(e):
    p = big(e, ln=12.0, w=8.0)
    pl = plan(e, p)
    room.keep(p, pl)
    a = pl.unit("zone0")
    p.layout["units"]["zone0"].update(x=1.0, y=5.0, rot=0)
    p.layout["units"]["zone1"].update(x=1.0 + a.l + 0.8, y=5.0, rot=0)
    f = next(f for f in norm(plan(e, p)) if set(f.keys) == {"zone0", "zone1"})
    assert "проход 0,8 м, нужно 1 м" in f.text and "13.22" in f.ref and f.line


def test_two_meters_in_front_of_the_panel(e):
    p = big(e)
    pl = plan(e, p)
    room.keep(p, pl)
    p.layout["units"]["panel"].update(x=3.0, y=0.0, rot=0)
    p.layout["units"]["fire"].update(x=2.7, y=1.5, rot=0)
    assert any("перед ним ближе 2 м" in a.text for a in norm(plan(e, p)))


def test_meter_height_and_fire_motor(e):
    p = big(e)
    p.layout = {"units": {"node": {"z": 1.8}}}
    assert any("счётчик на высоте" in a.text and "12.5" in a.ref for a in norm(plan(e, p)))
    p.layout = {"units": {"node": {"z": 1.2}}}
    assert not norm(plan(e, p))


def test_door_warnings_are_tips(e):
    p = big(e, "one")
    p.data["room"]["door_w"] = 0.7
    pl = plan(e, p)
    t = [a for a in pl.problems if "через дверь" in a.text]
    assert t and all(a.level == "tip" for a in t)


def test_inlet_pulls_the_meter_unit(e):
    """Ввод на другой стене — узел учёта встаёт ближе к нему, пока инженер ничего не двигал."""
    def far(wall, at):
        p = big(e)
        p.layout = {"ports": {"in1": {"wall": wall, "at": at}}}
        pl = plan(e, p)
        a, b = room.end(pl, "in1"), room.end(pl, "node.in")
        return abs(a[0] - b[0]) + abs(a[1] - b[1])
    assert far("W", 5.0) < 3.0 and far("E", 5.0) < 3.0


def test_forget_places_again(e):
    p = big(e)
    was = [(u.key, u.x, u.y, u.rot) for u in plan(e, p).units]
    room.keep(p, plan(e, p))
    p.layout["units"]["fire"].update(x=0.0, l=1.9)
    p.layout["ports"] = {"in1": {"wall": "S", "at": 0.4, "z": 0.3}, "o:fire": {"wall": "S", "at": 5.0, "z": 2.0}}
    room.forget(p)
    assert p.layout["units"]["fire"] == {"l": 1.9} and list(p.layout["ports"]) == ["in1"]
    p.layout["units"]["fire"].clear()
    assert [(u.key, u.x, u.y, u.rot) for u in plan(e, p).units] == was


def test_turn_and_flip_move_the_ports(e):
    u = room.Unit("a", "А", "pumps", 2.0, 1.0, 1.0, x=1.0, y=1.0, ports={"in": (0.0, 0.2, 0.5)})
    assert u.world(u.ports["in"]) == (1.0, 1.2, 0.5)
    u.rot = 90
    assert u.dims == (1.0, 2.0) and u.world(u.ports["in"]) == pytest.approx((1.8, 1.0, 0.5))
    u.rot = 180
    assert u.world(u.ports["in"]) == pytest.approx((3.0, 1.8, 0.5))
    u.rot = 270
    assert u.world(u.ports["in"]) == pytest.approx((1.2, 3.0, 0.5))
    u.rot, u.flip = 0, True
    assert u.world(u.ports["in"]) == (3.0, 1.2, 0.5)


def test_routes_join_ports_and_lengths_count_shared_pipe_once(e):
    pl = plan(e, big(e))
    assert {r.name for r in pl.routes} >= {"Ввод водопровода", "К насосам В1.1", "К насосам В2"}
    for r in pl.routes:
        for a, b in zip(r.pts, r.pts[1:], strict=False):
            assert sum(abs(a[i] - b[i]) > 1e-3 for i in range(3)) <= 1, r.name          # только прямые углы
    assert sum(pl.pipes().values()) == pytest.approx(sum(r.length for r in pl.routes), abs=0.02)


@pytest.mark.parametrize("change", [{"inlet": {"count": 2}}, {"inlet": {"count": 2, "node": "each"}}, {"tu": {"direct_ban": True}}, {"fire": {"jockey": True}}, {"fire": {"on": False}}, {"fire": {"system": "joint"}}, {"fire": {"zoning": "zones"}},
                                    {"ps": {"n_work": 10, "n_res": 3}}, {"ps": {"unit": False}}, {"wt": {"on": True, "q": 0.002, "dh": 5.0}}, {"gvs": {"scheme": "open"}}, {"gvs": {"scheme": "none"}}, {"gvs": {"place": ""}}, {"room": {"pit": False}}, {"room": {"pit_size": "1,2 х 0,8 м"}},
                                    {"bld": {"z_meter": 0.0}}, {"ps": {"axis": 0.0}}, {"room": {"l": 1.0, "w": 1.0}}, {"room": {"l": None, "w": 3.0}}])
def test_any_project_gives_a_plan(e, change):
    p = e.load("two", True)
    p.data["room"].update(l=None, w=None)
    for g, vs in change.items():
        p.data[g].update(vs)
    pl = plan(e, p)
    assert pl and pl.l > 0 and pl.w > 0
    if "room" not in change or "l" not in change["room"]:
        assert not pl.unplaced, pl.unplaced
        assert not norm(pl), [a.text for a in norm(pl)]
    if change.get("fire", {}).get("jockey"):
        assert any(u.kind == "tank" for u in pl.units)
    if change.get("bld"):
        assert "node" in {k for k, _ in pl.off}


def test_empty_project_has_a_plan(e):
    pl = plan(e, Project())
    assert pl is None or pl.l > 0


# ---------------------------------------------------------------- проект и лист
def test_layout_is_saved_and_dropped_for_a_new_object(e, tmp_path):
    p = big(e)
    p.layout = {"units": {"fire": {"x": 1.0, "y": 1.0, "rot": 90}}, "door": {"wall": "N", "at": 1.0}}
    p.save(tmp_path / "a.vkproj")
    assert Project.load(tmp_path / "a.vkproj").layout == p.layout
    assert p.as_new_base().layout == {}
    raw = json.loads((tmp_path / "a.vkproj").read_text("utf-8"))
    del raw["layout"]
    assert Project.from_dict(raw).layout == {}                 # проект прежней версии


def test_layout_makes_documents_old_only_when_they_use_it(e):
    p = big(e)
    p.data["room"].update(l=None, w=None)
    h = p.input_hash()
    p.layout = {"units": {"fire": {"x": 1.0, "y": 1.0}}}
    assert p.input_hash() == h
    p.data["room"]["sheet"] = True
    h = p.input_hash()
    p.layout = {"units": {"fire": {"x": 2.0, "y": 1.0}}}
    assert p.input_hash() != h


def test_sheet_is_an_option(e):
    p = big(e)
    r = e.run(p)
    assert "План" not in [a.tab for a in compose(p, r)]
    p.data["room"]["sheet"] = True
    r = e.run(p)
    pg = compose(p, r)[-1]
    assert pg.tab == "План"
    txt = " ".join(t.s for t in pg.txts)
    assert "Экспликация" in txt and "9000" in txt and "6000" in txt and "Насосы В1.1" in txt and "М 1:75" in txt
    assert all(20 <= x <= 415 and 5 <= y <= 292 for ln in pg.lines if ln.layer == "RAMKA" for x, y in ln.pts if x > 20.1)
    assert not [c for c in r.journal if c.code == "room:pass"]
    p.layout = {"units": {"fire": {"x": 0.0, "y": 0.0, "rot": 0}}}
    assert [c for c in e.run(p).journal if c.code == "room:pass" and c.page == "room"]


def test_sheet_goes_to_dxf(e, tmp_path):
    import ezdxf

    from vkcore.dxf import write
    p = big(e)
    p.data["room"]["sheet"] = True
    write(compose(p, e.run(p)), tmp_path / "a.dxf")
    assert any("Экспликация" in t.dxf.text for t in ezdxf.readfile(tmp_path / "a.dxf").modelspace().query("TEXT"))


def test_norms_of_the_layout_do_not_ask_for_verification(e):
    """Проходы берутся из справочника, но в журнал расчёта насосов не попадают."""
    p = big(e)
    n = copy.copy(e.norms)
    n.used = set()
    room.make(p, e.run(p), n, e.db.items)
    assert not n.used
    assert (ROOT / "data/sizes.json").exists()


# ---------------------------------------------------------------- подходы и обслуживание
def test_every_unit_can_be_reached(e):
    """Автоматическая расстановка оставляет к каждому агрегату проход 0,7 м от двери."""
    for name, ln, w in (("two", None, None), ("two", 8.0, 5.0), ("one", 6.0, 4.0), ("one", None, None)):
        p = e.load(name, True)
        p.data["room"].update(l=ln, w=w, h=2.8)
        pl = plan(e, p)
        assert pl.walk and {z.key for z in pl.walk.zones} == {u.key for u in pl.units} and all(z.ok for z in pl.walk.zones), (name, ln, [(z.key, z.why) for z in pl.walk.zones if not z.ok])


def test_blocked_way_is_reported(e):
    """Бак загородил проход: до агрегатов за ним от двери не дойти."""
    pl = plan(e, big(e, "one", 6.0, 2.6))
    ru = room.Rules(e.norms, True)
    t = room.Unit("wall", "Ящик", "res", 0.3, pl.w - 0.8, 1.0)
    d = pl.door
    assert d.wall == "E"
    t.x, t.y, t.rot = pl.l - 1.5, 0.4, 0
    t.solids = [room.Solid((0.0, 0.0, 0.0), (0.3, pl.w - 0.8, 1.0))]
    pl.units.append(t)
    pl.walk = room.walk(pl, ru)
    assert not next(z for z in pl.walk.zones if z.key == "node").ok
    bad = [a for a in ru.check(pl) if "от двери не пройти" in a.text]
    assert bad and all(a.level == "norm" and "13.22" in a.ref for a in bad)


def test_low_pipe_across_the_way_is_reported(e):
    from vkcore.piping import Node, Tree
    pl = plan(e, big(e, "one", 6.0, 4.0))
    ru = room.Rules(e.norms, True)
    k = len(pl.links)
    pl.links.append(room.Link("in1", "x", "В0", 65.0, "проба"))
    x = pl.l - 1.4
    pl.trees.append(Tree("x", "В0", [Node((x, 0.0, 0.9)), Node((x, pl.w, 0.9), 0, {k})]))
    z = next(z for z in room.walk(pl, ru).zones if z.key == "node")
    assert not z.ok and "мешают трубы" in z.why and z.ref == "room_under"
    pl.trees[-1].nodes[0].p, pl.trees[-1].nodes[1].p = (x, 0.0, 2.1), (x, pl.w, 2.1)          # под потолком — не мешает
    assert next(z for z in room.walk(pl, ru).zones if z.key == "node").ok


def test_high_valve_and_lift(e):
    p = big(e)
    p.layout = {"units": {"node": {"z": 1.5}}}
    p.data["room"].update(h=1.6)
    text = " ".join(a.text for a in plan(e, p).problems)
    assert "нужна площадка" in text and "чтобы снять его" in text


def test_bypass_is_in_the_unit(e):
    """Обводная линия есть и в модели: арматура, труба, вода по ней не идёт, пока работают насосы."""
    p = big(e)
    u = plan(e, p).unit("zone0")
    assert {"zone0.bv", "zone0.bchk", "zone0.vb1", "zone0.vb2", "zone0.sv2"} <= set(u.keys)
    dry = [s for s in u.streams if s.a[1] != s.b[1] and not s.qf]
    assert len(dry) == 1
    p.data["ps"]["bypass"] = False
    v = plan(e, p).unit("zone0")
    assert "zone0.bv" not in v.keys and v.l < u.l
