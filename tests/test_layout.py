"""Горизонтальное построение схемы: магистрали внизу, установки рядом над ними, обводные линии."""
import pytest
from test_station import make

from vkcore.project import Project
from vkcore.scheme import LIFT, LOW, STEP, STEP_F


def seg(s, mod, y):
    """Горизонтальные куски модуля на высоте y."""
    return [g for g in s.segs if g.mod == mod and all(abs(p[1] - y) < 1e-6 for p in g.pts)]


def joined(s, a, b):
    """Есть ли путь по трубам и арматуре между двумя точками."""
    from vkcore.net import key, outlet, pieces
    from vkcore.ugo import SYMS
    near: dict = {}

    def link(p, q):
        near.setdefault(key(p), set()).add(key(q))
        near.setdefault(key(q), set()).add(key(p))
    for p, q, _ in pieces(s):
        link(p, q)
    for p, q in s.gaps:
        link(p, q)
    for e in s.els:
        if SYMS[e.block].length:
            link((e.x, e.y), outlet(e))
    todo, seen = [key(a)], {key(a)}
    while todo:
        for k in near.get(todo.pop(), ()):
            if k not in seen:
                seen.add(k)
                todo.append(k)
    return key(b) in seen


def test_units_stand_side_by_side(env):
    """Группы идут слева направо, насосы в группе — в ряд на одной высоте, поток в ветви снизу вверх."""
    r = env.run(make(env, "station"))
    s = r.scheme
    m = {a.key: a.rect for a in s.mods}
    order = [m[k] for k in ("zone0", "zone1", "fire")]
    assert all(a[2] < b[0] for a, b in zip(order, order[1:], strict=False))
    for key, step in (("zone0", STEP), ("zone1", STEP), ("fire", STEP_F)):
        ps = [e for e in s.els if e.key.startswith(key + ".") and e.block == "NASOS"]
        assert len({round(e.y, 3) for e in ps}) == 1 and all(e.rot == 90 for e in ps)
        assert [round(b.x - a.x, 3) for a, b in zip(ps, ps[1:], strict=False)] == [step] * (len(ps) - 1)
        assert s.el(f"{key}.1.v1").y < ps[0].y < s.el(f"{key}.1.chk").y < s.el(f"{key}.1.v2").y


def test_two_mains_feed_both_ends(env):
    """Две магистрали В0: каждая установка берёт воду с обеих, между ними — перемычка с затвором, перед пожарной частью — секционные затворы."""
    r = env.run(make(env, "station"))
    s = r.scheme
    assert {"ring", "main.s1", "main.s2"} <= {e.key for e in s.els}
    for key in ("zone0", "zone1", "fire"):
        ys = {p[1] for g in s.segs if g.mod == key for p in g.pts}
        assert 0.0 in ys and LOW in ys, key
        assert s.el(key + ".sv") and s.el(key + ".sv2")
    assert len(s.gaps) >= 3                                    # стояки от нижней магистрали проходят мимо верхней с разрывом
    assert s.el("main.s1").x < s.el("fire.sv").x and s.el("main.s1").x > s.el("zone1.sv2").x


def test_single_main(env):
    p = env.load("one")
    s = env.run(p).scheme
    assert not {"ring", "main.s1", "zone0.sv2"} & {e.key for e in s.els} and not any(p_[1] == LOW for g in s.segs if g.mod.startswith("zone") for p_ in g.pts)


@pytest.mark.parametrize("case", ["two", "station", "one line", "apt", "one", "com"])
def test_bypass_goes_around_pumps(env, case):
    """Обводная линия начинается до насосов и кончается после них: если убрать все насосы, вода всё равно доходит."""
    r = env.run(make(env, case))
    s = r.scheme
    for g in r.groups:
        key = g.key
        if key == "circ" or key.startswith("jockey"):
            continue
        bv, chk = s.el(key + ".bv"), s.el(key + ".bchk")
        assert bv and chk and bv.y < chk.y and bv.rot == chk.rot == 90, key          # обратный клапан открывается вверх, к сети
        s2 = env.run(make(env, case)).scheme
        s2.els = [e for e in s2.els if not e.block.startswith("NASOS")]
        out = s.el(key + ".1.v2")
        assert joined(s2, (s.el(key + ".1.v1").x, LIFT), (out.x, out.y)), key
        s2.els = [e for e in s2.els if not e.key.startswith(key + ".b")]
        assert not joined(s2, (s.el(key + ".1.v1").x, LIFT), (out.x, out.y)) or case in ("station", "apt", "one line"), key          # там есть ещё линия от патрубков ГМ-80


