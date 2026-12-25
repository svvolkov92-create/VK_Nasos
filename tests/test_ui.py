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
    """Пустой проект: схема условная, над ней красная полоса с четырьмя полями."""
    assert win.preview.pages and win.preview.need.isVisibleTo(win.preview) and "Не хватает данных: 4" in win.preview.need.head.text()
    win.go("docs")
    assert not win.docs.b.isEnabled()


def test_out_of_range_is_visible(env, win):
    """Число вне пределов: метка у поля и красная полоса над схемой; исправить можно в любом из двух мест."""
    two(env, win)
    win.go("ps")
    e = field(win, "ps", "ps.n_work")
    type_in(e, "12")
    win.st.flush()
    form = next(f for f in win.stack.currentWidget().findChildren(Form) if "ps.n_work" in f.rows)
    chip = form.rows["ps.n_work"][2]
    bar = win.preview.need
    assert chip.text() == "не больше 10" and bar.isVisibleTo(win.preview) and "вне пределов: 1" in bar.head.text() and "Не хватает" not in bar.head.text()
    type_in(e, "7")
    win.st.flush()
    assert chip.text() == "задано" and not bar.isVisibleTo(win.preview) and win.st.result.groups[0].n_work == 7


def test_closed_pages_wait(env, win):
    """Правка обновляет только открытую страницу; закрытая перечитывает результат, когда её откроют."""
    two(env, win)
    win.go("calc")
    seen = []
    fresh, win.jour.fresh = win.jour.fresh, lambda: seen.append(1)
    win.st.project.set("tu.h_gar", 39.0)
    win.st.touch()
    win.st.flush()
    assert not seen and win.jour.stale and not win.calc.stale
    win.go("journal")
    assert seen == [1] and not win.jour.stale
    win.go("tu")
    win.go("journal")
    assert seen == [1]                                                          # ничего не менялось — второй раз не нужно
    win.jour.fresh = fresh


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


def click(win, item, button=Qt.MouseButton.LeftButton):
    """Щелчок мышью по элементу или по точке схемы."""
    v = win.preview.view
    win.app.processEvents()
    c = v._rect(item).center() if hasattr(item, "block") else v._p(*item)
    QTest.mouseClick(v, button, pos=(c * v.scale + v.off).toPoint())


def test_pick_pump(env, win):
    two(env, win)
    win.go("select")
    s = win.sel
    s.go("zone1")
    assert s.shown[0].ok and s.pos.item(s.pos.currentRow(), 0).text() == win.st.result.scheme.el("zone1.1.p").pos
    s.t.selectRow(1)
    model = s.shown[1].rec["model"]
    s.pick()
    win.st.flush()
    assert win.st.result.positions["zone1"].by_user and win.st.result.scheme.el("zone1.1.p").model == model
    assert not s.pic.pixmap().isNull()
    s.auto()
    win.st.flush()
    assert not win.st.result.positions["zone1"].by_user


def test_select_maker_and_filters(env, win):
    two(env, win)
    win.go("select")
    s = win.sel
    s.set_maker(s.maker.findData("Wilo"))
    win.st.flush()
    assert {win.st.result.positions[k].chosen.rec["maker"] for k in ("zone0", "zone1", "fire")} == {"Wilo"}
    s.go("fire")
    n = len(s.shown)
    s.f_maker.setCurrentIndex(s.f_maker.findData("CNP"))
    assert 0 < len(s.shown) < n and {o.rec["maker"] for o in s.shown} == {"CNP"}
    s.only.setChecked(False)
    assert any(not o.ok for o in s.shown)
    s.flt.setCurrentIndex(s.flt.findData("arm"))
    assert 0 < s.pos.rowCount() < len(win.st.result.scheme.spec)


