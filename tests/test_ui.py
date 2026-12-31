"""Окно программы: ввод, живой пересчёт, ручная замена, правка схемы, откат, комментарии, выпуск, восстановление."""
import os
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QPointF, Qt  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QMessageBox, QWidget  # noqa: E402

import main  # noqa: E402
from vkapp.widgets import Form  # noqa: E402
from vkcore.project import Project  # noqa: E402
from vkcore.schema import new_data  # noqa: E402


@pytest.fixture
def win(env, tmp_path, monkeypatch):
    monkeypatch.setenv("VK_HOME", str(tmp_path / "home"))
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda t, v, tb: errors.append(v))
    app, w, left = main.window()
    assert left is None
    w.docs.c_files.setChecked(False)       # тесты в сеть не ходят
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
    was = win.st.result
    for _ in range(100):                                      # таймер пересчёта, без явного вызова; на машине сборки бывают задержки
        if win.st.result is not was:
            break
        QTest.qWait(100)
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
    assert s.shown[0].ok and s.el().pos == win.st.result.scheme.el("zone1.1.p").pos and s.cur in s.panels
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
    assert 0 < len(s.rows) < len(win.st.result.scheme.spec)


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
    assert not d.c_acc.isEnabled()                      # у новых тем акцент свой
    d.themes.pick(d.themes.keys.index("night"))
    assert C.dark and win.st.cfg["theme"] == "night"
    d.themes.pick(d.themes.keys.index("light"))
    assert not C.dark and d.c_acc.isEnabled()
    d.themes.pick(d.themes.keys.index("tandem"))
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


def answer(win, code, text=""):
    """Карточка замечания в журнале и её кнопка."""
    from PySide6.QtWidgets import QFrame, QPushButton
    win.app.processEvents()
    f = next(f for f in win.jour.findChildren(QFrame) if f.property("code") == code and f.isVisibleTo(win.jour))
    return next(b for b in f.findChildren(QPushButton) if b.text() == text) if text else f


def test_answers_then_issue(env, win, tmp_path, monkeypatch):
    """Ответ кнопкой: поле меняется или решение записано; решённое можно вернуть. Выпуск открыт и без ответов."""
    two(env, win)
    p = win.st.project
    win.st.cfg["out"] = str(tmp_path)
    win.st.recompute()
    win.go("docs")
    assert win.docs.b.isEnabled() and "без ответа: 4" in win.docs.stop.text()
    win.go("journal")
    answer(win, "fire:confirm", "Подтверждаю").click()
    assert p.data["fire"]["confirmed"] and len(win.st.result.open_warnings(p.comments)) == 3
    answer(win, "fire:reserve", "Оставить без запаса").click()
    assert p.comments["fire:reserve"] and len(win.st.result.open_warnings(p.comments)) == 2
    win.jour.toggle("done")
    answer(win, "fire:reserve", "Вернуть").click()
    assert len(win.st.result.open_warnings(p.comments)) == 3
    answer(win, "pump:pn0", "Выбрать другой насос").click()
    assert win.key == "select"
    win.go("journal")
    win.jour.accept_all()
    assert not win.st.result.open_warnings(p.comments)
    win.go("docs")
    assert "Замечаний нет" in win.docs.stop.text()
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


def test_norm_ticks_live_in_the_base(env, win, monkeypatch):
    """Сверка норм — на странице «Нормы», журнал о ней молчит. Новое значение снимает галочку."""
    two(env, win)
    win.go("norms")
    t = win.norms.t
    assert not [c for c in win.st.result.journal if c.code == "norms:unverified"]
    n = t.rowCount()
    assert 30 < n < len(win.st.norms.data) - 20 and win.norms.count.text() == f"сверено 0 из {n}"
    for i in range(t.rowCount()):
        t.item(i, 0).setCheckState(Qt.CheckState.Checked)
    assert win.norms.count.text() == f"сверено {n} из {n}"
    from PySide6.QtWidgets import QDialog, QLineEdit
    monkeypatch.setattr(QDialog, "exec", lambda d: d.findChildren(QLineEdit)[0].setText("21") or 1)
    row = next(i for i in range(n) if t.item(i, 1).text() == "Свободный напор у диктующего прибора")
    t.selectRow(row)
    win.norms.edit()
    assert win.st.norms.data["h_free"]["value"] == 21 and not win.st.norms.data["h_free"]["verified"]
    assert win.norms.count.text() == f"сверено {n - 1} из {n}"
    win.norms.b_all.click()
    assert t.rowCount() > n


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