def test_everything_is_connected(env):
    """От первого ввода по трубам можно дойти до каждого насоса и каждого вывода."""
    for case in ("two", "two inlets", "reservoir", "each", "station", "wt", "one line"):
        s = env.run(make(env, case)).scheme
        a = s.el("in1.v0")
        for e in s.els:
            if e.kind == "pump" and not e.key.startswith("circ"):
                assert joined(s, (a.x, a.y), (e.x, e.y)), (case, e.key)


def test_heads_feed_suction_and_pressure(env):
    """Патрубки ГМ-80 подключены и к насосам, и мимо них, с обратными клапанами."""
    r = env.run(make(env, "station"))
    s = r.scheme
    assert {"fire.gdv", "fire.gdc", "fire.gsv", "fire.gsc", "fire.sc", "fire.sc2"} <= {e.key for e in s.els}
    assert s.el("fire.gsc").rot == -90 and s.el("fire.gdc").rot == 0


def test_no_bypass_after_reservoir(env):
    r = env.run(make(env, "reservoir"))
    assert not any(e.key.endswith((".bv", ".bchk")) and not e.key.startswith("in") for e in r.scheme.els)
    c = next(c for c in r.journal if c.code == "ps:bypass")
    assert c.level == "сообщение"


def test_old_project_gets_bypass_and_loses_old_shifts(env):
    raw = env.load("two").to_dict()
    raw["program"] = "0.12.0"
    raw["data"]["ps"]["bypass"] = False
    raw["shifts"] = {"m:zone1": [15.0, 3.0], "c:in1.f": [1.0, 1.0], "s:ind": [2.0, 0.0]}
    p = Project.from_dict(raw)
    assert p.data["ps"]["bypass"] is True and p.data["fire"]["bypass"] is True and p.shifts == {"s:ind": [2.0, 0.0]}
    raw["program"] = "0.13.0"
    q = Project.from_dict(raw)
    assert q.data["ps"]["bypass"] is False and "m:zone1" in q.shifts


def test_same_pumps_in_scheme_and_room(env):
    """Арматура ветвей в модели — та же и в том же порядке, что на схеме."""
    p = env.load("two", True)
    r = env.run(p)
    s, pl = r.scheme, r.x["room"]
    for key in ("zone0", "zone1", "fire"):
        u = pl.unit(key)
        for i in range(1, 3):
            line = [e.key for e in s.els if e.line == f"{key}.{i}" and e.block not in ("MANOMETR", "DATCHIK")]
            assert [k for k in u.keys if k in line] == line


def test_gauge_letters_stay_upright_on_risers(env, tmp_path):
    """Прибор на стояке стоит сбоку, но буквы и позиция в нём — друг над другом, как у обычного."""
    import ezdxf

    from vkcore import dxf, sheet
    p = env.load("two")
    r = env.run(p)
    f = tmp_path / "a.dxf"
    dxf.write(sheet.compose(p, r), f)
    seen = 0
    for i in ezdxf.readfile(f).modelspace().query("INSERT"):
        if i.dxf.name == "VK_MANOMETR" and i.dxf.rotation:
            a = {t.dxf.tag: (t.dxf.align_point, t.dxf.rotation) for t in i.attribs}
            (t, r0), (q, r1) = a["TAG"], a["POS"]
            assert r0 == r1 == 0 and abs(t.x - q.x) < 1e-6 and t.y > q.y and abs(t.x - i.dxf.insert.x - 10) < 1e-6
            seen += 1
    assert seen >= 8