def test_select_armature(env, win):
    two(env, win)
    win.go("select")
    s = win.sel
    s.go("in1.chk")
    i = next(i for i, o in enumerate(s.shown) if o.rec["model"] == "NRV EF DN40")
    s.t.selectRow(i)
    s.pick()
    win.st.flush()
    e = win.st.result.scheme.el("in1.chk")
    assert (e.maker, e.model, e.code) == ("Danfoss", "NRV EF DN40", "065B8228") and s.t.item(i, 0).text() == "●"
    s.fill_empty()
    win.st.flush()
    assert win.st.result.scheme.el("zone0.1.v1").model and win.st.result.scheme.el("in1.chk").model == "NRV EF DN40"
    # своя марка: вписать и запомнить в базе
    s.go("in1.f")
    s.eds["model"].setText("ФМФ-40")
    s.eds["model"].editingFinished.emit()
    win.st.flush()
    s.to_base()
    assert any(r["model"] == "ФМФ-40" and r["dn"] == 40 for r in win.st.db.items("filter"))


def test_card_edits_scheme(env, win):
    """Щелчок по элементу открывает карточку; правки в ней сразу видны на схеме."""
    two(env, win)
    win.go("tu")
    card, r = win.preview.card, win.st.result
    click(win, r.scheme.el("in1.f"))
    assert card.isVisible() and card.key == "in1.f" and win.key == "tu"          # страница не сменилась
    n = len(r.scheme.els)
    card.add("KRAN")
    win.st.flush()
    assert len(win.st.result.scheme.els) == n + 1 and card.isVisible()
    card.eds["model"].setText("ФМФ")
    card.eds["model"].editingFinished.emit()
    win.st.flush()
    assert win.st.result.scheme.el("in1.f").model == "ФМФ"
    card.remove()
    win.st.flush()
    assert win.st.result.scheme.el("in1.f") is None and not card.isVisible()
    win.go("scheme")
    win.sch.list.setCurrentRow(0)
    win.sch.restore()
    win.st.flush()
    assert win.st.result.scheme.el("in1.f")


def test_card_pump_quick_edit(env, win):
    two(env, win)
    win.go("ps")
    card = win.preview.card
    click(win, win.st.result.scheme.el("zone1.1.p"))
    i = next(i for i, o in enumerate(card.opts) if o and o["maker"] == "Wilo")
    card.choose(i)
    win.st.flush()
    assert win.st.result.positions["zone1"].by_user and win.st.result.scheme.el("zone1.1.p").maker == "Wilo"
    card.choose(0)
    e = card.form.rows["ps.n_work"][1]
    type_in(e, "3")
    win.st.flush()
    assert not win.st.result.positions["zone1"].by_user and win.st.result.scheme.el("zone1.4.p")
    assert field(win, "ps", "ps.n_work").value == 3                                # поле на странице то же
    assert "Изменилось" in win.preview.toast.text() and win.preview.view.fresh
    win.preview.escape()
    assert not card.isVisible()


def test_card_pipe(env, win):
    two(env, win)
    s = next(s for s in win.st.result.scheme.segs if s.mod == "zone0" and s.q and abs(s.pts[0][0] - s.pts[-1][0]) > 25 and s.pts[0][1] == s.pts[-1][1])
    (x0, y), (x1, _) = s.pts[0], s.pts[-1]
    win.preview.whole()
    v = win.preview.view
    x = next(x for x in range(int(x0) + 1, int(x1)) if v.at(v._p(x, y) * v.scale + v.off) is None)
    click(win, (x, y))
    assert win.preview.card.isVisible() and win.preview.card.head.text().startswith("Трубопровод В") and v.pipe is not None


