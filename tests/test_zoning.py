"""Зоны по этажам, подсказки быстрого старта, вставка потребителей, варианты, группы арматуры, три насоса."""
import pytest

from vkcore import docs, paste, select, variants, zoning
from vkcore.project import Project


def names(env):
    return [a["name"] for a in env.norms.data["consumers"]["value"]]


def test_split_and_merge(env):
    p = env.load("two")
    assert zoning.bounds(p.data) == [9, 18]
    p.elements["zone1.sv"] = {"title": "x", "model": "М"}
    zoning.split(p, [6, 18])
    a, b = p.data["zones"]
    assert (a["floors"], a["z"], a["z_low"]) == ("1–6", 16.1, 1.1) and (b["floors"], b["z"], b["z_low"]) == ("7–18", 52.1, 19.1)
    assert [c["u"] for c in p.data["consumers"]] == [270, 270]             # число зон то же — людей не трогаем
    zoning.split(p, [6, 12, 18])
    assert [c["u"] for c in p.data["consumers"]] == [180, 180, 180] and p.data["zones"][2]["h_c"] == b["h_c"] and env.run(p).ok
    zoning.split(p, [18])
    assert len(p.data["zones"]) == 1 and [c["u"] for c in p.data["consumers"]] == [540] and not p.elements
    assert env.run(p).ok


def test_quick_start(env):
    """Семь ответов — и расчёт без пропусков; подсказки применяются и больше не предлагаются."""
    p = Project()
    assert "число этажей" in zoning.tips(p, env.norms)[0].title
    for k, v in {"bld.floors": 18, "bld.flats": 216, "tu.h_gar": 40.0, "tu.h_gar_fire": 35.0, "gvs.scheme": "closed", "bld.z_pump": -3.0}.items():
        p.set(k, v)
    p.data["zones"][0]["h_c"] = 5.5
    zoning.set_people(p, zoning.people(216), names(env)[0])
    t = zoning.tips(p, env.norms)
    assert t[0].title == "Две зоны: этажи 1–9, 10–18" and t[1].title == "Пожарный водопровод: струй 2" and not t[1].button
    t[0].do(p)
    assert not zoning.tips(p, env.norms)[0].button and [c["u"] for c in p.data["consumers"]] == [270, 270]
    r = env.run(p)
    assert r.ok and not r.missing and len(r.groups) >= 3
    zoning.set_people(p, 600, names(env)[0])
    assert [c["u"] for c in p.data["consumers"]] == [300, 300]
    p.set("bld.flats", 500)
    zoning.tips(p, env.norms)[2].do(p)
    assert p.data["inlet"]["count"] == 2
    p.set("bld.floors", 5)
    t = zoning.tips(p, env.norms)
    assert t[0].title == "Одна зона" and t[1].title == "Пожарный водопровод не нужен" and t[1].button == "Убрать"


def test_paste(env):
    n = names(env)
    got = paste.rows("Помещение\tКол-во\tЗона\r\nКвартиры 1–9 эт.\t270\t1\r\nОфис\t24\t1\r\nМагазин\t6\t2\r\nИтого\t300\t\r\n", n, [1, 2])
    assert [(a.u, a.zone, a.sure) for a in got] == [(270, 1, True), (24, 1, True), (6, 2, False)]
    assert got[0].type == n[0] and got[1].type.startswith("Административное") and got[2].type.startswith("Магазин")
    got = paste.rows("Кафе\t1 188\t12\nПарикмахерская\t3", n, [1])
    assert (got[0].u, got[0].n, got[0].type) == (1188, 12, "Предприятие питания, блюда в зале") and got[1].u == 3
    assert paste.rows("", n, [1]) == [] and paste.rows("нечто непонятное\t5", n, [1])[0].sure is False
    p = env.load("two")
    paste.add(p, got)
    assert len(p.data["consumers"]) == 4 and p.data["consumers"][2]["name"] == "Кафе" and env.run(p).ok


