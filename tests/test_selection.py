"""Каталог многоступенчатых насосов и арматуры, таблицы подбора, обновление базы, сдвиги мышью, протокол."""
import shutil
import sqlite3
from statistics import median

import ezdxf
import pytest

from vkcore import diff, docs, dxf, info, paths, select, sheet
from vkcore.equipdb import EquipDB
from vkcore.scheme import LOW, overlaps
from vkcore.units import UNITS, parse


def pumps(env, maker):
    return [a for a in env.db.items("pump") if a["maker"] == maker]


# ---------------------------------------------------------------- данные
def test_antarus_tables_consistent(env):
    """Напор на ступень у моделей серии одинаков: ошибка при переписывании таблицы сразу видна."""
    series: dict[str, list] = {}
    for a in pumps(env, "Антарус"):
        assert all(x[1] >= y[1] for x, y in zip(a["qh"], a["qh"][1:], strict=False)) and a["mass"] and a["n"], a["model"]
        t = a["model"].rstrip("Hc").split()[1].split("-")
        if len(t) == 2 and int(t[1]) >= 4:                       # у малых моделей заметно округление каталога
            series.setdefault(a["series"], []).append((a["model"], [h / int(t[1]) for _, h in a["qh"]]))
    assert len(series) == 12
    for name, rows in series.items():
        lim = 0.25 if name.endswith("c") else 0.12                # у MLVc в руководстве напор целыми метрами и грубо на краю кривой
        for i in range(len(rows[0][1])):
            m = median(h[i] for _, h in rows)
            assert all(abs(h[i] / m - 1) < lim for _, h in rows), name


def test_antarus_power_matches_motor(env):
    """Мощность на валу из напора и КПД не больше двигателя: значит, КПД и напор относятся к одной серии."""
    for a in [a for a in pumps(env, "Антарус") if a.get("qn")]:
        assert max(n for _, n in a["qn"]) <= a["n"] * 1.12, a["model"]


def test_wilo_is_approximate(env):
    w = pumps(env, "Wilo")
    assert len(w) > 90 and all(a["approx"] == "да" and "приближённая" in a["source"] and len(a["qh"]) >= 5 for a in w)
    a = next(a for a in w if a["model"] == "Helix V 1606")
    real = {15: 64, 24: 35}                                      # точки с графика изготовителя: приближение не завышает
    from vkcore.pumps import at
    assert all(0.88 * h < at(a["qh"], q) <= h for q, h in real.items())


def test_choice_prefers_exact_curve_in_zone(env):
    p = env.load("two")
    r = env.run(p)
    for k in ("zone0", "zone1", "fire"):
        o = r.positions[k].chosen
        assert o.rec["maker"] == "Антарус" and o.ok and 0.45 < o.metrics["zone"] < 1.15 and o.metrics["eta"] > 0.45
    p.set("pref.pump", "Wilo")
    r = env.run(p)
    assert r.positions["zone1"].chosen.rec["maker"] == "Wilo"
    assert any(c.code == "zone1:approx" for c in r.journal) and r.x["status"][r.scheme.el("zone1.1.p").pos] == "pre"


def test_catalog_update_keeps_users_base(env, tmp_path, monkeypatch):
    """Старая база пользователя получает новые записи один раз; его правки и удаления остаются."""
    f = tmp_path / "base"
    f.mkdir()
    shutil.copy(env.root / "data/equipment.sqlite", f / "equipment.sqlite")
    con = sqlite3.connect(f / "equipment.sqlite")
    con.execute("DELETE FROM equipment WHERE id IN (SELECT rid FROM since)")
    con.execute("DROP TABLE since")
    con.execute("PRAGMA user_version = 0")
    con.execute("DELETE FROM equipment WHERE model = 'ВСХНд-40'")
    con.execute("INSERT INTO equipment(kind, maker, model, mass) VALUES('pump', 'Антарус', 'MLV 10-4', 999)")
    con.commit()
    con.close()
    assert any("оборудование" in t for t in paths.seed(f))
    db = EquipDB(f / "equipment.sqlite")
    ps = db.items("pump")
    assert len(ps) == len(env.db.items("pump")) and next(a for a in ps if a["model"] == "MLV 10-4")["mass"] == 999
    assert not any(m["model"] == "ВСХНд-40" for m in db.items("meter")) and db.items("valve")
    db.delete(next(a for a in ps if a["model"] == "MLV 3-2")["id"])
    db.close()
    assert not any("оборудование" in t for t in paths.seed(f))
    db = EquipDB(f / "equipment.sqlite")
    assert not any(a["model"] == "MLV 3-2" for a in db.items("pump"))
    db.close()


def test_items_cache_sees_changes(env, tmp_path):
    f = tmp_path / "a.sqlite"
    a, b = EquipDB(f), EquipDB(f)
    assert not a.items("valve")
    b.put("valve", {"model": "X"})
    assert [r["model"] for r in a.items("valve")] == ["X"]       # запись из другого окна видна
    a.items("valve")[0]["model"] = "испорчено"
    assert a.items("valve")[0]["model"] == "X"
    a.close()
    b.close()


