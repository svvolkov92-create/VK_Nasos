"""Чертёж: совпадение со спецификацией, отсутствие наложений, DXF открывается и содержит блоки с атрибутами."""
from itertools import combinations

import ezdxf
import pytest

from vkcore import dxf, sheet
from vkcore.ugo import SYMS

CASES = {
    "two": ("two", {}), "one": ("one", {}), "none": ("none", {}),
    "two inlets": ("two", {"inlet.count": 2}), "reservoir": ("two", {"tu.direct_ban": True}),
    "wt": ("two", {"wt.on": True, "wt.q": 12 / 3600, "wt.dh": 8.0, "wt.q_wash": 3 / 3600}),
    "open gvs": ("two", {"gvs.scheme": "open"}), "aupt": ("two", {"aupt.on": True, "aupt.q": 0.01, "aupt.h": 30.0}),
    "all": ("two", {"inlet.count": 2, "wt.on": True, "wt.q": 12 / 3600, "wt.dh": 3.0, "aupt.on": True, "aupt.q": 0.01, "aupt.h": 30.0, "ps.n_work": 3, "ps.control": "cascade"}),
    "each": ("two", {"inlet.count": 2, "inlet.node": "each"}),
    "station": ("two", {"inlet.count": 2, "fire.heads": True, "fire.jockey": True, "ps.bypass": True, "fire.n_pk": 36}),
    "one line": ("two", {"fire.lines": "1", "fire.heads": True, "ps.unit": False}),
    "fire zones": ("two", {"inlet.count": 2, "fire.zoning": "zones", "fire.jockey": True, "zone0": {"z_pk": 25.35, "z_pk_low": 1.35, "h_pk_net": 3.0}, "zone1": {"z_pk": 52.35, "z_pk_low": 28.35, "h_pk_net": 4.0}}),
    "apt": ("two", {"inlet.count": 2, "fire.system": "aupt", "fire.heads": True, "aupt.on": True, "aupt.q": 0.012, "aupt.h": 60.0, "fire.jockey": True}),
    "aupt uu off": ("two", {"aupt.on": True, "aupt.q": 0.01, "aupt.h": 30.0, "aupt.uu": False}),
    "com": ("two", {"gvs.meter": "pick", "ps.bypass": True, "zone0": {"use": "com", "meter": True}}),
    "com reservoir": ("two", {"tu.direct_ban": True, "inlet.count": 2, "zone1": {"use": "com", "meter": True}}),
    "electro": ("two", {"inlet.count": 2, "aupt.on": True, "aupt.q": 0.03, "aupt.h": 30.0}),
    "net heads": ("two", {"tu.h_gar_fire": 90.0, "fire.heads": True}),
    "zone prv": ("one", {"ps.control": "cascade", "fire.on": False, "zone0": {"z": 13.1, "z_low": 7.1, "h_c": 2.0, "h_h": 2.0, "floors": "3–5"}}),
    "net prv": ("none", {"tu.h_gar": 55.0, "tu.h_max": 60.0}),
    "no fire pumps": ("one", {"fire.on": True, "fire.jets": 1, "fire.z_pk": 4.35, "fire.h_net": 1.0, "fire.jet_h": 6.0}),
}


@pytest.fixture(params=list(CASES))
def case(request, env):
    name, ch = CASES[request.param]
    p = env.load(name)
    for k, v in ch.items():
        if k.startswith("zone"):
            p.data["zones"][int(k[4:])].update(v)
        else:
            p.set(k, v)
    r = env.run(p)
    assert r.ok, [c.title for c in r.journal if c.level == "ошибка"]
    return p, r


def hit(a, b, eps=0.05):
    return a[0] < b[2] - eps and b[0] < a[2] - eps and a[1] < b[3] - eps and b[1] < a[3] - eps


def seg_rect(a, b, r, eps=0.05):
    """Горизонтальный или вертикальный отрезок задевает прямоугольник."""
    return min(a[0], b[0]) < r[2] - eps and max(a[0], b[0]) > r[0] + eps and min(a[1], b[1]) < r[3] - eps and max(a[1], b[1]) > r[1] + eps


