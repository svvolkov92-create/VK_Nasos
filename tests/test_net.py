"""Участки труб: от тройника или аппарата до следующего, после тройника расход меньше, ничего не обрывается."""
import pytest

from vkcore import info
from vkcore.net import key, pieces

CASES = {
    "two": ("two", {}), "one": ("one", {}), "none": ("none", {}),
    "single": ("two", {"ps.n_work": 1}), "many": ("two", {"ps.n_work": 5, "ps.n_res": 2}),
    "inlets": ("two", {"inlet.count": 2}), "each": ("two", {"inlet.count": 2, "inlet.node": "each"}),
    "tank": ("two", {"ps.reservoir": "yes"}), "zones": ("two", {"fire.zoning": "zones"}), "joint": ("two", {"fire.system": "joint"}),
    "jockey": ("two", {"fire.jockey": True, "fire.heads": True}), "around": ("two", {"ps.bypass": True}), "open": ("two", {"gvs.scheme": "open"}),
    "wt": ("two", {"wt.on": True, "wt.q": 12 / 3600, "wt.dh": 5.0}), "aupt": ("two", {"aupt.on": True, "aupt.q": 0.03, "aupt.h": 30.0}), "line": ("two", {"fire.lines": "1"}),
    "cascade": ("two", {"ps.control": "cascade"}), "strong": ("two", {"tu.h_gar": 75.0, "tu.h_gar_fire": 60.0}), "strong2": ("two", {"tu.h_gar": 75.0, "ps.reservoir": "yes"}),
}


def made(env, name):
    base, fields = CASES[name]
    p = env.load(base)
    for k, v in fields.items():
        p.set(k, v)
    r = env.run(p)
    assert r.scheme
    return p, r


@pytest.mark.parametrize("name", CASES)
def test_sections_are_whole(env, name):
    """Концы участка — тройник, аппарат или выход из чертежа; других обрывов нет, каждый кусок трубы попал ровно в один участок."""
    _, r = made(env, name)
    s = r.scheme
    marks = {key((x, y)) for n, x, y, *_ in s.marks if n in ("STRELKA", "VORONKA")}
    starts = {min((p for g in s.segs if g.mod == m for p in g.pts), key=lambda p: p[0])[0] for m in ("circ", "t3", "t4", "wm0", "wm1") if any(g.mod == m for g in s.segs)}      # узлы под магистралью начинаются с трубы от другой системы
    for a in s.net:
        assert len(a.ends) == 2 and "обрыв" not in a.ends, (a.mod, a.ends, a.note, a.pts)
        for line in a.pts:
            for p in line:
                if a.ends.count("конец трубы") and sum(key(p) == key(q) for b in s.net for g in b.pts for q in g) == 1:
                    outside = key(p) in marks or p[0] <= 6 or p[0] in starts or any(abs(p[0] - e.x) < 31 and abs(p[1] - e.y) < 15 and e.block in ("PRIYAMOK", "REZERVUAR", "VODOPODG") for e in s.els)
                    inline = any(abs(p[1] - e.y) < 9 and abs(p[0] - e.x) < 9 for e in s.els)
                    assert outside or inline, (name, a.mod, p)
    assert sum(len(a.pts) for a in s.net) == len(pieces(s))


@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("mode", ["q", "qf"])
def test_balance_in_tees(env, name, mode):
    """Входит не больше, чем расходится; за тройником расход меньше, если ни одна труба не помечена как запасная или закрытая."""
    _, r = made(env, name)
    at = {}
    for a, b, g in pieces(r.scheme):
        for p in (a, b):
            at.setdefault(key(p), []).append(g)
    tees = [gs for gs in at.values() if len(gs) > 2]
    assert tees
    for gs in tees:
        q = sorted((getattr(g, mode) or 0.0 for g in gs), reverse=True)
        if mode == "qf" and not q[0] or any(g.note for g in gs):
            continue
        if mode == "qf":                                       # у трубы без пожарного расхода при пожаре идёт обычный
            q = sorted((g.qf or g.q or 0.0 for g in gs), reverse=True)
        assert q[0] <= sum(q[1:]) + 1e-9, (name, [(g.mod, g.q, g.qf) for g in gs])
        assert mode == "qf" or q[1] < q[0] or not q[0] or q[2] == 0, (name, [(g.mod, g.q) for g in gs])


def test_flow_goes_down_along_main(env):
    """Пример: ввод 4,24 — за первой зоной 2,70 (+ пожар), к пожарным насосам воды без пожара нет."""
    _, r = made(env, "two")
    x0 = min(p[0] for g in r.scheme.segs if g.mod == "zone0" for p in g.pts if p[1] == 0)
    col = [a for a in r.scheme.net if a.mod == "inlet" and a.sysm == "В0" and all(p[1] == 0 for g in a.pts for p in g) and a.pts[0][0][0] > x0 - 1e-6]
    assert [(round((a.q or 0) * 1e3, 2), round((a.qf or 0) * 1e3, 2)) for a in col] == [(2.70, 8.50), (0, 5.80)]
    z = [a for a in r.scheme.net if a.mod == "zone0" and a.sysm == "В1.1"]
    tail = next(a for a in z if sorted(a.ends) == ["конец трубы", "тройник"])
    assert tail.q == pytest.approx(r.zones[0].cold.q_s) and tail.q < r.zones[0].q
    title, rows = info.pipe(r, tail)
    d = dict(rows)
    assert title == "Трубопровод В1.1 DN50" and d["Участок"] == "тройник — конец трубы" and d["Расход"].startswith("1,40 л/с")
    back = next(a for a in z if a.note.startswith("расход при включении"))
    assert back.q == pytest.approx(r.groups[0].q / 2)


def test_three_zones_do_not_add_up(env):
    """Расход двух зон из трёх меньше суммы: приборы работают не одновременно."""
    from vkcore.schema import new_zone
    p = env.load("two")
    p.data["zones"].append({**new_zone(3), "floors": "19–27", "z": 79.1, "z_low": 55.1, "h_c": 6.5, "h_h": 7.5})
    p.data["consumers"].append({**p.data["consumers"][0], "zone": 3})
    r = env.run(p)
    q = r.x["q_set"]
    z = [a.q for a in r.zones]
    assert max(z[1], z[2]) < q[frozenset({1, 2})] < z[1] + z[2] and q[frozenset({0, 1, 2})] == r.x["q_in"]
