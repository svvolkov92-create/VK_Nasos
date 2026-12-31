"""Просмотр до выпуска, заполнение пустых мест, сравнение с прошлым выпуском, замечания, список объектов."""
from pathlib import Path

from docx import Document

from vkcore import docs, objects, remarks
from vkcore.project import Project


def words(f):
    d = Document(str(f))
    return "\n".join([q.text for q in d.paragraphs] + [c.text for t in d.tables for r in t.rows for c in r.cells])


def test_preview_is_the_same_document(env, tmp_path):
    """Просмотр собирается теми же командами, что и файл: текст совпадает."""
    p = env.load("two")
    r = env.run(p)
    ds = {d.key: d for d in docs.preview(p, r, env.norms, env.root / "data")}
    assert {"report", "spec", "water", "note", "protocol", "task:ЭОМ", "quest:Счётчик воды на вводе"} <= set(ds)
    h = ds["protocol"].html()
    assert "MLV 10-3" in h and "data:image/png" in h and "data:image" not in ds["protocol"].html(False)
    assert "89,6" in ds["report"].html() and "ВСХНд-40" in ds["spec"].html() and "Общие сведения" in ds["note"].html()
    assert not p.tasks and not p.issues
    e = ds["task:ЭОМ"]
    assert e.blanks > 0
    assert "fill:ЭОМ|dr.p" in e.html() and "go:ps#ps.noise" in ds["task:АР"].html()


def test_fill_blank(env, tmp_path):
    p = env.load("two")
    r = env.run(p)
    n = next(d for d in docs.preview(p, r, env.norms, env.root / "data") if d.key == "task:ЭОМ").blanks
    p.fills["ЭОМ|dr.p"] = "0,75"
    p.fills["q:Дренажный насос|h"] = "8"
    d = next(d for d in docs.preview(p, r, env.norms, env.root / "data") if d.key == "task:ЭОМ")
    assert d.blanks == n - 1 and ">0,75</a>" in d.html()
    rec = docs.issue(Project.from_dict(p.to_dict()), r, env.norms, env.root / "data", tmp_path, {"tasks", "quest"})
    f = Path(rec["folder"])
    assert "0,75" in words(next(f.glob("Задания/*ЭОМ*"))) and "8" in words(next(f.glob("Опросные листы/*Дренаж*")))
    assert not any("Дренажный насос: мощность" in m for m in rec["missing"])


def test_changes_since_issue(env, tmp_path):
    """После правки видно, что поменялось и какие документы переделать; выпускаются только они."""
    base = env.root / "data"
    p = env.load("two")
    r = env.run(p)
    assert docs.since(p, r, env.norms, base) is None
    docs.issue(p, r, env.norms, base, tmp_path)
    c = docs.since(p, r, env.norms, base)
    assert not c.docs and not c.nums and not c.data
    p.set("ps.n_work", 3)
    r = env.run(p)
    c = docs.since(p, r, env.norms, base)
    assert "Рабочих насосов в группе зоны: 2 → 3" in c.data and any("MLV 10-3" in a[1] and "MLV 3-6" in a[2] for a in c.nums)
    assert {"dxf", "spec", "report", "protocol", "task:ЭОМ"} <= c.docs and not {"water", "task:НВ", "task:РСО", "quest:Счётчик воды на вводе"} & c.docs
    rec = docs.issue(p, r, env.norms, base, tmp_path, changed=c)
    names = [Path(f).name for f in rec["files"]]
    assert rec["part"] and "изменённые" in rec["folder"] and names[0].endswith("Справка об изменениях.docx")
    assert any("ЭОМ изм.1" in n for n in names) and not any("РСО" in n or "потребителей" in n for n in names)
    t = words(Path(rec["folder"]) / rec["files"][0])
    assert "MLV 3-6" in t and "Разделу ЭОМ" in t and "Задание ЭОМ" in t and "Задание РСО" not in t
    assert "snap" in p.issues[1] and "snap" not in p.issues[0]
    assert not docs.since(p, r, env.norms, base).docs
    p.set("obj.name", "Другой дом")
    assert "dxf" in docs.since(p, env.run(p), env.norms, base).docs