def test_no_overlaps(case):
    _, r = case
    s = r.scheme
    els = [(e.key, e.rect()) for e in s.els]
    tx = [(t.s, t.rect()) for t in s.txts]
    bad = [(a[0], b[0]) for a, b in combinations(els, 2) if hit(a[1], b[1])]
    bad += [(a[0], b[0]) for a, b in combinations(tx, 2) if hit(a[1], b[1])]
    bad += [(a[0], b[0]) for a in els for b in tx if hit(a[1], b[1])]
    bad += [("труба", b[0]) for g in s.segs for p, q in zip(g.pts, g.pts[1:], strict=False) for b in tx if seg_rect(p, q, b[1])]
    bad += [("рамка", b[0]) for g in s.lines if g.layer == "GRANITSA" for p, q in zip(g.pts, g.pts[1:], strict=False) for b in tx if seg_rect(p, q, b[1])]
    # труба не проходит сквозь чужой элемент (своя кончается на его границе или у бака и прибора касается точки подключения)
    bad += [("труба", k) for g in s.segs for p, q in zip(g.pts, g.pts[1:], strict=False) for k, b in els if seg_rect(p, q, b, 0.2) and SYMS[s.el(k).block].length]
    assert not bad


def test_spec_matches_drawing(case, tmp_path):
    p, r = case
    f = tmp_path / "a.dxf"
    dxf.write(sheet.compose(p, r), f)
    doc = ezdxf.readfile(f)
    assert not doc.audit().errors
    count: dict[str, int] = {}
    marks: dict[str, set] = {}
    for ref in doc.modelspace().query("INSERT"):
        a = {t.dxf.tag: t.dxf.text for t in ref.attribs}
        if a.get("POS"):
            count[a["POS"]] = count.get(a["POS"], 0) + 1
            marks.setdefault(a["POS"], set()).add(a.get("MARKA", ""))
    assert count == {s.pos: int(s.qty) for s in r.scheme.spec}
    for s in r.scheme.spec:
        e = r.scheme.el(s.keys[0])
        assert marks[s.pos] == {e.model}


def test_dxf_layers_and_text(case, tmp_path):
    p, r = case
    f = tmp_path / "a.dxf"
    pages = sheet.compose(p, r)
    dxf.write(pages, f)
    doc = ezdxf.readfile(f)
    assert set(dxf.LAYERS) <= {a.dxf.name for a in doc.layers}
    texts = [t.dxf.text for t in doc.modelspace().query("TEXT")]
    assert any("Водомерный узел" in t for t in texts) and any(p.data["obj"]["code"] == t for t in texts)
    assert not [t for t in texts if set(t) & set("²³×–—−°≤≥")]
    assert len(doc.layouts) - 1 == len(pages)
    # всё внутри рамки листа
    s, pg = r.scheme, pages[0]
    x0, y0, x1, y1 = s.bounds()
    assert x0 + pg.shift[0] >= 20 and x1 + pg.shift[0] <= pg.w - 5 and y0 + pg.shift[1] >= 5 and y1 + pg.shift[1] <= pg.h - 5


def test_edit_scheme(env):
    p = env.load("two")
    before = len(env.run(p).scheme.els)
    p.elements["zone0.tank"] = {"removed": True}
    p.elements["in1.f"] = {"model": "ФМФ-40", "maker": "Завод", "mass": 12.0}
    p.added.append({"key": "add1", "after": "in1.chk", "block": "MANOMETR", "name": "Манометр дополнительный"})
    r = env.run(p)
    assert len(r.scheme.els) == before and r.scheme.el("add1") and not r.scheme.el("zone0.tank")
    row = next(s for s in r.scheme.spec if "in1.f" in s.keys)
    assert row.model == "ФМФ-40" and row.mass == 12


def test_custom_layers(env, tmp_path):
    p = env.load("none")
    f = tmp_path / "a.dxf"
    dxf.write(sheet.compose(p, env.run(p)), f, names={"VK_V1": {"name": "ВК_В1", "color": 5, "lw": 50}})
    lay = ezdxf.readfile(f).layers.get("ВК_В1")
    assert lay.color == 5 and lay.dxf.lineweight == 50


def test_wanted_format(env):
    p = env.load("none")
    assert sheet.compose(p, env.run(p), "А2")[0].fmt == "А2"
    assert sheet.compose(p, env.run(p))[0].fmt == "А3"
