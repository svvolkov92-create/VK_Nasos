"""Документы изготовителей: справочник, свои ссылки, сроки, расхождения, реестр, скачивание, окно."""
import json
import re
import threading
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import pytest
from openpyxl import load_workbook

from vkcore import docs, fetch, papers, paths, select
from vkcore.papers import CERT, KINDS, MANUAL, MODEL, PASS, TYPE, Shelf

DAY = date(2026, 12, 28)


@pytest.fixture
def shelf(tmp_path):
    (tmp_path / "base").mkdir()
    return Shelf(tmp_path / "base")


def full(env, name="two"):
    p = env.load(name, True)
    r = env.run(p)
    select.fill_empty(p.elements, r, env.db.items)
    return p, env.run(p)


def kinds(ps, state=None):
    return {p.kind for p in ps if state is None or p.state == state}


def test_catalog_is_sound():
    """Каждая запись поставки читается: маска, вид, состояние, срок, ссылка."""
    raw = json.loads((Path(__file__).parents[1] / "data/papers.json").read_text("utf-8"))
    ids = [a["id"] for a in raw["papers"]]
    assert len(ids) == len(set(ids)) > 60
    for a in raw["papers"]:
        re.compile(a["mask"])
        assert a["kind"] in KINDS and a["state"] in ("ok", "link", "diff", "ask"), a["id"]
        assert set(a.get("also", [])) <= set(KINDS)
        assert (a["state"] == "ask") == ("url" not in a), a["id"]
        if "url" in a:
            u = urlsplit(papers.ascii_url(a["url"]))
            assert u.scheme == "https" and u.netloc and u.path.isascii(), a["id"]
        if "till" in a:
            date.fromisoformat(a["till"])


def test_masks_hit_the_base(env, shelf):
    """Записи справочника находят свои марки в базе, и только свои."""
    def have(maker, model, kind="valve"):
        return {p.id for p in shelf.find(maker, model, kind, today=DAY)}
    models = {(r["maker"], r["model"], k) for k in ("pump", "meter", "valve", "prv", "check", "filter", "flex", "kip", "tank", "fire", "drain") for r in env.db.items(k) if r["maker"]}
    hit = {i for a in models for i in have(*a)}
    foreign = {"Rubooster", "Tecofi", "Weser", ""}                                  # этих изделий в базе нет, документы ждут марку, вписанную руками
    miss = [a["id"] for a in shelf.shipped if a["id"] not in hit and a["maker"] not in foreign and not re.search("KR20|IS40|TMW|Акселератор|СДУ|СВ|Вз", a["mask"]) and a["id"] != "ридан-rws-каталог"]
    assert not miss, miss
    assert not have("Антарус", "MLV 10-3") & have("Антарус", "MLV 6-3c") - {f"ask:{k}" for k in KINDS}
    assert "Wilo" not in str(have("Wilo", "Helix V 2205"))                          # руководство только на 2–16


def test_missing_and_terms(shelf):
    """Чего нет — «запросить»; срок считается от сегодняшнего дня."""
    ps = shelf.find("Антарус", "MLV 10-3", "pump", today=DAY)
    assert kinds(ps, "ask") == {PASS, CERT} and kinds(ps, "ok") == {MANUAL, MODEL}
    assert kinds(shelf.find("Нет такого", "ХХ-1", "meter")) == {PASS, MANUAL, TYPE}
    assert not shelf.find("", "", "pump") and not shelf.find("Росма", "", "kip")
    old = next(p for p in shelf.find("CNP", "TD50-18/2", "pump", today=DAY) if p.kind == CERT)
    assert old.state == "old" and old.term == "до 15.09.2026"
    assert next(p for p in shelf.find("CNP", "TD50-18/2", "pump", today=date(2026, 9, 1)) if p.kind == CERT).state != "old"
    assert MANUAL not in kinds(shelf.find("CNP", "TD50-18/2", "pump", today=DAY), "ask")          # руководство внутри паспорта
    a, b = (next(p for p in shelf.find("Ридан", m, "pump") if p.kind == PASS).state for m in ("RWS 25-80S", "RWS 32-80S"))
    assert (a, b) == ("diff", "ok")


