"""Документы, выпуск, редакции заданий, файл проекта, база, правила, Excel."""
import json
from pathlib import Path

import pytest
from docx import Document
from openpyxl import load_workbook

from vkcore import docs, excelio
from vkcore.charts import pump_chart
from vkcore.equipdb import EquipDB, EquipError
from vkcore.project import Project, ProjectError
from vkcore.rules import RuleError, evaluate
from vkcore.units import fmt


def accept(p, r):
    for c in r.open_warnings({}):
        p.comments[c.code] = "проверено"


def words(f):
    d = Document(str(f))
    return "\n".join([a.text for a in d.paragraphs] + [c.text for t in d.tables for row in t.rows for c in row.cells])


@pytest.mark.parametrize("name", ["two", "one", "none"])
def test_issue(env, tmp_path, name):
    p = env.load(name)
    r = env.run(p)
    with pytest.raises(docs.IssueError):
        docs.issue(p, r, env.norms, env.root / "data", tmp_path)        # предупреждения без комментариев
    accept(p, r)
    rec = docs.issue(p, r, env.norms, env.root / "data", tmp_path)
    dst = Path(rec["folder"])
    assert all((dst / f).stat().st_size > 200 for f in rec["files"])
    for f in dst.rglob("*.docx"):
        t = words(f)
        assert "{{" not in t and "None" not in t and "nan" not in t.lower().split()
    assert not docs.outdated(p, rec)
    p.set("bld.floor_h", 3.3)
    assert docs.outdated(p, rec)
    again = docs.issue(p, r, env.norms, env.root / "data", tmp_path)
    assert again["folder"] != rec["folder"] and dst.exists()             # прежний выпуск не затёрт


def test_error_blocks_issue(env, tmp_path):
    p = env.load("two")
    p.set("tu.q_day", 1 / 86400)
    r = env.run(p)
    accept(p, r)
    with pytest.raises(docs.IssueError, match="Суточный расход"):
        docs.issue(p, r, env.norms, env.root / "data", tmp_path)
    assert not list(tmp_path.iterdir())


def test_task_revisions(env, tmp_path):
    p, tpl = env.load("two"), env.root / "data/templates"
    docs.write_tasks(p, env.run(p), tpl, tmp_path)
    docs.write_tasks(p, env.run(p), tpl, tmp_path)
    assert p.tasks["ЭОМ"]["rev"] == 0                                    # без изменений редакция прежняя
    p.selection["zone0"] = next(a for a in env.db.items("pump") if a["model"] == "TD40-26G/2")
    files, _ = docs.write_tasks(p, env.run(p), tpl, tmp_path)
    assert p.tasks["ЭОМ"]["rev"] == 1 and p.tasks["РСО"]["rev"] == 0
    t = words(next(f for f in files if "ЭОМ" in f.name))
    assert "было — стало" in t and "2,2" in t and "изменение 1" in t


def test_docs_share_one_pump(env):
    """Насос в схеме, спецификации, опросном листе и задании ЭОМ — один и тот же (ТЗ, раздел 2)."""
    p = env.load("two")
    r = env.run(p)
    g = r.groups[1]
    model = r.positions["zone1"].chosen.rec["model"]
    assert r.scheme.el("zone1.1.p").model == model
    assert next(s for s in r.scheme.spec if "zone1.1.p" in s.keys).qty == 3
    assert model in dict((k, v) for k, _, v in docs.questionnaires(p, r)[1][1])["ref"]
    assert dict((k, v) for k, _, v in docs.tasks(p, r)["ЭОМ"])["zone1.p"] == fmt(g.p_motor, 2, True)


def test_unknown_stays_empty(env):
    r_p = env.load("two")
    t = dict((k, v) for k, _, v in docs.tasks(r_p, env.run(r_p))["КР"])
    assert t["op"] is None and t["zone0.f"] is None


def test_spec_xlsx(env, tmp_path):
    p = env.load("two")
    p.pipes = [{"name": "Труба стальная", "len": 12.5, "doc": "ГОСТ 3262-75", "m1": 4.88}]
    r = env.run(p)
    docs.spec_xlsx(p, r, tmp_path / "s.xlsx")
    rows = list(load_workbook(tmp_path / "s.xlsx").active.iter_rows(min_row=3, values_only=True))
    assert sum(a[6] for a in rows if isinstance(a[6], int)) == sum(s.qty for s in r.scheme.spec)
    assert any(a[1] == "Труба стальная" and a[6] == 12.5 for a in rows)


def test_chart(env):
    r = env.run(env.load("two"))
    assert pump_chart(r.groups[0], r.positions["zone0"].chosen.rec)[:4] == b"\x89PNG"


def test_note_bad_field(env, tmp_path):
    p = env.load("one")
    with pytest.raises(docs.IssueError, match="неизвестное поле"):
        docs.note(p, env.run(p), env.norms, env.root / "data/templates", "Текст {нет}", tmp_path / "n.docx")