def test_quick_start_page(win):
    """Новый объект: ответы сразу строят схему, подсказка делит здание на зоны."""
    from PySide6.QtWidgets import QPushButton
    win.new()
    assert win.key == "quick" and not win.preview.need.isVisibleTo(win.preview)
    q = win.quick
    for k, t in (("bld.floors", "18"), ("bld.flats", "216"), ("tu.h_gar", "40"), ("tu.h_gar_fire", "35"), ("*h", "5,5")):
        type_in(q.eds[k], t)
    win.st.flush()
    assert q.b_people.isVisible() and "540" in q.b_people.text()
    q.b_people.click()
    assert q.eds["*u"].value == 540 and not win.st.result.missing
    next(b for b in q.tips.findChildren(QPushButton) if b.text() == "Применить").click()
    d = win.st.project.data
    assert [z["floors"] for z in d["zones"]] == ["1–9", "10–18"] and [c["u"] for c in d["consumers"]] == [270, 270] and len(win.st.result.groups) >= 3
    type_in(q.eds["bld.floors"], "16")
    win.st.flush()
    assert [z["floors"] for z in d["zones"]] == ["1–8", "9–16"]


def test_building_section(env, win):
    """Граница зон на разрезе тянется мышью, отметки в таблице меняются."""
    two(env, win)
    win.go("zones")
    page = win.stack.currentWidget()
    assert not page.sect.isVisible()
    page.b_view.setChecked(True)
    win.app.processEvents()
    b = page.house
    y = b.edge(0)
    QTest.mousePress(b, Qt.MouseButton.LeftButton, pos=QPointF(100, y).toPoint())
    assert b.grab == 0
    QTest.mouseMove(b, QPointF(100, y - 3 * b.fh).toPoint())
    QTest.mouseRelease(b, Qt.MouseButton.LeftButton, pos=QPointF(100, y - 3 * b.fh).toPoint())
    z = win.st.project.data["zones"]
    assert [a["floors"] for a in z] == ["1–12", "13–18"] and page.eds[(1, "z_low")].value == 37.1 and win.st.cfg["section"]
    win.st.undo()
    assert zoning_tops(win) == [9, 18]


def zoning_tops(win):
    from vkcore import zoning
    return zoning.bounds(win.st.project.data)


def test_paste_from_excel(env, win, monkeypatch):
    from PySide6.QtGui import QGuiApplication

    from vkapp import pages_in
    two(env, win)
    win.go("cons")
    page = win.stack.currentWidget()
    QGuiApplication.clipboard().setText("Офис\t24\nКафе\t100\t8")
    monkeypatch.setattr(pages_in.PasteDialog, "exec", lambda self: 1)
    page.paste()
    win.st.flush()
    c = win.st.project.data["consumers"]
    assert len(c) == 4 and c[2]["name"] == "Офис" and c[3]["n"] == 8 and page.eds[(3, "u")].value == 100


def test_families_page(env, win):
    """Серия на всю группу, другой изготовитель, очистка; пропущенная позиция открывается по ссылке."""
    two(env, win)
    win.go("select")
    s = win.sel
    s.set_view("groups")

    def row(block):
        return next(a for a in s.fams.rows if a.f.block == block)
    row("KRAN").apply()
    assert row("KRAN").f.done == 31
    a = row("ZATVOR_K")
    assert a.pick.count() > 2 and not a.b_clear.isEnabled()
    a.apply()
    a = row("ZATVOR_K")
    first = a.f.marks
    assert a.f.done == 13 and len(first) == 1 and a.b_clear.isEnabled()
    i = next(i for i in range(a.pick.count()) if a.pick.itemData(i)[0] not in ("*", first[0].split()[0]))
    a.pick.setCurrentIndex(i)
    a.apply()
    assert row("ZATVOR_K").f.marks != first and row("KRAN").f.done == 31
    row("ZATVOR_K").wipe()
    assert row("ZATVOR_K").f.done == 0
    win.app.processEvents()
    a = row("MANOMETR")
    assert a.pick.count() == 2 and not a.maker.isVisible()                 # манометры теперь есть в базе
    a.pick.setCurrentIndex(1)
    assert a.maker.isVisible()
    a.maker.setText("Завод")
    a.model.setText("ТМ-510")
    a.apply()
    assert {e.model for e in win.st.result.scheme.els if e.block == "MANOMETR"} == {"ТМ-510"}
    s.fams.single.emit("in1.f")
    assert s.view_ == "list" and s.el().block == "FILTR"


def test_trio(env, win):
    two(env, win)
    win.go("select")
    s = win.sel
    s.go("zone0")
    assert s.trio.isVisible() and not s.t.isVisible() and len(s.trio.picks) == 3
    s.trio.take.emit(s.trio.picks[1].o.rec)
    assert win.st.result.positions["zone0"].by_user and s.trio.picks[0].head == "Выбран вами"
    s.set_full()
    assert s.t.isVisible() and not s.trio.isVisible()
    s.go("in1.chk")
    assert s.t.isVisible() and not s.b_full.isVisible()


def test_variants_dialog(env, win):
    from vkapp.variants import VariantsDialog
    two(env, win)
    d = VariantsDialog(win.st, win)
    assert d.c["now"] == 1 and len(d.c["heads"]) == 4
    d.why.setText("дешевле")
    d.take(2)
    assert win.st.project.data["ps"]["n_work"] == 3 and win.st.project.variants[0]["why"] == "дешевле" and win.st.result.groups[0].n_work == 3