def test_variants(env, tmp_path):
    p = env.load("two")
    before = p.to_dict()["data"]
    c = variants.compare(p, "ps.n_work", env.norms, env.db, env.rules)
    assert p.to_dict()["data"] == before and c["now"] == 1 and c["heads"][1] == "2 раб."
    rows = {a[0]: a[1:] for a in c["rows"]}
    assert rows["Насосы зоны 1"][:3] == ["Антарус MLV 10-4, 1,5 кВт × 2", "Антарус MLV 10-3, 1,1 кВт × 3", "Антарус MLV 3-6, 0,55 кВт × 4"]
    assert rows["Мощность всех двигателей"][:3] == ["20,0 кВт", "20,9 кВт", "17,6 кВт"]
    variants.take(p, c, 2, "меньше мощность")
    assert p.data["ps"]["n_work"] == 3 and p.variants[0]["chosen"] == 2
    q = Project.from_dict(p.to_dict())
    assert q.variants == p.variants
    from docx import Document
    out = tmp_path / "п.docx"
    r = env.run(q)
    docs.protocol(q.on(r.data), r, env.root / "data/templates", out)
    d = Document(str(out))
    assert any("меньше мощность" in a.text for a in d.paragraphs) and any("MLV 3-6" in c.text for t in d.tables for row in t.rows for c in row.cells)
    c = variants.compare(p, "pref.pump", env.norms, env.db, env.rules)
    assert {"Антарус", "Wilo"} <= set(c["heads"])


def test_families(env):
    """Серия сразу на всю группу, замена изготовителя, своя марка, очистка."""
    p = env.load("two")
    r = env.run(p)
    fs = {f.block: f for f in select.families(r)}
    assert len(fs["KRAN"].els) == 29 and fs["MANOMETR"].title == "Манометры" and "SCHETCHIK" in fs
    ss = select.series(fs["KLAPAN_OBR"], env.db.items)
    assert ss[0][2] == max(s[2] for s in ss) and {m for m, _, _ in ss} == {"Danfoss", "DN.ru", "Ридан"}
    n = select.put_series(p.elements, fs["KLAPAN_OBR"], ss[0][0], ss[0][1], env.db.items)
    assert n == ss[0][2]
    r = env.run(p)
    f = next(f for f in select.families(r) if f.block == "KLAPAN_OBR")
    assert f.done == n and f.marks == [f"{ss[0][0]} {ss[0][1]}"]
    assert all(select.series_of(e.model) == ss[0][1] and e.model.endswith(f"DN{e.dn:g}") for e in f.els if e.model)
    select.put_own(p.elements, f, "Завод", "19ч21бр")
    r = env.run(p)
    f = next(f for f in select.families(r) if f.block == "KLAPAN_OBR")
    assert f.done == len(f.els) and {e.maker for e in f.els} == {"Завод"} and f.els[0].model == f"19ч21бр DN{f.els[0].dn:g}"
    p.elements[f.els[0].key]["note"] = "у стены"
    assert select.clear_family(p.elements, f) == len(f.els) and list(p.elements) == [f.els[0].key]
    assert not any(e.model for e in next(f for f in select.families(env.run(p)) if f.block == "KLAPAN_OBR").els)
    assert select.series(next(f for f in select.families(r) if f.block == "MANOMETR"), env.db.items)[0][:2] == ("Росма", "ТМ-510Р")


@pytest.mark.parametrize("name", ["two", "one"])
def test_top3(env, name):
    p = env.load(name)
    r = env.run(p)
    for q in r.positions.values():
        if q.kind == "pump":
            t = select.top3(q)
            assert 1 <= len(t) <= 3 and t[0].head == "Выбор программы" and len({a.o.rec["model"] for a in t}) == len(t) and all(a.plus or a.minus for a in t)
    q = r.positions["zone0"]
    p.selection["zone0"] = dict(next(o for o in q.options if o.ok and o.rec["maker"] == "Wilo").rec)
    t = select.top3(env.run(p).positions["zone0"])
    assert t[0].head == "Выбран вами" and t[1].head == "Выбор программы"