# ---------------------------------------------------------------- файл проекта
def test_project_roundtrip(env, tmp_path):
    p = env.load("two")
    p.over["q_min"] = 1e-5
    p.save(tmp_path / "a.vkproj")
    q = Project.load(tmp_path / "a.vkproj")
    assert q.input_hash() == p.input_hash()
    raw = json.loads((tmp_path / "a.vkproj").read_text("utf-8"))
    del raw["data"]["ps"]["eta"], raw["data"]["zones"][0]["segments"]    # файл старой версии
    q = Project.from_dict(raw)
    assert env.run(q).ok
    raw["version"] = 99
    with pytest.raises(ProjectError, match="более новой"):
        Project.from_dict(raw)
    (tmp_path / "b.vkproj").write_text("{", "utf-8")
    with pytest.raises(ProjectError):
        Project.load(tmp_path / "b.vkproj")


def test_new_base(env):
    p = env.load("two")
    p.comments["a"] = "b"
    q = p.as_new_base()
    assert not q.data["obj"]["code"] and not q.comments and q.data["bld"]["floors"] == 18 and p.data["obj"]["code"]


# ---------------------------------------------------------------- Excel
def test_excel_roundtrip(env, tmp_path):
    p = env.load("two")
    excelio.export(tmp_path / "t.xlsx", p)
    q = Project()
    _, errors = excelio.load(tmp_path / "t.xlsx", q, env.norms)
    assert not errors
    a, b = env.run(p), env.run(q)
    assert b.ok and b.zones[1].h_pump == pytest.approx(a.zones[1].h_pump, rel=1e-6)


def test_excel_errors_have_rows(env, tmp_path):
    f = tmp_path / "t.xlsx"
    excelio.export(f, env.load("two"))
    wb = load_workbook(f)
    ws = wb["Данные"]
    rows = {ws.cell(i, 8).value: i for i in range(2, ws.max_row + 1)}
    ws.cell(rows["tu.h_gar"], 3).value = "сорок"
    ws.cell(rows["tu.h_max"], 3).value, ws.cell(rows["tu.h_max"], 4).value = 0.5, "МПа"
    ws.cell(rows["inlet.z"], 4).value = "МПа"
    wb["Потребители"].cell(4, 1).value = "Космодром"
    wb.save(f)
    p = Project()
    _, e = excelio.load(f, p, env.norms)
    assert any(f"строка {rows['tu.h_gar']} " in t and "не число" in t for t in e)
    assert any(f"строка {rows['inlet.z']} " in t for t in e) and any("Потребители, строка 4" in t for t in e)
    assert p.data["tu"]["h_max"] == pytest.approx(50.986, rel=1e-4)


# ---------------------------------------------------------------- база и правила
def test_db_import(env, tmp_path):
    db = EquipDB(tmp_path / "e.sqlite")
    db.export_xlsx("pump", tmp_path / "p.xlsx", empty=True)
    wb = load_workbook(tmp_path / "p.xlsx")
    ws = wb.active
    k = [c.value for c in ws[2]]

    def row(**v):
        ws.append([v.get(a) for a in k])
    row(maker="Завод", model="Н-1", q="10,5", h=50, n=3, qh="2;55|5;54|8;52|10;50|12;46", verified="да")
    row(maker="Завод", model="Н-2", q="много")
    row(maker="Завод", model="Н-3", qh="1;10|2;9")
    wb.save(tmp_path / "p.xlsx")
    add, upd, err = db.import_xlsx("pump", tmp_path / "p.xlsx")
    assert (add, upd) == (1, 0) and "строка 4" in err[0] and "строка 5" in err[1]
    m = db.items("pump")[0]
    assert m["q"] == 10.5 and m["verified"] and len(m["qh"]) == 5
    assert db.import_xlsx("pump", tmp_path / "p.xlsx")[1] == 1
    with pytest.raises(EquipError):
        db.put("pump", {})
    db.delete(m["id"])
    assert not db.items("pump")
    db.close()


def test_db_content(env):
    """В поставке: у счётчиков есть S и расходы, у насосов с кривой — не меньше 3 точек и падающая характеристика, всё помечено «не проверено»."""
    for m in env.db.items("meter"):
        assert m["qmin"] < m["qexp"] < m["qmax"] and m["s"] > 0 and not m["verified"]
    pumps = env.db.items("pump")
    assert {a["maker"] for a in pumps} == {"CNP", "Ридан", "Wilo", "Антарус"} and not any(a["verified"] for a in pumps)
    for a in pumps:
        if a.get("qh"):
            assert len(a["qh"]) >= 3 and all(x[1] >= y[1] - 0.5 for x, y in zip(a["qh"], a["qh"][1:], strict=False)), a["model"]


def test_rules_safe():
    assert evaluate("a > 1 and not (b == 'x')", {"a": 2, "b": "y"}) is True
    assert evaluate("1 < a <= 2", {"a": 2}) is True
    for bad in ("__import__('os')", "a.b", "a[0]", "c > 1", "a >"):
        with pytest.raises(RuleError):
            evaluate(bad, {"a": 1})


def test_rule_error_in_journal(env):
    p = env.load("two")
    env.rules.rows[0]["when"] = "нет_такой > 1"
    r = env.run(p)
    assert r.scheme and any(c.code.startswith("rules:") and c.level == "ошибка" for c in r.journal)          # испорченное правило не убирает схему