# ---------------------------------------------------------------- таблицы подбора
def test_candidates(env):
    r = env.run(env.load("two"))
    s = r.scheme
    chk = select.candidates(env.db.items("check"), s.el("in1.chk"))
    assert chk and all(o.ok and o.rec["dn"] == 40 for o in chk) and chk[0].metrics["dh"] < chk[-1].metrics["dh"]
    gate = select.candidates(env.db.items("valve"), s.el("in1.v0"))
    assert [o.rec["model"] for o in gate if o.ok] == ["Гранар KR14 DN65", "30ч39р DN65"] and any("на схеме задвижка" in " ".join(o.reasons) for o in gate if not o.ok)
    flex = select.candidates(env.db.items("flex"), s.el("zone0.vb1"))
    assert any("PN10 ниже PN16" in " ".join(o.reasons) for o in flex)
    assert s.el("drain.p").kind == "drain"                       # дренажный насос из насосов для воды не подбирается


def test_fill_and_status(env):
    p = env.load("two")
    r = env.run(p)
    st = r.x["status"]
    assert set(st) == {a.pos for a in r.scheme.spec} and st[r.scheme.el("in1.chk").pos] == "none"
    n = select.fill_empty(p.elements, r, env.db.items)
    r = env.run(p)
    assert n > 15 and r.x["status"][r.scheme.el("in1.chk").pos] == "pre"
    assert not r.scheme.el("zone0.tank").model                   # объём бака неизвестен — программа не выбирает
    row = next(a for a in r.scheme.spec if "in1.v1" in a.keys)
    assert (row.model, row.maker, row.mass) == ("VT.314 DN40", "VALTEC", 1.717)          # наименьшие потери


def test_marks_follow_diameter_and_count(env):
    """Насосов стало больше: у новых ветвей та же арматура, диаметр изменился — та же серия нового размера."""
    p = env.load("two")
    select.fill_empty(p.elements, env.run(p), env.db.items)
    p.set("ps.n_work", 3)
    r = env.run(p)
    a, b = r.scheme.el("zone0.1.v1"), r.scheme.el("zone0.4.v1")
    assert a.dn == b.dn == 32 and a.model == b.model == "VT.314 DN32"
    chk = r.scheme.el("zone0.1.chk")
    assert r.x["status"][chk.pos] == "old" and any(c.code == "spec:old" for c in r.journal)      # NVD 402 на DN32 нет


# ---------------------------------------------------------------- сдвиги
def test_shift_moves_module_and_reaches_dxf(env, tmp_path):
    p = env.load("two")
    r = env.run(p)
    a, t0 = r.scheme.el("zone1.1.p"), next(t for t in r.scheme.txts if t.id == "c:in1.f")
    p.shifts.update({"m:zone1": [15.0, 0.0], "c:in1.f": [3.0, -4.0], "m:circ": [5.0, 6.0]})
    r2 = env.run(p)
    b, t1 = r2.scheme.el("zone1.1.p"), next(t for t in r2.scheme.txts if t.id == "c:in1.f")
    assert (b.x - a.x, b.y - a.y) == pytest.approx((15, 0)) and r2.scheme.el("circ.1.p").y == pytest.approx(r.scheme.el("circ.1.p").y + 6) and (t1.x - t0.x, t1.y - t0.y) == pytest.approx((3, -4))
    assert {e.key for e in r.scheme.els} == {e.key for e in r2.scheme.els} and not overlaps(r2.scheme)
    f = tmp_path / "a.dxf"
    pg = sheet.compose(p, r2)
    dxf.write(pg, f)
    xs = [(round(i.dxf.insert.x - pg[0].shift[0], 2), round(i.dxf.insert.y - pg[0].shift[1], 2)) for i in ezdxf.readfile(f).modelspace().query("INSERT")]
    assert (round(b.x, 2), round(b.y, 2)) in xs


def test_group_stays_right_of_meter(env):
    """Группу можно подвинуть влево, но не на водомерный узел."""
    p = env.load("two")
    s = env.run(p).scheme
    p.shifts["m:zone0"] = [-500.0, 0.0]
    t = env.run(p).scheme
    assert t.el("zone0.sv").x > max(e.x for e in t.els if e.key.startswith("in1.")) and t.el("zone0.sv").x < s.el("zone0.sv").x


def test_moved_group_stays_on_the_mains(env):
    """Группа поднята и сдвинута: подводы тянутся за ней, оба конца — на магистралях."""
    p = env.load("two")
    p.shifts["m:zone0"] = [9.0, 40.0]
    s = env.run(p).scheme
    mains = {0.0: 0, LOW: 0}
    for key in ("zone0", "zone1", "fire"):
        ends = {(x, y) for g in s.segs if g.mod == key for x, y in g.pts}
        for y in mains:
            x = [a for a, b in ends if b == y]
            assert x, (key, y)
            assert any(g.mod == "inlet" and g.pts[0][1] == g.pts[-1][1] == y and g.pts[0][0] - 1e-6 <= x[0] <= g.pts[-1][0] + 1e-6 for g in s.segs)


