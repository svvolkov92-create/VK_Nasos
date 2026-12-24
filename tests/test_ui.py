"""Окно программы: ввод, живой пересчёт, ручная замена, правка схемы, откат, комментарии, выпуск, восстановление."""
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QMessageBox  # noqa: E402

import main  # noqa: E402
from vkapp.widgets import Form  # noqa: E402
from vkcore.project import Project  # noqa: E402
from vkcore.schema import new_data  # noqa: E402


@pytest.fixture
def win(env, tmp_path, monkeypatch):
    monkeypatch.setenv("VK_HOME", str(tmp_path / "home"))
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda t, v, tb: errors.append(v))
    app, w, left = main.window(["vk"])
    assert left is None
    w.show()
    w.app = app
    yield w
    w.st.set_dirty(False)
    w.close()
    w.st.db.close()
    w.deleteLater()                        # иначе прежние окна копятся и каждое новое оформляется всё дольше
    app.sendPostedEvents(None, 52)         # DeferredDelete
    app.processEvents()
    assert not errors, errors


def field(w, page, key):
    w.go(page)
    f = next(f for f in w.stack.currentWidget().findChildren(Form) if key in f.rows)
    return f.rows[key][1]


def type_in(e, text):
    e.w.setFocus()
    e.w.selectAll()
    if text.isascii():
        QTest.keyClicks(e.w, text)
    else:                                  # QTest умеет нажимать только латиницу
        e.w.setText(text)
        e.w.textEdited.emit(text)


def two(env, w):
    p = env.load("two")
    p.path = None                          # выпуск сохраняет проект: файл примера трогать нельзя
    w.st.replace(p)


def test_empty_project_shows_reason(win):
    assert not win.preview.pages and "Осталось ошибок" in win.preview.msg
    assert not win.docs.b.isEnabled()


def test_fill_from_scratch(win):
    """Новый объект целиком через поля формы: после последнего обязательного поля появляется схема."""
    w = win
    vals = {"obj": {"obj.code": "1-ВК", "obj.name": "Дом", "obj.address": "Хабаровск", "obj.gip": "Г", "obj.author": "И"}, "bld": {"bld.floors": "9", "bld.z_pump": "-3", "bld.z_meter": "-3,0", "bld.volume": "16000"},
            "tu": {"tu.number": "7", "tu.date": "01.12.2026", "tu.h_gar": "30", "tu.h_gar_fire": "25", "tu.z_ref": "-1", "tu.q_day": "80"}, "inlet": {"inlet.length": "20", "inlet.z": "-2,7"}}
    for page, items in vals.items():
        for k, v in items.items():
            type_in(field(w, page, k), v)
    w.st.project.set("fire.on", False)
    w.go("zones")
    zp = w.stack.currentWidget()
    from vkapp.widgets import Edit
    for e in zp.card.findChildren(Edit):
        v = {"floors": "1–9", "z": "25,1", "z_low": "1,1", "h_c": "4", "h_h": "5"}.get(e.f.key)
        if v:
            type_in(e, v)
    w.go("cons")
    cp = w.stack.currentWidget()
    cp.add()
    w.app.processEvents()
    for e in cp.card.findChildren(Edit):
        if e.f.key in ("u", "n") and e.isVisible():
            type_in(e, "160" if e.f.key == "u" else "200")
    w.st.flush()
    r = w.st.result
    assert r.ok, [c.title for c in r.journal if c.level == "ошибка"]
    assert w.preview.pages and w.preview.view.pic is not None
    assert w.st.project.data["bld"]["z_meter"] == -3.0 and w.st.project.status("bld.z_meter") == "задано"


def test_live_recalc_and_units(env, win):
    two(env, win)
    e = field(win, "tu", "tu.h_gar")
    e.unit.setCurrentText("МПа")
    assert e.w.text().startswith("0,39")
    type_in(e, "0,5")
    QTest.qWait(400)                                          # таймер пересчёта, без явного вызова
    assert win.st.project.data["tu"]["h_gar"] == pytest.approx(50.986, rel=1e-4)
    assert win.st.result.zones[1].h_pump == pytest.approx(win.st.result.zones[1].h_req - 50.986 + 2.8, abs=1e-2)
    type_in(e, "5x")
    assert e.w.property("st") == "bad" and win.st.project.data["tu"]["h_gar"] == pytest.approx(5 * 101.9716)      # «5» принято, «5x» — нет


def test_override_and_undo(env, win):
    two(env, win)
    win.go("calc")
    _, e = win.calc.rows["q_s_tot"]
    e.setText("6")
    e.editingFinished.emit()
    win.st.flush()
    assert win.st.result.x["q_in"] == pytest.approx(0.006) and e.property("st") == "man"
    win.st.undo()
    assert win.st.result.x["q_in"] == pytest.approx(0.004237, rel=1e-3) and not win.st.project.over
    win.st.undo(False)
    assert win.st.project.over
    e = win.calc.rows["q_s_tot"][1]
    e.setText("")
    e.editingFinished.emit()
    win.st.flush()
    assert not win.st.project.over