def test_viewer(env, win, monkeypatch):
    """Просмотр до выпуска: пустое место заполняется щелчком, поле программы открывается."""
    from PySide6.QtCore import QUrl

    from vkapp.viewer import Viewer
    two(env, win)
    v = Viewer(win.st, win, win.go)
    i = next(i for i, d in enumerate(v.docs) if d.key == "task:ЭОМ")
    v.list.setCurrentRow(i)
    assert "Задание разделу ЭОМ" in v.text.toPlainText() and "пустых мест" in v.list.item(i).text()
    n = v.docs[i].blanks
    monkeypatch.setattr("vkapp.viewer.QInputDialog.getText", lambda *a, **k: ("0,75", True))
    v.click(QUrl("fill:ЭОМ|dr.p"))
    assert win.st.project.fills == {"ЭОМ|dr.p": "0,75"} and v.docs[i].blanks == n - 1 and v.list.currentRow() == i and "0,75" in v.text.toPlainText()
    v.click(QUrl("go:room#room.door_w"))
    assert win.key == "room"


def test_changes_card(env, win, tmp_path, monkeypatch):
    """После правки видно, что переделать; «Выпустить изменённые» выпускает только это."""
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    two(env, win)
    win.st.cfg["out"] = str(tmp_path)
    win.go("docs")
    win.docs.issue()
    assert not win.docs.diff.isVisible()
    win.st.project.set("ps.n_work", 3)
    win.st.touch()
    win.st.flush()
    assert win.docs.diff.isVisible() and "task:ЭОМ" in win.docs.c.docs
    win.docs.issue(win.docs.c)
    a, b = win.st.project.issues
    assert b["part"] and len(b["files"]) < len(a["files"]) and not win.docs.diff.isVisible() and win.docs.t.item(1, 2).text() == "актуален"


def test_remarks_on_scheme(env, win, monkeypatch):
    """Метка ставится на элемент, щелчок по ней открывает список, закрытая со схемы уходит."""
    two(env, win)
    win.go("tu")
    pr, v = win.preview, win.preview.view
    pr.remark("fire.prv", None, "проверить настройку")
    assert win.key == "scheme" and win.sch.cur()["n"] == 1 and v.pins[0][0] == 1 and v.pin == 1
    assert win.nav.states["scheme"] == ("warn", 1)
    win.go("tu")
    v.show_pin(1)
    QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=v.pin_rect(v.pins[0][1]).center().toPoint())
    assert win.key == "scheme"
    monkeypatch.setattr("vkapp.pages_out.QInputDialog.getMultiLineText", lambda *a, **k: ("исправлено", True))
    win.sch.reply()
    assert win.st.project.remarks[0]["state"] == "answered" and v.pins[0][2] == "answered"
    win.sch.finish()
    assert not v.pins and win.nav.states["scheme"][0] == "ok"
    win.st.undo()
    assert v.pins


def test_objects_page(env, win, tmp_path):
    two(env, win)
    win.write(tmp_path / "дом.vkproj")
    q = Project()
    q.set("obj.code", "9-ВК")
    q.set("obj.name", "Детский сад")
    q.save(tmp_path / "сад.vkproj")
    win.go("objects")
    o = win.objs
    assert not win.preview.isVisible() and o.t.rowCount() == 1 and o.t.item(0, 0).text() == "ПРИМЕР-3-ВК" and o.t.item(0, 3).text().startswith("вопросов")
    win.st.cfg["objects_dir"] = str(tmp_path)
    o.turn("all")
    assert o.t.rowCount() == 2
    o.find.setText("сад")
    assert o.t.rowCount() == 1 and o.t.item(0, 0).text() == "9-ВК"
    o.t.selectRow(0)
    o.go()
    assert win.key == "home" and win.st.project.data["obj"]["code"] == "9-ВК"


def test_journal_inline_and_jump(env, win):
    """В журнале значение вписывают прямо в карточку, кнопка открывает поле. Пустым полям ответ не нужен."""
    two(env, win)
    p = win.st.project
    p.set("tu.h_gar", None)
    p.set("obj.code", None)
    win.st.recompute()
    win.go("journal")
    win.app.processEvents()
    enter(quick(win.jour, "tu.h_gar"), "42")
    win.st.flush()
    assert p.data["tu"]["h_gar"] == 42 and not win.st.result.missing
    win.jour.toggle("soft")
    answer(win, "in:obj.code", "Открыть").click()
    win.app.processEvents()
    assert win.key == "obj" and win.focusWidget() is win.stack.currentWidget().findChild(Form).rows["obj.code"][1].w