def test_overlap_after_shift_reported(env):
    p = env.load("two")
    assert not any(c.code == "layout:overlap" for c in env.run(p).journal)
    p.shifts["m:zone1"] = [-120.0, 0.0]
    assert any(c.code == "layout:overlap" for c in env.run(p).journal)


def test_shift_changes_hash_only_when_present(env):
    p = env.load("two")
    h = p.input_hash()
    p.shifts["s:ind"] = [1.0, 0.0]
    assert p.input_hash() != h
    p.shifts.clear()
    assert p.input_hash() == h


def test_tables_stay_on_sheet(env):
    p = env.load("two")
    p.shifts.update({"s:ind": [9000.0, 9000.0], "s:notes": [-9000.0, -9000.0]})
    pg = sheet.compose(p, env.run(p))[0]
    for m in pg.movs:
        assert m.rect[0] >= 20 and m.rect[1] >= 5 and m.rect[2] <= pg.w - 5 and m.rect[3] <= pg.h - 5


def test_compact(env):
    """Четыре насоса в каждой зоне помещаются на полосе А3×3: таблицы уходят в свободное место."""
    p = env.load("two")
    p.set("ps.n_work", 3)
    r = env.run(p)
    pg = sheet.compose(p, r)[0]
    assert pg.fmt == "А3×3"
    own = [t.rect() for t in pg.txts]
    dx, dy = pg.shift
    for e in r.scheme.els:
        x0, y0, x1, y1 = e.rect()
        assert not any(x0 + dx < b[2] and x1 + dx > b[0] and y0 + dy < b[3] and y1 + dy > b[1] for b in own)


def test_format_from_project(env):
    p = env.load("two")
    p.set("pref.format", "А1")
    assert sheet.compose(p, env.run(p))[0].fmt == "А1"


# ---------------------------------------------------------------- карточка, различия, единицы, протокол
def test_info(env):
    r = env.run(env.load("two"))
    for e in r.scheme.els:
        if e.name:
            assert all(v and "None" not in v for _, v in info.element(r, e))
            info.quick(e)
    for s in r.scheme.net:
        t, rows = info.pipe(r, s)
        assert t.startswith("Трубопровод") and all(v for _, v in rows)
    t, rows = info.pipe(r, next(s for s in r.scheme.net if s.mod == "fire" and s.qf))
    assert dict(rows)["Скорость при пожаре"].endswith("м/с")
    circ = next(s for s in r.scheme.net if s.mod == "circ" and s.q)
    assert "нержавеющая" in dict(info.pipe(r, circ)[1])["Труба"]


def test_changes_in_words(env):
    p = env.load("two")
    a, r1 = p.to_dict(), env.run(p)
    p.set("ps.n_work", 3)
    p.elements["in1.f"] = {"title": "Фильтр", "model": "ФМФ"}
    p.shifts["m:zone1"] = [1.0, 0.0]
    p.data["zones"][0]["z"] = 30.0
    t = diff.changes(a, p.to_dict())
    assert any("Рабочих насосов" in x and "2 → 3" in x for x in t) and "Фильтр: марка ФМФ" in t and "Сдвиг на схеме" in t and any(x.startswith("Зона 1") for x in t)
    assert diff.changes(a, a) == []
    words, keys = info.changes(r1.scheme, env.run(p).scheme)
    assert any("добавлено" in w for w in words) and "zone0.4.p" in keys


def test_parse_units():
    f = UNITS["head"]
    for t, v in {"0,25": 0.25, "2×180+40": 400, "6 бар": 61.183, "0,6 МПа + 2": 63.183, "1 200": 1200, "−2,500": -2.5, "(3+4)/2": 3.5, "007": 7}.items():
        assert parse(t, f, "м") == pytest.approx(v, abs=1e-3)
    assert parse("20 м", f, "МПа") == pytest.approx(0.19613, abs=1e-4)
    for t in ("", "5x", "2+", "1/0", "1e999", "__import__('os')", "True", "9**9"):
        with pytest.raises(ValueError):
            parse(t, f, "м")


def test_protocol(env, tmp_path):
    from docx import Document
    p = env.load("two")
    r = env.run(p)
    f = tmp_path / "п.docx"
    docs.protocol(p, r, env.root / "data/templates", f)
    d = Document(str(f))
    t = "\n".join(q.text for q in d.paragraphs) + "\n".join(c.text for tb in d.tables for row in tb.rows for c in row.cells)
    assert r.positions["zone1"].chosen.rec["model"] in t and "Требуется на группу" in t and "нет марки" in t and "None" not in t
    assert len(d.inline_shapes) == len(r.groups)


def test_update_check():
    from vkapp.update import newer
    raw = {"tag_name": "v9.1.0", "html_url": "https://github.com/x", "body": "", "assets": [{"name": "a.exe", "browser_download_url": "https://github.com/x/a.exe"}]}
    assert newer(raw)["url"] == "https://github.com/x/a.exe" and newer({**raw, "tag_name": "v0.0.9"}) is None and newer({}) is None
    assert newer({**raw, "assets": [{"name": "a.exe", "browser_download_url": "https://evil.example/a.exe"}]}) is None