def test_own_links(shelf, tmp_path):
    """Своя ссылка на марку и на серию, файл, отметка «сверил»; соседняя программа с той же базой видит их сразу."""
    other = Shelf(tmp_path / "base")
    rid = shelf.add("Антарус", "MLV 10-3", PASS, "Паспорт MLV 10-3", "https://example.com/п.pdf", "2026", "2028-01-31")
    shelf.add("Антарус", "MLV 10-3", CERT, "Сертификат", "https://example.com/c.pdf", series=True, checked=True)
    one, two = other.find("Антарус", "MLV 10-3", "pump", today=DAY), other.find("Антарус", "MLV 20-6", "pump", today=DAY)
    assert not kinds(one, "ask") and kinds(two, "ask") == {PASS} and next(p for p in one if p.id == rid).state == "own"
    other.check(rid, "инженер")
    assert next(p for p in shelf.find("Антарус", "MLV 10-3", "pump", today=DAY) if p.id == rid).state == "ok"
    shelf.drop(rid)
    assert kinds(other.find("Антарус", "MLV 10-3", "pump", today=DAY), "ask") == {PASS}
    for bad in ("ftp://example.com/a.pdf", "file:///etc/passwd", "просто текст", ""):
        with pytest.raises(ValueError):
            shelf.add("Антарус", "MLV 10-3", PASS, "x", bad)
    f = tmp_path / "паспорт.pdf"
    for body in (b"%PDF-1", b"%PDF-2"):                                             # одинаковые имена, разные файлы
        f.write_bytes(body)
        shelf.add("Росма", "ТМ-510Р 0–1,0 МПа", TYPE, "", "", src=f)
    got = [shelf.path(p).read_bytes() for p in shelf.find("Росма", "ТМ-510Р 0–1,0 МПа", "kip") if p.own]
    assert sorted(got) == [b"%PDF-1", b"%PDF-2"]
    (tmp_path / "base/papers.json").write_text("{испорчен", "utf-8")
    assert shelf.find("Росма", "ТМ-510Р 0–1,0 МПа", "kip")                          # чужая недописанная правка не роняет расчёт


@pytest.mark.parametrize("model,start", [("MLV 10-3", "MLV"), ("WAV16-100", "WAV16"), ("ТМ-510Р 0–1,0 МПа", "ТМ-510Р"), ("С101-R 1–8 бар DN65", "С101-R"), ("30ч39р DN65", "30ч39р"), ("ВСХНд-40", "ВСХНд"), ("", "")])
def test_stem(model, start):
    assert papers.stem(model) == start


def test_collect_and_diffs(env, shelf):
    p, r = full(env)
    items = papers.collect(r, shelf, DAY)
    assert len({(i.maker, i.model) for i in items}) == len(items)
    pos = [x for i in items for x in i.pos]
    assert len(pos) == len(set(pos)) and set(pos) <= {a.pos for a in r.scheme.spec}
    ds = {d.id: d for d in papers.diffs(items)}
    assert any(d.what == "Ридан RWS 25-80S" and "RWS 32-80S" in d.theirs for d in ds.values())
    it = next(i for i in items if i.kind == "meter")
    assert not any("|reg" in k for k in ds)                                         # в поставке номер уже исправлен
    it.rec = {"source": "описание типа 40606-09"}                                   # а в базе у инженера мог остаться прежний
    assert any("40606-09" in d.what and "61401-15" in d.do for d in papers.diffs(items))
    it.dn = 300
    assert any("DN300" in d.what and d.id.endswith("|dn|" + it.model) for d in papers.diffs(items))
    ls = papers.lines(items)
    assert len(ls) < sum(len(i.papers) for i in items) and len({(a.paper.id, a.title) for a in ls}) == len(ls)
    t = papers.letter(items, "Ш-1", "Дом")
    assert "по объекту Ш-1 «Дом»" in t and "Антарус" in t and "Антарус" not in papers.letter(items, "", "", "Росма")
    assert papers.letter([], "", "") == ""


def test_own_file_is_read_once(env, shelf, monkeypatch):
    """База на сетевой папке: на весь проект — одно обращение к файлу своих ссылок."""
    _, r = full(env)
    n, was = [], Shelf.mine.fget
    monkeypatch.setattr(Shelf, "mine", property(lambda self: (n.append(1), was(self))[1]))
    papers.collect(r, shelf, DAY)
    assert len(n) == 1