def test_enter_goes_to_next_blank(env, win):
    """Enter ведёт к следующему пустому полю страницы, потом к нужному на другой странице, в конце — к кнопке «Дальше»."""
    from vkapp.widgets import Edit
    win.go("bld")
    e = field(win, "bld", "bld.floors")
    type_in(e, "9")
    QTest.keyClick(e.w, Qt.Key.Key_Return)
    a = win.focusWidget().parentWidget()
    assert isinstance(a, Edit) and a.key == "bld.z_pump" and win.key == "bld"
    e = field(win, "bld", "bld.flats")
    type_in(e, "72")
    QTest.keyClick(e.w, Qt.Key.Key_Return)
    assert win.key == "tu" and win.focusWidget().parentWidget().key == "tu.h_gar"
    assert win.b_gap.isVisible() and win.b_gap.text().startswith("К пустому: гарантированный напор")
    win.b_gap.click()
    assert win.focusWidget().parentWidget().key == "tu.h_gar"
    two(env, win)
    assert not win.b_gap.isVisible()
    e = field(win, "tu", "tu.q_day")
    e.w.setFocus()
    QTest.keyClick(e.w, Qt.Key.Key_Return)
    assert win.focusWidget() is win.b_next


def test_short_pages(env, win):
    """Сверху главные поля, остальные свёрнуты; переход к свёрнутому полю разворачивает их; неверное не прячется."""
    two(env, win)
    win.go("fire")
    form = win.stack.currentWidget().findChild(Form)
    shown = [k for k, r in form.rows.items() if r[1].isVisible()]
    assert "fire.jets" in shown and "fire.nozzle" not in shown and len(shown) <= 11 and "Ещё" in form.b_more.text()
    win.st.project.set("fire.jet_h", 2.0)
    win.go("fire#fire.nozzle")
    assert form.rows["fire.nozzle"][1].isVisible() and "Свернуть" in form.b_more.text()
    form.toggle()
    assert win.st.cfg["wide"]["fire"] is False and not form.rows["fire.nozzle"][1].isVisible()
    win.go("ps")
    form = win.stack.currentWidget().findChild(Form)
    win.st.project.set("ps.prv_n", 500)
    win.st.touch()
    win.st.flush()
    assert not form.wide and form.rows["ps.prv_n"][1].isVisible()


def test_second_unit(env, win):
    two(env, win)
    e = field(win, "tu", "tu.h_gar")
    assert e.alt.isVisible() and e.alt.text().startswith("= 0,39 МПа; до предела 45 м ещё 5 м")
    type_in(e, "60")
    assert "выше предела" in e.alt.text()
    e.unit.setCurrentText("МПа")
    assert e.alt.text().startswith("= 60,00 м")


def test_confirm_assumptions(env, win):
    two(env, win)
    win.go("fire")
    n = len(win.st.project.assumed())
    assert win.b_ok.isVisible() and win.b_ok.text().endswith(str(len(win.st.project.assumed({"fire", "aupt"}))))
    win.b_ok.click()
    assert not win.b_ok.isVisible() and 0 < len(win.st.project.assumed()) < n
    win.home.confirm.emit()
    assert not win.st.project.assumed()
    win.st.undo()
    win.st.undo()
    assert len(win.st.project.assumed()) == n


def test_scheme_follows_page_and_field(env, win):
    """Страница открыта — её узел крупно; курсор в поле — на схеме рамка у того, что оно меняет."""
    two(env, win)
    v = win.preview.view
    win.go("fire")
    win.app.processEvents()
    assert v.zone == "fire" and win.preview.mini.isVisible()
    win.go("ps")
    assert v.zone == "zone0"
    field(win, "ps", "ps.n_res_fire").w.setFocus()
    win.app.processEvents()
    assert v.glow[0] == ["fire"] and v.zone == "fire"
    field(win, "ps", "ps.n_work").w.setFocus()
    assert v.glow == (["zone0", "zone1"], "число и марку насосов, DN ветвей")
    win.go("obj")
    win.app.processEvents()
    assert v.zone is None and v.fit
    m = win.preview.mini
    win.go("fire")
    win.app.processEvents()
    c = v._r(next(a for a in v.page.scheme.mods if a.key == "zone1").rect).center() * (m.width() / v.page.w)
    QTest.mouseClick(m, Qt.MouseButton.LeftButton, pos=c.toPoint())
    assert v.zone == "zone1"
    win.st.cfg["follow"] = False
    win.go("wt")
    assert v.zone == "zone1"


def test_why_on_screen(env, win):
    """Число на обзоре разбирается во всплывающем окне, на странице «Расчёт» — над протоколом."""
    two(env, win)
    win.explain("zone1:h_t")
    w = win.popup.view.w
    assert w.value == "89,61 м" and len(w.parts) == 9
    win.popup.view.step.emit("zone1:h_t")
    assert win.key == "calc" and win.calc.key == "zone1:h_t" and win.calc.why.isVisible() and win.calc.text.isVisible()
    win.calc.explain("q_s_tot")
    assert win.calc.why.w.step.title == "Здание: секундный расход, общий"
    win.calc.why.go.emit("zones#zone1.h_h")
    assert win.key == "zones" and win.focusWidget() is win.stack.currentWidget().eds[(1, "h_h")].w