def test_drag_module(env, win):
    """Протяжка мышью: пока тянут — схема перекладывается, отпустили — сдвиг в проекте, одна правка в журнале."""
    two(env, win)
    win.set_mode("scheme")
    pr, v = win.preview, win.preview.view
    pr.b_move.setChecked(True)
    pr.set_moving()
    win.app.processEvents()
    m = next(m for m in win.st.result.scheme.movs if m.id == "m:zone1")
    x0 = win.st.result.scheme.el("zone1.1.p").x
    a = (v._p(m.rect[0] + 1, m.rect[1] + 1) * v.scale + v.off).toPoint()
    assert v.mov_at(QPointF(a)).id == "m:zone1"
    n, scale = len(win.st.history), v.scale
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=a)
    from PySide6.QtCore import QEvent, QPoint
    from PySide6.QtGui import QMouseEvent
    for k in (10, 25, 40):
        q = QPointF(a + QPoint(k, 0))
        win.app.sendEvent(v, QMouseEvent(QEvent.Type.MouseMove, q, v.mapToGlobal(q), Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier))
    assert win.st.result.scheme.el("zone1.1.p").x > x0 and len(win.st.history) == n
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=a + QPoint(40, 0))
    dx = win.st.project.shifts["m:zone1"][0]
    assert dx == pytest.approx(40 / scale, abs=1) and len(win.st.history) == n + 1
    win.st.undo()
    assert not win.st.project.shifts and win.st.result.scheme.el("zone1.1.p").x == x0
    win.st.undo(False)
    v.restored.emit("m:zone1")
    assert not win.st.project.shifts
    pr.escape()
    assert not v.moving


def test_view_tools(env, win):
    two(env, win)
    pr = win.preview
    pr.b_stat.setChecked(True)
    pr.draw_status()
    assert pr.view.status["in1.chk"] == "none" and "нет марки" in pr.toast.text()
    pr.layer("kip", False)
    assert "kip" in pr.view.hidden and pr.view.at(pr.view._rect(win.st.result.scheme.el("in1.pg1")).center() * pr.view.scale + pr.view.off) is None
    pr.layer("kip", True)
    assert not pr.view.hidden
    k = pr.view.scale
    pr.view.focus_mod("fire")
    assert pr.view.zone == "fire" and pr.view.scale > k
    pr.escape()
    assert pr.view.zone is None and pr.view.scale == pytest.approx(k)
    pr.set_format("А1")
    win.st.flush()
    assert pr.pages[0].fmt == "А1"


def test_modes_steps_and_progress(env, win):
    two(env, win)
    win.go("tu")
    assert win.preview.isVisible() and win.data.isVisible()
    win.set_mode("scheme")
    assert not win.data.isVisible()
    win.go("bld")
    assert win.data.isVisible()                                                     # режим у каждой страницы свой
    win.go("tu")
    assert not win.data.isVisible()
    win.set_mode("split")
    win.go("obj")
    win.step(1)
    assert win.key == "bld"
    assert win.nav.states["tu"][0] == "ok" and win.nav.stages[0].text(1) == "4/4"
    win.st.project.set("tu.h_gar", None)
    win.st.touch()
    win.st.flush()
    assert win.nav.states["tu"] == ("err", 1) and win.nav.stages[0].text(1) == "3/4"
    assert any(p == "tu#tu.h_gar" for _, _, p in __import__("vkapp.nav", fromlist=["left"]).left(win.st.project, win.st.result))


def test_search(env, win):
    two(env, win)
    items = win.commands()
    fn = next(f for k, t, f in items if t == "Гарантированный напор, хоз.-питьевой")
    fn()
    assert win.key == "tu"
    fn = next(f for k, t, f in items if t.startswith("Клапан обратный"))
    fn()
    assert win.key == "select" and win.sel.el().block == "KLAPAN_OBR"
    from vkapp.dialogs import Search
    d = Search(win, items)
    d.edit.setText("гарант напор")
    assert d.list.count() == 2
    d.edit.setText("нет такого поля")
    assert d.list.count() == 0
    d.deleteLater()


def test_history_dialog(env, win):
    from vkapp.dialogs import History
    two(env, win)
    for v in (45, 50, 55):
        win.st.project.set("tu.h_gar", float(v))
        win.st.touch()
    win.st.flush()
    d = History(win.st, win)
    assert d.list.count() == 4 and "50 м → 55 м" in d.list.item(0).text()
    d.list.setCurrentRow(2)
    d.back()
    assert win.st.project.data["tu"]["h_gar"] == 45 and len(win.st.history) == 1 and len(win.st.future) == 2
    d = History(win.st, win)
    d.list.setCurrentRow(0)
    d.back()
    assert win.st.project.data["tu"]["h_gar"] == 55