def test_pick_pump(env, win):
    two(env, win)
    win.go("select")
    win.sel.go("zone1")
    assert win.sel.shown[0].ok
    win.sel.t.selectRow(1)
    model = win.sel.shown[1].rec["model"]
    win.sel.pick()
    win.st.flush()
    assert win.st.result.positions["zone1"].by_user and win.st.result.scheme.el("zone1.1.p").model == model
    assert not win.sel.pic.pixmap().isNull()
    win.sel.auto()
    win.st.flush()
    assert not win.st.result.positions["zone1"].by_user


def test_click_and_edit_scheme(env, win):
    two(env, win)
    v = win.preview.view
    win.app.processEvents()
    e = win.st.result.scheme.el("in1.f")
    c = v._rect(e).center()
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=QPointF(c * v.scale + v.off).toPoint())
    assert win.sch.el and win.sch.el.key == "in1.f"
    n = len(win.st.result.scheme.els)
    win.sch.add()
    win.st.flush()
    assert len(win.st.result.scheme.els) == n + 1
    win.sch.pick(win.st.result.scheme.el("in1.f"))
    win.sch.eds["model"].setText("ФМФ")
    win.sch.eds["model"].editingFinished.emit()
    win.sch.remove()
    win.st.flush()
    assert win.st.result.scheme.el("in1.f") is None
    win.sch.list.setCurrentRow(0)
    win.sch.restore()
    win.st.flush()
    assert win.st.result.scheme.el("in1.f")


def test_comments_then_issue(env, win, tmp_path, monkeypatch):
    two(env, win)
    win.st.cfg["out"] = str(tmp_path)
    win.st.recompute()
    assert not win.docs.b.isEnabled()
    win.go("journal")
    n = len(win.st.result.open_warnings({}))
    win.jour.edit.setText("согласовано с ГИП")
    win.jour.comment()
    assert len(win.st.result.open_warnings(win.st.project.comments)) == n - 1
    for c in win.st.result.open_warnings(win.st.project.comments):
        win.st.project.comments[c.code] = "проверено"
    win.st.touch()
    win.st.flush()
    assert win.docs.b.isEnabled()
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    win.docs.issue()
    rec = win.st.project.issues[0]
    assert len(rec["files"]) > 15 and win.docs.t.item(0, 2).text() == "актуален"
    win.st.project.set("bld.floor_h", 3.3)
    win.st.touch()
    win.st.flush()
    assert win.docs.t.item(0, 2).text() == "устарел"


def test_zones_add_drop(env, win):
    two(env, win)
    win.go("zones")
    z = win.stack.currentWidget()
    z.add()
    win.st.flush()
    assert not win.st.result.ok and len(win.st.project.data["zones"]) == 3
    z.drop(2)
    win.st.flush()
    assert win.st.result.ok


def test_norm_tick_removes_warning(env, win):
    two(env, win)
    win.go("norms")
    t = win.norms.t
    for i in range(t.rowCount()):
        t.item(i, 0).setCheckState(Qt.CheckState.Checked)
    assert not [c for c in win.st.result.journal if c.code == "norms:unverified"]


def test_save_open_and_recover(env, win, tmp_path):
    two(env, win)
    f = tmp_path / "проект №1.vkproj"
    assert win.write(f) and not win.st.dirty
    win.st.project.set("obj.name", "Другой")
    win.st.touch()
    win.st.autosave()
    copies = list(win.st.session.glob("*.vkproj"))
    assert copies and Project.load(copies[0]).data["obj"]["name"] == "Другой"
    win.st.lock.unlock()                                       # как после аварийного закрытия
    from vkapp.state import State
    s = State()
    left = s.start_session()
    assert left and left.name == copies[0].name
    s.end_session()
    win.st.lock.tryLock(0)
    win.st.set_dirty(False)
    win.open(f)
    assert win.st.project.data["obj"]["name"] == "Жилой дом, 18 этажей (условный пример)"


def test_all_schema_fields_have_place():
    d = new_data()
    from vkcore.schema import FIELDS
    assert all(k.split(".")[1] in d[k.split(".")[0]] for k in FIELDS)


def test_examples_open_without_path(win):
    """Пример открывается как новый проект: сохранение и выпуск не перепишут файл из поставки."""
    from vkcore import paths
    f = next(paths.examples_dir().glob("Дом с двумя*"))
    win.example(f)
    assert win.st.project.path is None and not win.st.project.comments and not win.st.project.issues


def test_works_without_gost_font(env, win, monkeypatch, tmp_path):
    """В поставке шрифта нет: без него окно, графики и чертёж работают, раскладка та же."""
    from fontTools.ttLib import TTLibError

    from vkcore import font, sheet
    from vkcore.charts import pump_chart
    two(env, win)
    before = [(p.fmt, p.w) for p in win.preview.pages]
    monkeypatch.setattr(font, "gost_file", lambda: None)
    win.preview.view.load_font()
    win.st.recompute()
    assert not win.preview.view.gost and "Нет шрифта" in win.stat.text()
    assert [(p.fmt, p.w) for p in sheet.compose(win.st.project, win.st.result)] == before
    r = win.st.result
    assert pump_chart(r.groups[0], r.positions["zone0"].chosen.rec)[:4] == b"\x89PNG"
    bad = tmp_path / "x.ttf"
    bad.write_bytes(b"1")
    with pytest.raises(TTLibError):
        font.install(bad)