def test_theme_change_is_fast(env, win):
    """Оформляется только видимое: остальные страницы ждут, пока их откроют."""
    two(env, win)
    win.go("fire")
    win.st.cfg["theme"] = "night"
    win.apply_style()
    pages = [win.stack.widget(i) for i in range(win.stack.count())]
    assert [p for p in pages if getattr(p, "dressed", -1) == win.st.style] == [win.stack.currentWidget()]
    win.go("bld")
    assert win.stack.currentWidget().dressed == win.st.style
    win.st.cfg["theme"] = "light"
    win.apply_style()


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


# ---------------------------------------------------------------- помещение
def pull(v, a, b):
    """Протянуть мышью от точки к точке."""
    a, b = a.toPoint(), b.toPoint()
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=a)
    for i in range(1, 9):
        QTest.mouseMove(v, a + (b - a) * i / 8)
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=b)


def room_page(env, win):
    two(env, win)
    win.st.project.data["room"].update(l=9.0, w=6.0, h=3.0)
    win.st.snap()
    win.st.recompute()
    win.resize(1500, 860)
    win.go("room")
    win.app.processEvents()
    pg = win.stack.currentWidget()
    pg.set_view("plan")
    pg.view.repaint()
    return pg


def test_room_unit_is_dragged_and_the_rest_stays(env, win):
    pg = room_page(env, win)
    v, u = pg.view, pg.pl.unit("fire")
    was = {a.key: (a.x, a.y) for a in pg.pl.units}
    c = ((u.rect[0] + u.rect[2]) / 2 + 0.25, (u.rect[1] + u.rect[3]) / 2, 0.0)
    pull(v, v.scr(c), v.scr((c[0] - 0.5, c[1], 0.0)))
    now = {a.key: (a.x, a.y) for a in pg.pl.units}
    assert now["fire"][0] == pytest.approx(was["fire"][0] - 0.5, abs=0.06)
    assert {k: v for k, v in now.items() if k != "fire"} == {k: pytest.approx(v) for k, v in was.items() if k != "fire"}
    assert win.st.project.layout["units"]["fire"]["x"] == now["fire"][0] and v.sel == "fire" and pg.item.isVisible()
    win.st.undo()
    win.app.processEvents()
    assert win.st.project.layout == {} and pg.pl.unit("fire").x == was["fire"][0]


def test_room_drag_into_a_wall_warns(env, win):
    pg = room_page(env, win)
    v, u = pg.view, pg.pl.unit("fire")
    c = ((u.rect[0] + u.rect[2]) / 2 + 0.25, (u.rect[1] + u.rect[3]) / 2, 0.0)
    pull(v, v.scr(c), v.scr((c[0], c[1] - 0.4, 0.0)))
    assert any(a.level == "norm" and "fire" in a.keys and "до стены" in a.text for a in pg.pl.problems) and "fire" in v.bad()
    pg.again()
    assert not any(a.level == "norm" for a in pg.pl.problems)


def test_room_inlet_goes_to_another_wall(env, win):
    pg = room_page(env, win)
    v, pl = pg.view, pg.pl
    pull(v, v.scr(pl.point(pl.opening("in1"), -0.42)), v.scr((pl.l + 0.3, 5.0, 0.0)))
    o = win.st.project.layout["ports"]["in1"]
    assert o["wall"] == "E" and o["at"] == pytest.approx(5.0, abs=0.1) and pg.pl.opening("in1").manual
    assert not pg.frozen()                                     # агрегаты не двигали — программа переставила их под новый ввод
    d = pg.pl.door
    pull(v, v.scr((pl.point(d)[0], pl.point(d)[1] + d.w / 2, 0.0)) if d.wall in "EW" else v.scr((pl.point(d)[0] + d.w / 2, pl.point(d)[1], 0.0)), v.scr((4.0, 6.1, 0.0)))
    assert win.st.project.layout["door"]["wall"] == "N"


def test_room_numbers_set_place_and_size(env, win):
    pg = room_page(env, win)
    pg.choose("fire")
    type_in(pg.eds["x"], "3,5")
    assert pg.pl.unit("fire").x != 3.5                          # ещё не дописано
    QTest.keyClick(pg.eds["x"].w, Qt.Key.Key_Return)
    assert pg.pl.unit("fire").x == 3.5 and pg.eds["x"].w.text() == "3,5"
    type_in(pg.eds["x"], "1,2")                                 # там уже стоят другие насосы
    QTest.keyClick(pg.eds["x"].w, Qt.Key.Key_Return)
    assert pg.pl.unit("fire").x == 3.5 and pg.eds["x"].w.text() == "3,5" and "Сюда нельзя" in pg.hint.text()
    type_in(pg.eds["l"], "2")
    assert pg.pl.unit("fire").l == 2.0 and pg.b_def.isVisible()
    pg.default()
    assert pg.pl.unit("fire").l != 2.0
    rot = pg.pl.unit("fire").rot
    QTest.keyClick(pg.view, Qt.Key.Key_R)
    assert pg.pl.unit("fire").rot == (rot + 90) % 360
    x = pg.pl.unit("fire").x
    QTest.keyClick(pg.view, Qt.Key.Key_Right)
    assert pg.pl.unit("fire").x == pytest.approx(x + 0.05)
    pg.away("fire", True)
    assert pg.pl.unit("fire") is None and not pg.item.isVisible()
    pg.away("fire", False)
    assert pg.pl.unit("fire").placed