def test_registry_xlsx(env, shelf, tmp_path):
    p, r = full(env)
    shelf.add("Антарус", "MLV 10-3", PASS, "=1+1", "https://example.com/a b.pdf")
    items = papers.collect(r, shelf, DAY)
    p.papers["done"] = [papers.diffs(items)[0].id]
    papers.xlsx(p, items, tmp_path / "r.xlsx")
    wb = load_workbook(tmp_path / "r.xlsx")
    a, b = wb["Паспорта"], wb["Расхождения"]
    assert [c.value for c in a[4]] == papers.HEAD and [c.value for c in b[4]] == papers.HEAD2 and a.freeze_panes == "A5"
    models = [ln for ln in papers.lines(items) if ln.paper.kind == MODEL]
    assert models and wb["BIM-модели"].max_row - 4 == len(models)
    assert a.max_row - 4 == len(papers.lines(items)) - len(models) and b.max_row - 4 == len(papers.diffs(items))
    links = [c for c in a["F"][4:] if c.hyperlink]
    assert links and all(c.value == "Открыть" and c.hyperlink.target.startswith("https://") and " " not in c.hyperlink.target for c in links)
    assert all(c.data_type != "f" for row in a.iter_rows() for c in row) and any("=1+1" in str(c.value) for c in a["D"])
    assert b["E5"].value.startswith("Решено.") and not b["E6"].value.startswith("Решено.")


def test_issue_has_registry_and_links(env, tmp_path):
    p, r = full(env)
    base = tmp_path / "base"
    paths.seed(base)
    rec = docs.issue(p, r, env.norms, base, tmp_path, {"spec", "papers"})
    assert {f.rsplit(" ", 1)[-1] for f in rec["files"]} == {"паспортов.xlsx", "Спецификация.xlsx"} and "papers" in rec["prints"]
    ws = load_workbook(next(Path(rec["folder"]).glob("*Спецификация.xlsx"))).active
    row = next(x for x in ws.iter_rows(min_row=3) if x[2].value and "ВСХНд-40" in str(x[2].value))
    assert row[2].hyperlink.target.startswith("https://dn.ru/") and row[2].value == "ВСХНд-40"
    assert "papers" not in docs.since(p, r, env.norms, base).docs
    Shelf(base).add("Антарус", "MLV 10-3", PASS, "Паспорт", "https://example.com/a.pdf")
    assert docs.since(p, r, env.norms, base).docs == {"papers"}                     # новый документ меняет только реестр


# ------------------------------------------------------------------------- скачивание
@pytest.fixture
def site():
    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            path = unquote(self.path)
            body = {"/ok.pdf": b"%PDF-1.4 " + b"x" * 200_000, "/open": b"%PDF-1.4", "/паспорт 1.pdf": b"%PDF-1.4 ru", "/page.pdf": b"<!DOCTYPE html><html>", "/a.dwg": b"AC1027", "/odd": b"\x00\x01"}.get(path)
            self.send_response(200 if body else 404)
            self.end_headers()
            self.wfile.write(body or b"")

        def log_message(self, *a):
            pass
    s = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


def test_fetch(site, tmp_path):
    assert fetch.get(site + "/ok.pdf", tmp_path / "а").stat().st_size == 200_009
    assert fetch.get(site + "/open", tmp_path / "б.в").name == "б.в.pdf" and fetch.get(site + "/a.dwg", tmp_path / "ч").suffix == ".dwg"
    assert fetch.get(site + "/паспорт 1.pdf", tmp_path / "ру").exists()
    for u, why in (("/page.pdf", "страница"), ("/нет.pdf", "не ответил"), ("/odd", "не документ")):
        with pytest.raises(fetch.FetchError, match=why):
            fetch.get(site + u, tmp_path / "x")
    with pytest.raises(fetch.FetchError):
        fetch.get("file:///etc/passwd", tmp_path / "x")
    assert not list(tmp_path.glob("*.part")) and not list(tmp_path.glob("x*"))