def test_settings(env, win):
    from vkapp.dialogs import Settings
    from vkapp.style import C
    d = Settings(win.st, win)
    d.c_theme.setCurrentIndex(d.c_theme.findData("dark"))
    d.c_theme.activated.emit(d.c_theme.currentIndex())
    assert C.dark and win.st.cfg["theme"] == "dark"
    d.c_theme.setCurrentIndex(d.c_theme.findData("light"))
    d.c_theme.activated.emit(d.c_theme.currentIndex())
    assert not C.dark
    d.defs["obj.gip"].w.setText("Иванов")
    d.defs["obj.gip"].w.textEdited.emit("Иванов")
    p = win.st.new_project()
    assert p.data["obj"]["gip"] == "Иванов"
    d.deleteLater()


def test_home(env, win):
    from vkapp.widgets import RowButton
    win.go("home")
    assert {b.full for b in win.home.findChildren(RowButton)} >= {"Без насосов", "Дом с двумя зонами"}
    two(env, win)
    win.app.processEvents()
    assert any("Число струй" in b.full for b in win.home.findChildren(RowButton) if b.isVisible())


def test_scheme_window(env, win):
    two(env, win)
    win.scheme_window()
    o = win.other.preview
    assert o.pages and o.view.pic is not None
    win.st.project.set("ps.n_work", 1)
    win.st.touch()
    win.st.flush()
    assert o.pages[0].scheme.el("zone0.3.p") is None


def test_units_in_field(env, win):
    two(env, win)
    e = field(win, "tu", "tu.h_gar")
    type_in(e, "4,5 бар")
    win.st.flush()
    assert win.st.project.data["tu"]["h_gar"] == pytest.approx(45.887, abs=1e-2)
    e.w.editingFinished.emit()
    assert e.w.text() == "45,887"


def test_comments_then_issue(env, win, tmp_path, monkeypatch):
    two(env, win)
    win.st.cfg["out"] = str(tmp_path)
    win.st.recompute()
    win.go("docs")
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
    win.go("docs")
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
    assert win.st.result.scheme and {g.key for g in win.st.result.missing} == {"zone2.h_c", "new2.u"} and len(win.st.project.data["zones"]) == 3
    z.drop(2)
    win.st.flush()
    assert not win.st.result.missing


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


def test_zone_fire_rows(env, win):
    """Отметки ПК по зонам появляются в таблице зон, когда выбрана своя пожарная группа на зону."""
    from PySide6.QtWidgets import QLabel
    two(env, win)
    win.go("zones")
    page = win.stack.currentWidget()

    def titles():
        return {a.text() for a in page.findChildren(QLabel) if a.isVisibleTo(page)}
    assert "Отметка диктующего ПК" not in titles() and "Назначение" in titles()
    win.st.project.set("fire.zoning", "zones")
    win.st.touch()
    win.st.recompute()
    win.app.processEvents()
    assert "Отметка диктующего ПК" in titles()


def enter(e, text):
    """Вписать значение в быстрый редактор и нажать Enter."""
    e.e.w.setFocus()
    type_in(e.e, text)
    QTest.keyClick(e.e.w, Qt.Key.Key_Return)


def quick(root, key):
    from vkapp.fix import QuickEdit
    return next(q for q in root.findChildren(QuickEdit) if q.key == key and q.isVisibleTo(root))


def test_need_bar_fills_project(win):
    """Четыре числа в красной полосе над схемой — и схема настоящая, полоса уходит."""
    w = win
    need = w.preview.need
    for n, (key, text) in enumerate((("bld.floors", "9"), ("tu.h_gar", "3 бар"), ("zone0.h_c", "4"), ("new0.u", "160"))):
        assert len(w.st.result.missing) == 4 - n
        q = quick(need, key)
        assert "условно" in q.e.w.placeholderText()
        enter(q, text)
        w.st.flush()
        w.app.processEvents()
    d = w.st.project.data
    assert not w.st.result.missing and not need.isVisibleTo(w.preview) and w.preview.pages
    assert d["bld"]["floors"] == 9 and d["tu"]["h_gar"] == pytest.approx(30.59, abs=.01) and d["zones"][0]["h_c"] == 4 and d["consumers"][0]["u"] == 160