def test_room_is_measured_in_plan_and_3d(env, win):
    pg = room_page(env, win)
    v = pg.view
    pg.b_measure.setChecked(True)
    for p in ((0.0, 0.0, 0.0), (9.0, 0.0, 0.0)):
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=v.scr(p).toPoint())
    assert v.sizes == [((0.0, 0.0, 0.0), (9.0, 0.0, 0.0))] and pg.b_erase.isEnabled()
    v.clear_sizes()
    pg.set_view("3d")
    win.app.processEvents()
    v.repaint()
    for p in ((0.0, 6.0, 0.0), (0.0, 6.0, 3.0)):               # высота по углу комнаты
        QTest.mouseClick(v, Qt.MouseButton.LeftButton, pos=v.scr(p).toPoint())
    assert v.sizes == [((0.0, 6.0, 0.0), (0.0, 6.0, 3.0))]
    v.clear_sizes()
    u = pg.pl.unit("panel")                                    # точка на грани — на самой грани, а не «где-то в воздухе»
    p, exact = v.snap(v.scr((7.5, 6.0, 1.5)))
    assert exact or p[1] == pytest.approx(6.0, abs=0.7)
    assert u.placed


def test_room_3d_turns_and_drags_on_the_floor(env, win):
    pg = room_page(env, win)
    pg.set_view("3d")
    v = pg.view
    win.app.processEvents()
    v.repaint()
    yaw = v.yaw
    pull(v, QPointF(6, 6), QPointF(60, 20))
    assert v.yaw != yaw
    v.look("iso")
    v.repaint()
    u = pg.pl.unit("fire")
    a = next(c for f in reversed(v.drawn) if f[1] == "fire" and v.at(c := f[0].boundingRect().center()) == "fire")          # видимое место, не закрытое трубой
    was, g = (u.x, u.y), v.ground(a)
    pull(v, a, v.scr((g[0], g[1] + 0.6, 0.0)))
    u = pg.pl.unit("fire")
    assert u.x == pytest.approx(was[0], abs=0.08) and u.y == pytest.approx(was[1] + 0.6, abs=0.08)


def test_room_suggests_its_size(env, win):
    pg = room_page(env, win)
    win.st.project.data["room"].update(l=None, w=None, h=None)
    win.st.recompute()
    assert pg.own.isVisible() and "наименьшее" in pg.own_text.text()
    pg.accept()
    d = win.st.project.data["room"]
    assert d["l"] == pg.pl.l and d["w"] == pg.pl.w and d["h"] and not pg.own.isVisible()


def test_room_materials_follow_the_mouse(env, win):
    """Пока агрегат тянут, меняются метры труб и потери; отпустили — напор насосов посчитан заново."""
    pg = room_page(env, win)
    win.st.project.set("ps.h_int", None)
    win.st.recompute()
    v, u = pg.view, pg.pl.unit("fire")
    texts = lambda: " ".join(q.text() for q in pg.stuff.findChildren(type(pg.hint)))
    win.app.processEvents()
    before, head = texts(), next(g for g in win.st.result.groups if g.key == "fire").h
    assert "Отвод 90°" in before and "Подвес" in before and "Рама" in before and "Входят в напор насосов" in before
    seen = []
    v.moving.connect(lambda: seen.append(texts()))
    c = ((u.rect[0] + u.rect[2]) / 2 + 0.25, (u.rect[1] + u.rect[3]) / 2, 0.0)
    pull(v, v.scr(c), v.scr((c[0] + 2.5, c[1] + 0.5, 0.0)))
    assert seen and seen[-1] != before
    assert next(g for g in win.st.result.groups if g.key == "fire").h != head
    pg.set_view("3d")
    win.app.processEvents()
    v.repaint()
    assert any(f[1].startswith("m:") for f in v.drawn) and "DN" in v.part("m:0")
    v.supports = False
    kinds = {pg.pl.parts[int(f[3][2:])].kind for f in v.faces() if f[3].startswith("m:")}
    assert kinds and not kinds & {"hanger", "bracket", "stand", "clip"}


def test_room_shows_the_losses_the_calculation_uses(env, win):
    """Одно число на плане и в расчёте."""
    from PySide6.QtWidgets import QLabel

    from vkcore.units import fmt
    two(env, win)
    win.st.project.set("ps.h_int", None)
    win.st.recompute()
    win.go("room")
    win.app.processEvents()
    pg, used = win.stack.currentWidget(), win.st.result.x["hint"]
    text = " ".join(q.text() for q in pg.stuff.findChildren(QLabel))
    for k in ("zone0", "zone1", "fire"):
        assert used[k] == pg.pl.loss[k].used and f"{pg.pl.unit(k).name}: {fmt(used[k], 1, True)} м" in text