def test_plan(env, shelf):
    _, r = full(env)
    jobs = fetch.plan(papers.collect(r, shelf, DAY))
    urls, names = [p.url for _, p, _ in jobs], [n.lower() for _, _, n in jobs]
    assert len(urls) == len(set(urls)) and len(names) == len(set(names)) and all(p.state != "old" for _, p, _ in jobs)
    assert not any(set(n) & set('\\/:*?"<>|') for n in names) and max(map(len, names)) < 130


# ------------------------------------------------------------------------- окно
pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402
from test_ui import two, win  # noqa: E402, F401

from vkapp import papers_ui  # noqa: E402


def filled(env, w):
    two(env, w)
    select.fill_empty(w.st.project.elements, w.st.result, w.st.db.items)
    w.st.touch()
    w.st.flush()


def press(w, g, act):
    """Щелчок по значку, ссылке или кнопке таблицы."""
    w.app.processEvents()
    g.grab()                                                                        # места щелчков известны после рисования
    box = next(b for hs in g.hits.values() for b, _, a, _ in hs if a.startswith(act))
    QTest.mouseClick(g, Qt.MouseButton.LeftButton, pos=box.center())


def test_rows_open(env, win, monkeypatch):  # noqa: F811
    """Щелчок по строке раскрывает документы; значок открывает файл; выбор марки — под той же строкой."""
    filled(env, win)
    win.go("select")
    s, seen = win.sel, []
    monkeypatch.setattr(papers_ui.QDesktopServices, "openUrl", lambda u: seen.append(u.toString()))
    assert not s.panels and len(s.rows) == len(win.st.result.scheme.spec)
    g = s.grids()[0]
    press(win, g, "open:")
    assert len(seen) == 1 and seen[0].startswith("https://") and not s.panels       # значок строку не раскрывает
    i = next(i for i, ln in enumerate(g.lines) if ln.pick)
    key = g.lines[i].key
    QTest.mouseClick(g, Qt.MouseButton.LeftButton, pos=QPoint(90, (g.ys[i] + g.ys[i + 1]) // 2))
    assert set(s.panels) == {key} and not s.low.isVisible()
    press(win, s.panels[key].g, "open:")
    assert len(seen) == 2
    s.panels[key].b_var.click()
    assert s.low.isVisible() and s.cur == key
    s.expand(True)
    assert len(s.panels) == len(s.rows) and s.cur is None
    s.expand(False)
    assert not s.panels
    QTest.keyClick(s.grids()[0], Qt.Key.Key_Down)
    QTest.keyClick(s.grids()[0], Qt.Key.Key_Return)
    assert len(s.panels) == 1


def test_mark_changes_papers(env, win):  # noqa: F811
    """Без марки сразу открыт выбор; после выбора появляются документы. У RWS 32-80S паспорт есть, у RWS 25-80S — на соседний типоразмер."""
    two(env, win)
    win.go("select")
    s = win.sel
    key = next(a.keys[0] for a in s.rows if not a.model)
    s.act(key, "")
    assert s.low.isVisible() and s.panels[key].it is None
    s.pick()
    win.st.flush()
    assert s.panels[key].it and s.panels[key].g.lines
    s.go("circ")
    i = next(i for i, o in enumerate(s.shown) if o.rec["model"] == "RWS 32-80S")
    assert "Пс" in s.t.item(i, 10).text()
    s.take_rec(s.shown[i].rec)
    assert next(p for p in s.panels[s.cur].it.papers if p.kind == PASS).state == "ok"


def test_add_and_check_in_window(env, win, tmp_path, monkeypatch):  # noqa: F811
    filled(env, win)
    win.go("select")
    s = win.sel
    s.go("zone0")
    it = s.panels[s.cur].it
    d = papers_ui.AddPaper(win.st, it, win)
    assert d.kind.currentData() == PASS                                             # первым предложено то, чего не хватает
    d.save()
    assert "https://" in d.bad.text() and not win.st.shelf.mine["own"]
    d.url.setText("https://example.com/p.pdf")
    d.till.setText("31.02.2028")
    d.save()
    assert "даты нет" in d.bad.text()
    d.till.setText("31.01.2028")
    d.save()
    ps = s.panels[s.cur].it.papers
    own = next(p for p in ps if p.own)
    assert (own.state, own.term) == ("own", "до 31.01.2028") and not any(p.kind == PASS and p.state == "ask" for p in ps)
    press(win, s.panels[s.cur].g, f"check:{own.id}")
    assert next(p for p in s.panels[s.cur].it.papers if p.own).state == "ok"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    press(win, s.panels[s.cur].g, f"drop:{own.id}")
    assert not any(p.own for p in s.panels[s.cur].it.papers)


def test_registry_page(env, win):  # noqa: F811
    filled(env, win)
    win.go("papers")
    g = win.papers
    n = len(g.reg.lines)
    assert n == len(papers.lines(g.items)) and win.nav.states["papers"][0] == "warn"
    g.sift("ask")
    assert 0 < len(g.reg.lines) < n and all(ln.cells[5].text == "запросить" for ln in g.reg.lines)
    g.sift("all")
    g.find.setText("питерфлоу")
    assert 0 < len(g.reg.lines) < 5
    g.find.setText("")
    g.turn("diff")
    left = win.nav.states["papers"][1]
    assert left == len(g.dif.lines)
    press(win, g.dif, "solve")
    assert win.nav.states["papers"][1] == left - 1 and win.st.project.papers["done"]
    win.st.undo()
    assert win.nav.states["papers"][1] == left
    a = papers_ui.AskDialog(win.st, g.items, win)
    a.who.setCurrentIndex(a.who.findData("Антарус"))
    assert "Антарус" in a.t.toPlainText() and "Росма" not in a.t.toPlainText()


def test_card_shows_papers(env, win, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(papers_ui.QDesktopServices, "openUrl", lambda u: seen.append(u.toString()))
    filled(env, win)
    win.go("tu")
    card = win.preview.card
    e = win.st.result.scheme.el("wm")
    e = e or next(a for a in win.st.result.scheme.els if a.kind == "meter")
    card.show_item(e)
    assert "61401-15" in card.docs.text()
    card.open_doc(next(p.id for p in card.papers_of(e) if p.url))
    assert seen


def test_download_window(env, win, site, tmp_path, monkeypatch):  # noqa: F811
    """Два файла скачиваются, страница остаётся ссылкой, причина названа."""
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    filled(env, win)
    sh = win.st.shelf
    sh.shipped = []
    for k, u in ((PASS, "/ok.pdf"), (MANUAL, "/open"), (CERT, "/page.pdf")):
        sh.add("Антарус", "MLV 10-3", k, k, site + u)
    it = papers.Item("Антарус", "MLV 10-3", "Насос", "pump", ["11"], ["zone0.1.p"], None, {}, sh.find("Антарус", "MLV 10-3", "pump"))
    ok, bad = papers_ui.download(win, win.st, [it], tmp_path / "Паспорта")
    assert len(ok) == 2 and all(f.exists() for f in ok) and bad == [("Антарус MLV 10-3, сертификат", "это страница, а не файл")]
    assert "страница" in papers_ui.summary(ok, bad)


def test_bim_models(env, shelf, tmp_path):
    """BIM-модель — рядом с паспортом, но не вместо него: не обязательна, не в реестре паспортов, страница библиотеки не качается."""
    def bim(maker, model, kind="pump"):
        return [(p.state, p.url) for p in shelf.find(maker, model, kind, today=DAY) if p.kind == MODEL]
    assert bim("Антарус", "MLV 10-3")[0][0] == "ok" and bim("Антарус", "MLV 32-3")[0][0] == "link" and len(bim("Антарус", "MLV 10-3")) == 1
    assert "ddu80" in bim("Тепловодомер", "ВСХНд-80", "meter")[0][1] and not bim("Гекон", "WRV-100", "tank")
    assert MODEL not in {k for kind in ("pump", "meter", "valve", "kip", "tank") for k in papers.needs(kind, "")}
    assert papers.ascii_url("https://adl.ru/cad-library/#id1598-6").endswith("/#id1598-6")
    p, r = full(env)
    items = papers.collect(r, shelf, DAY)
    assert not any(k == MODEL for it in items for k in [q.kind for q in it.papers if q.state == "ask"])
    plan = [q for _, q, _ in fetch.plan(items) if q.kind == MODEL]
    assert all(Path(urlsplit(q.url).path).suffix.lower() in fetch.KNOWN for q in plan)
    urls = {papers.ascii_url(q.url) for it in items for q in it.papers if q.kind == MODEL}
    assert not urls & set(papers.links(items).values())