def test_need_bar_keeps_typing(win):
    """Пока значение не записано, пересчёт из другого места не стирает набранное."""
    q = quick(win.preview.need, "tu.h_gar")
    q.e.w.setFocus()
    type_in(q.e, "4")
    win.st.project.set("bld.floors", 9)
    win.st.recompute()
    win.app.processEvents()
    assert quick(win.preview.need, "tu.h_gar") is q and q.e.w.text() == "4" and win.st.project.data["tu"]["h_gar"] is None
    QTest.keyClick(q.e.w, Qt.Key.Key_Return)
    win.st.flush()
    assert [g.key for g in win.st.result.missing] == ["zone0.h_c", "new0.u"]


def test_journal_inline_and_jump(env, win):
    """В журнале значение вписывают прямо в строку, двойной щелчок открывает поле."""
    two(env, win)
    p = win.st.project
    p.set("tu.h_gar", None)
    p.set("obj.code", None)
    win.st.recompute()
    win.go("journal")
    t = win.jour.t
    win.app.processEvents()
    rows = {t.item(i, 0).data(Qt.ItemDataRole.UserRole).code: i for i in range(t.rowCount())}
    assert t.item(rows["in:tu.h_gar"], 0).text() == "не хватает" and t.item(rows["in:obj.code"], 0).text() == "не заполнено"
    t.selectRow(rows["in:obj.code"])
    assert not win.jour.edit.isEnabled()                                    # комментарий к пустому полю не нужен
    enter(quick(t, "tu.h_gar"), "42")
    win.st.flush()
    assert p.data["tu"]["h_gar"] == 42 and not win.st.result.missing
    b = quick(t, "fire.confirmed")
    b.e.w.setChecked(True)
    win.st.flush()
    assert p.data["fire"]["confirmed"] and not any(c.code == "fire:confirm" for c in win.st.result.journal)
    i = next(i for i in range(t.rowCount()) if t.item(i, 0).data(Qt.ItemDataRole.UserRole).code == "in:obj.code")
    t.selectRow(i)
    win.jour.jump()
    win.app.processEvents()
    assert win.key == "obj" and win.focusWidget() is win.stack.currentWidget().findChild(Form).rows["obj.code"][1].w


def test_go_to_zone_and_new_consumer(win):
    win.go("zones#zone0.h_c")
    assert win.focusWidget() is win.stack.currentWidget().eds[(0, "h_c")].w
    win.go("cons#new0.u")
    page = win.stack.currentWidget()
    assert len(win.st.project.data["consumers"]) == 1 and win.focusWidget() is page.eds[(0, "u")].w


def test_consumers_page(env, win, monkeypatch):
    """Расходы строки и здания видны сразу; поиск потребителя по части слова; помощник общепита."""
    from vkapp import pages_in
    two(env, win)
    win.go("cons")
    page = win.stack.currentWidget()
    assert page.outs[0][0].text() == "2,702" and page.t_flow.item(0, 0).text() == "Общий" and page.t_flow.item(0, 5).text() == "4,237"
    page.add()
    e = page.eds[(2, "type")]
    e.w.lineEdit().setText("блюда в зале")
    e.w.lineEdit().editingFinished.emit()
    win.st.flush()
    c = win.st.project.data["consumers"][2]
    assert c["type"] == "Предприятие питания, блюда в зале"
    dlg = pages_in.FoodDialog(page)
    dlg.eds["seats"].w.setText("50")
    dlg.eds["seats"].w.textEdited.emit("50")
    assert dlg.result_ == {"u": 1188, "u_hr": 220}
    monkeypatch.setattr(pages_in.FoodDialog, "exec", lambda self: (self.result_.update(u=1188, u_hr=220), 1)[1])
    page.helper(2, True)
    win.st.flush()
    assert c["u_hr"] == 220 and page.outs[2][2].text() == "14,26" and page.t_bal.item(page.t_bal.rowCount() - 1, 0).text() == "Итого"