def test_room_refuses_a_collision(env, win):
    """На другой агрегат не поставить ни мышью, ни числом, ни стрелкой: возвращается на свободное место."""
    pg = room_page(env, win)
    v, u, o = pg.view, pg.pl.unit("fire"), pg.pl.unit("zone0")
    c = ((u.rect[0] + u.rect[2]) / 2 + 0.25, (u.rect[1] + u.rect[3]) / 2, 0.0)
    pull(v, v.scr(c), v.scr(((o.rect[0] + o.rect[2]) / 2, (o.rect[1] + o.rect[3]) / 2, 0.0)))
    assert not pg.pl.clash and "Сюда нельзя" in pg.hint.text()
    assert not any(k.code == "room:clash" for k in win.st.result.journal)
    pg.choose("fire")
    was = pg.pl.unit("fire").x, pg.pl.unit("fire").y
    pg.pl.unit("fire").x, pg.pl.unit("fire").y = o.x, o.y       # тот же отказ, если место пришло стрелкой или поворотом
    pg.store("fire")
    assert not pg.pl.clash and (pg.pl.unit("fire").x, pg.pl.unit("fire").y) == was


def test_room_shows_a_collision_made_by_size(env, win):
    """Размер — это факт: он принимается, но коллизия видна, и выпуск закрыт."""
    pg = room_page(env, win)
    pg.store("fire")
    pg.choose("fire")
    type_in(pg.eds["l"], "8")
    assert any(a.level == "clash" and a.p for a in pg.pl.problems) and "fire" in pg.view.bad()
    pg.view.repaint()
    from PySide6.QtWidgets import QLabel
    assert any(q.text().startswith("Коллизии:") for q in pg.faults.findChildren(QLabel))
    win.go("docs")
    assert any(c.code == "room:clash" for c in win.st.result.journal)


def test_room_flow_switch(env, win):
    """Стрелки потока: включены сразу, движение и сами стрелки выключаются, на другой странице таймер стоит."""
    pg = room_page(env, win)
    v = pg.view
    assert v.flow == "norm" and v.paths and v.beat.isActive()
    mine = [r for r, _ in v.paths if r.own == "fire"]
    assert mine and not any(r.q for r in mine)                   # без пожара пожарные насосы стоят, но направление видно
    pg.b_mode["fire"].click()
    v.repaint()
    assert any(r.own == "fire" and r.q for r, _ in v.paths)
    a = QWidget.grab(v).toImage()
    v.clock += 0.2
    assert QWidget.grab(v).toImage() != a                        # стрелки сдвинулись
    pg.b_move.click()
    assert not v.beat.isActive() and v.paths and win.st.cfg["room_motion"] is False
    pg.b_move.click()
    win.go("home")
    win.app.processEvents()
    assert not v.beat.isActive()
    win.go("room")
    win.app.processEvents()
    assert v.beat.isActive()
    pg.b_measure.click()
    assert not v.beat.isActive()                                  # при измерении картинка не мельтешит
    pg.b_measure.click()
    pg.b_flow.click()
    v.repaint()
    assert not v.beat.isActive() and not v.paths and pg.stream.isHidden() and win.st.cfg["room_flow"] is False


def test_room_flow_hint_and_picture(env, win):
    """Подсказка трубы — система, расход, скорость; пока вид поворачивают, рисуется упрощённый."""
    pg = room_page(env, win)
    v = pg.view
    pg.set_view("3d")
    v.repaint()
    fine = len(v.drawn)
    i = next(i for i, r in enumerate(v.runs) if not r.own and r.q > 0)
    assert "л/с" in v.part(f"r:{i}") and any(own.startswith("r:") for _, own, _, _ in v.drawn)
    v.cost = 999.0
    v.stir("turn")
    v.update()
    v.repaint()
    assert len(v.drawn) < fine / 2 and not v.paths
    v.settle.stop()
    v.rest()
    v.repaint()
    assert len(v.drawn) == fine and v.paths
    shot = v.shot
    v.touch()
    v.repaint()
    assert v.shot is shot                                         # подпись или размер тела не перерисовывают