def test_remarks_follow_the_scheme(env):
    p = env.load("two")
    r = env.run(p)
    s = r.scheme
    a = remarks.add(p, s, " проверить настройку ", "ГИП", key="fire.prv")
    m = next(m for m in s.mods if m.key == "zone1")
    b = remarks.add(p, s, "подпись", "ГИП", at=(m.rect[0] + 40, m.rect[1] + 10))
    assert (a["n"], b["n"], a["text"], b["mod"]) == (1, 2, "проверить настройку", "zone1")
    x = remarks.point(s, b)[0]
    p.set("ps.n_work", 4)
    s2 = env.run(p).scheme
    assert remarks.point(s2, b)[0] > x and remarks.where(s2, a).startswith("поз.")
    p.set("fire.on", False)
    s3 = env.run(p).scheme
    assert remarks.point(s3, a) is None and "больше нет" in remarks.where(s3, a)
    remarks.move(a, "closed", "сделано")
    q = Project.from_dict(p.to_dict())
    assert q.remarks == p.remarks and q.remarks[0]["state"] == "closed" and p.as_new_base().remarks == []


def test_objects_list(env, tmp_path):
    p = env.load("two")
    r = env.run(p)
    p.summary = objects.summary(p, r)
    assert p.summary["state"] == "warn" and p.summary["left"].startswith("вопросов")
    p.save(tmp_path / "а.vkproj")
    q = Project()
    q.set("obj.code", "7-ВК")
    q.summary = objects.summary(q, env.run(q))
    (tmp_path / "папка").mkdir()
    q.save(tmp_path / "папка" / "б.vkproj")
    (tmp_path / "в.vkproj").write_text("не проект", encoding="utf-8")
    cs = {c.path.stem: c for c in objects.scan(objects.folder(tmp_path))}
    assert set(cs) == {"а", "б"} and cs["а"].code == "ПРИМЕР-3-ВК" and cs["б"].state == "err" and "не хватает" in cs["б"].left
    assert "жилой" in cs["а"].text()


def test_request_for_conditions(env, tmp_path):
    """Запрос ТУ: нужен до технических условий, условные числа в него не идут, пустые места заполняются в просмотре."""
    p = Project()
    r = env.run(p)
    assert docs.blockers(p, r)                                                    # выпуск закрыт, а запрос собрать можно
    v = {k: a for _, rows in docs.request_rows(p.on(r.data), r) for k, _, a in rows}
    assert all(v[k] is None for k in ("floors", "cold_s", "cold_h", "cold_d", "f_in", "k_d", "name", "to"))
    p = env.load("two")
    r = env.run(p)
    v = {k: a for _, rows in docs.request_rows(p.on(r.data), r) for k, _, a in rows}
    assert (v["cold_d"], v["cold_h"], v["cold_s"], v["f_in"], v["k_d"], v["floors"]) == ("97,20", "10,69", "4,24", "5,80", "97,20", "18") and "hot_s" not in v
    d = next(a for a in docs.preview(p, r, env.norms, env.root / "data") if a.key == "request")
    assert "fill:request|to" in d.html() and "go:fire#fire.n_pk" in d.html() and "№ 2130" in d.html()
    p.fills["request|to"] = "=Водоканал"
    f = tmp_path / "z.docx"
    docs.request(p.on(r.data), r, env.root / "data/templates", f)
    t = words(f)
    assert "=Водоканал" in t and "97,20" in t and "заполнить" in t and "гарантируемый напор" in t
    p.data["gvs"]["scheme"] = "open"
    r = env.run(p)
    v = {k: a for _, rows in docs.request_rows(p.on(r.data), r) for k, _, a in rows}
    assert v["hot_d"] == "37,80" and v["cold_d"] == "59,40" and "горячее" in v["kind"]


def test_old_issue_stays_fresh(env):
    """Новое поле зарастания не делает прежние выпуски устаревшими; включённое — делает."""
    p = env.load("two")
    h = p.input_hash()
    p.data["pref"].pop("aged")
    assert p.input_hash() == h
    p.data["pref"]["aged"] = True
    assert p.input_hash() != h