def test_house_panel(env, win):
    """Сеть дома на странице «Зоны»: диаметр в таблице, кнопка «Взять в расчёт», поля зон закрыты."""
    two(env, win)
    win.go("zones")
    page = win.stack.currentWidget()
    pan, p = page.net, win.st.project
    assert pan.isVisible() and pan.t.rowCount() == len(win.st.result.x["house"][0, "В1"].segs) + 1
    pan.systems.group.buttons()[1].click()
    assert pan.key == (0, "Т3")
    pan.zones.group.buttons()[1].click()
    c = pan.t.cellWidget(0, 3)
    c.setCurrentIndex(c.findData(50.0))
    c.activated.emit(c.currentIndex())
    assert p.data["zones"][1]["net_dn"] == {"h:m0": 50} and win.st.result.x["house"][1, "Т3"].segs[0].manual
    c = pan.t.cellWidget(0, 3)
    c.setCurrentIndex(0)
    c.activated.emit(0)
    assert not p.data["zones"][1]["net_dn"]
    was = win.st.result.zones[0].group.h
    pan.b_use.click()
    assert p.data["net"]["on"] and win.st.result.zones[0].group.h > was + 3 and not page.eds[0, "h_c"].w.isEnabled()
    pan.b_use.click()
    assert not p.data["net"]["on"] and page.eds[0, "h_c"].w.isEnabled() and page.eds[0, "h_c"].w.text() == "4,5"
    win.st.replace(env.load("one"))                              # одна зона: переключатель зон прячется, ничего не падает
    win.app.processEvents()
    assert not pan.zones.isVisible()


def test_night_and_disk_panels(env, win):
    from vkapp.panels import DiskPanel, NightPanel, TankPanel
    two(env, win)
    win.go("ps")
    page, p = win.stack.currentWidget(), win.st.project
    n, t = page.findChild(NightPanel), page.findChild(TankPanel)
    assert n.card.isVisible() and n.hour.isVisible() and not t.isVisible() and n.b_way["tank"].isChecked()
    n.b_way["small"].click()
    assert p.data["ps"]["night"] == "small" and not n.hour.isVisible() and "Ночной насос" in n.l_way["small"].text()
    p.set("ps.reservoir", "yes")
    win.st.touch()
    win.st.flush()
    assert t.isVisible() and "застоя нет" in t.note.text()
    win.go("ps#ps.night")                                       # поле не потерялось: до него доходят поиск и замечания
    win.go("fire")
    k = win.stack.currentWidget().findChild(DiskPanel)
    assert k.isVisible() and k.t.rowCount() == len(win.st.result.x["disks"])
    p.set("fire.on", False)
    win.st.touch()
    win.st.flush()
    assert not k.isVisible()
    for name in ("night", "cad", "contrast"):
        win.st.cfg["theme"] = name
        win.apply_style()
        win.app.processEvents()


def test_assumptions_by_page(env, win):
    from PySide6.QtWidgets import QPushButton
    two(env, win)
    win.go("journal")
    p = win.st.project

    def press(text, i=0):
        win.app.processEvents()
        [b for b in win.jour.findChildren(QPushButton) if b.text() == text and b.isVisible()][i].click()
    n = len(p.assumed())
    assert not [b for b in win.jour.findChildren(QPushButton) if b.text() == "Верно"]
    press("Показать")
    press("Верно")
    assert len(p.assumed()) == n - 1
    press("Подтвердить страницу")
    assert len(p.assumed()) < n - 2
    press("Подтвердить все")
    assert not p.assumed()


def test_approve_plan(env, win):
    from PySide6.QtWidgets import QPushButton
    p = env.load("two", True)
    p.path = None
    win.st.replace(p)
    win.go("room")
    win.app.processEvents()
    next(b for b in win.stack.currentWidget().findChildren(QPushButton) if b.text() == "Утвердить план").click()
    win.app.processEvents()
    assert win.st.project.layout["approved"] and not any(c.code == "room:draft" for c in win.st.result.journal)
    assert not [b for b in win.stack.currentWidget().findChildren(QPushButton) if b.text() == "Утвердить план" and b.isVisible()]


def test_request_from_conditions_page(env, win, tmp_path, monkeypatch):
    """Кнопка на странице ТУ открывает запрос, его можно сохранить без выпуска."""
    from PySide6.QtWidgets import QFileDialog, QPushButton

    from vkapp import viewer
    seen = []
    monkeypatch.setattr(viewer.Viewer, "exec", lambda self: seen.append(self))
    monkeypatch.setattr(viewer.QDesktopServices, "openUrl", lambda u: True)
    win.go("tu")
    next(b for b in win.stack.currentWidget().findChildren(QPushButton) if b.text().startswith("Запрос")).click()
    v = seen[0]
    assert v.cur == "request" and not v.b_save.isHidden() and "Нагрузка" not in v.text.toPlainText()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "q.docx"), ""))
    v.b_save.click()
    assert (tmp_path / "q.docx").stat().st_size > 5000
    v.list.setCurrentRow(0)
    assert v.b_save.isHidden() and not win.docs.ch["request"].isChecked()


def test_bim_badge_and_pdf(env, win, monkeypatch):
    from vkcore import papers
    two(env, win)
    win.go("papers")
    assert any(a.paper.kind == papers.MODEL for a in papers.lines(win.papers.items))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    assert win.docs.c_pdf.isChecked()
    for k, c in win.docs.ch.items():
        c.setChecked(k == "note")
    win.docs.issue()
    rec = win.st.project.issues[-1]
    assert rec["files"][0].endswith("Комплект.pdf") and "pref.aged" in {k for f in win.findChildren(Form) for k in f.rows}
