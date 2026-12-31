"""Удобство 0.17: допущения по важности, наборы марок, схема без рамки, стартовый экран, строка чисел, меню."""
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton, QToolButton, QWidget
from test_ui import field, two, type_in, win  # noqa: F401

from vkcore import info, select, sets, sheet
from vkcore.answers import scale
from vkcore.engine import compute, rough
from vkcore.influence import Study, tries
from vkcore.result import Check
from vkcore.schema import FIELDS


def study(env, name="one"):
    p = env.load(name, True)
    r = env.run(p)
    s = Study(p, r, lambda q: rough(q, env.norms, env.db, env.rules, r), env.run)
    while s.step():
        pass
    return p, r, s


# ---------------------------------------------------------------- расчётная часть
def test_influence(env):
    """Напор сети двигает насосы, прямой участок до счётчика — нет; проект при проверке не меняется."""
    p = env.load("one", True)
    h = p.input_hash()
    p2, r, s = study(env)
    assert p2.input_hash() == h and s.done == s.total > 20
    nums, picks = s.important()
    keys = [e.key for e in nums]
    assert "tu.h_gar" in keys and all(a.dh >= b.dh for a, b in zip(nums, nums[1:], strict=False))
    assert all(FIELDS[e.key].kind in ("choice", "bool") or e.key.startswith("ps.n_") for e in picks)
    assert not s.effects["inlet.l_before"].matters
    # обещанный сдвиг подтверждает полный расчёт
    e = s.effects["tu.h_gar"]
    q = env.load("one", True)
    q.set("tu.h_gar", float(e.how.split()[0].replace(",", ".")))
    assert abs(abs(env.run(q).groups[0].h - r.groups[0].h) - e.dh) < 1.0


def test_tries_respect_limits():
    assert tries(FIELDS["bld.floors"], 1) == [2] and tries(FIELDS["ps.n_work"], 2) == [3, 1]
    assert tries(FIELDS["bld.corridor"], True) == [False] and tries(FIELDS["obj.name"], "дом") == []


def test_rough_matches_full(env):
    p = env.load("two", True)
    r = env.run(p)
    a = rough(p, env.norms, env.db, env.rules, r)
    assert [g.key for g in a.groups] == [g.key for g in r.groups] and all(abs(x.h - y.h) < 0.35 for x, y in zip(a.groups, r.groups, strict=True))


def test_sets(env, tmp_path):
    """Серии одного объекта ставятся на другой; испорченный файл набора не мешает работе."""
    p = env.load("two", True)
    r = env.run(p)
    select.fill_empty(p.elements, r, env.db.items)
    r = env.run(p)
    fs = {f.key: f for f in select.families(r)}
    select.put_own(p.elements, fs["FILTR"], "Мастерская", "Ф-1")
    s = sets.take(p, env.run(p))
    assert s["series"]["FILTR"] == [["Мастерская", "Ф-1"]] and s["pref.meter"]
    sets.save(tmp_path, {"Обычный": s})
    s = sets.load(tmp_path)["Обычный"]
    q = env.load("one", True)
    rq = env.run(q)
    n, blank = sets.put(q, rq, env.db.items, s)
    rq = env.run(q)
    marks = {f.key: f.marks for f in select.families(rq)}
    assert n > 20 and marks["FILTR"] == ["Мастерская Ф-1"] and f"{marks['KRAN'][0]}" == " ".join(s["series"]["KRAN"][0])
    assert q.data["pref"]["meter"] == s["pref.meter"]
    (tmp_path / sets.FILE).write_text("{", "utf-8")
    assert sets.load(tmp_path) == {} and sets.load(tmp_path / "нет") == {}


def test_bare_scheme(env):
    """Вид без рамки: те же трубы и элементы, лист меньше, исходный не изменён."""
    for name in ("two", "one", "none"):
        p = env.load(name, True)
        r = env.run(p)
        pg = sheet.compose(p, r)[0]
        at = [(e.key, e.x, e.y) for e in r.scheme.els]
        b = sheet.bare(pg)
        assert b.w * b.h < pg.w * pg.h * .75 and len(b.scheme.els) == len(r.scheme.els) and len(b.scheme.net) == len(r.scheme.net)
        assert at == [(e.key, e.x, e.y) for e in r.scheme.els]
        assert all(0 <= e.x + b.shift[0] <= b.w and 0 <= e.y + b.shift[1] <= b.h for e in b.scheme.els)


def test_scale():
    def c(a, b):
        return scale(Check("", "", "", a, b, "", "", ""))
    assert c("0,0 м (0 %)", "0…15 %") == (0, 0, 15, "%") and c("9,0 м", "10,0 м") == (9, 10, 10, "м") and c("0,17 м³/ч", "не меньше 0,85 м³/ч") == (0.17, 0.85, 0.85, "м³/ч")
    assert c("нет", "2 струи") is None and c("35,3 м", "NPSH_r + 0,5 м") is None and c("0,48 МПа", "45 м") is None


# ---------------------------------------------------------------- окно
def test_strip_and_rail(env, win):  # noqa: F811
    two(env, win)
    win.go("tu")
    assert win.strip.isVisible() and not win.strip.diffs
    type_in(field(win, "tu", "tu.h_gar"), "45")
    win.st.flush()
    assert win.strip.diffs["zone0"].startswith("▼")
    win.go("home")
    assert not win.strip.isVisible()
    win.side.fold(True)
    assert win.side.rail.isVisible() and not win.nav.isVisible() and win.st.cfg["rail"]
    b = win.side.bs[4][0]
    assert b.property("st") != "on" and any(a.text().startswith("Пожаротушение") for a in win.side.items(2).actions())
    next(a for a in win.side.items(2).actions() if a.text().startswith("Пожаротушение")).trigger()
    assert win.key == "fire" and b.property("st") == "on"


def test_place_auto(env, win):  # noqa: F811
    """Длинный лист ложится под поля сам; выбор руками запоминается."""
    two(env, win)
    assert win.below
    win.preview.b_place.click()
    assert not win.below and win.st.cfg["place"] == "right"
    two(env, win)
    assert not win.below


def test_two_columns(env, win):  # noqa: F811
    two(env, win)
    win.resize(1500, 800)
    win.st.cfg["place"] = "below"
    win.place()
    e, z = field(win, "tu", "tu.number"), field(win, "tu", "tu.h_max")
    win.app.processEvents()
    assert z.mapTo(win, z.rect().topLeft()).x() > e.mapTo(win, e.rect().topLeft()).x() + 200
    win.st.cfg["place"] = "right"
    win.place()
    win.app.processEvents()
    assert abs(z.mapTo(win, z.rect().topLeft()).x() - e.mapTo(win, e.rect().topLeft()).x()) < 5


def test_next_question(env, win):  # noqa: F811
    two(env, win)
    win.go("obj")
    assert win.question() == "fire" and "Пожаротушение" in win.b_ask.toolTip()
    win.b_ask.click()
    assert win.key == "fire"
    win.jour.accept_all()
    win.st.project.set("fire.confirmed", True)
    select.fill_empty(win.st.project.elements, win.st.result, win.st.db.items)
    win.st.touch()
    win.st.flush()
    for k in ("select", "papers"):
        win.nav.states[k] = ("ok", 0)
    win.hint()
    assert win.question() == "docs" and win.b_ask.text() == "К выпуску →"


def test_compare_and_menu(env, win):  # noqa: F811
    two(env, win)
    p, v = win.preview, win.preview.view
    assert not p.b_cmp.isEnabled()
    e = win.st.result.scheme.el(next(a.key for a in win.st.result.scheme.els if a.kind == "pump"))
    assert "ps.n_work" in info.quick(e)
    acts = {a.text(): a for a in p.menu_for(e, (0, 0)).actions()}
    n = win.st.result.data["ps"]["n_work"]
    acts[f"Рабочих насосов: {n} → {n + 1}"].trigger()
    win.st.flush()
    assert win.st.project.data["ps"]["n_work"] == n + 1 and p.b_cmp.isEnabled() and "Сравнить" in p.plain
    p.b_cmp.click()
    assert v.other is not None
    v.resize(800, 400)
    v.cut = .5
    QTest.mousePress(v, Qt.MouseButton.LeftButton, pos=QPointF(400, 200).toPoint())
    QTest.mouseMove(v, QPointF(200, 200).toPoint())
    QTest.mouseRelease(v, Qt.MouseButton.LeftButton, pos=QPointF(200, 200).toPoint())
    assert abs(v.cut - .25) < .02
    QWidget.grab(v)                                        # прежняя схема рисуется без ошибок
    assert p.escape() and v.other is None and not p.toast.isVisible()
    e = win.st.result.scheme.el(e.key)
    acts = {a.text(): a for a in p.menu_for(e, (0, 0)).actions()}
    acts["Показать в спецификации"].trigger()
    assert p.tabs.currentIndex() > 0 and v.spot is not None
    QWidget.grab(v)
    p.tabs.setCurrentIndex(0)
    acts["Показать на плане помещения"].trigger()
    assert win.key == "room" and win.room.view.sel == p.unit_of(e)


def test_sheet_list(env, win):  # noqa: F811
    two(env, win)
    t = win.preview.tabs
    t.drop()
    bs = t.menu_.findChildren(QToolButton)
    assert len(bs) == t.count() and not bs[0].icon().isNull()
    bs[1].click()
    assert t.currentIndex() == 1 and win.preview.view.page is win.preview.pages[1]


def test_copy_plan(env, win):  # noqa: F811
    """Раньше кнопка падала: у вида помещения поле grab закрывало метод окна."""
    two(env, win)
    win.go("room")
    win.room.copy()
    assert not QApplication.clipboard().pixmap().isNull()


def test_zone_by_click(env, win):  # noqa: F811
    two(env, win)
    win.go("zones")
    page = win.stack.currentWidget()
    b = page.house
    QTest.mousePress(b, Qt.MouseButton.LeftButton, pos=QPointF(100, b.y(16) + 2).toPoint())
    QTest.mouseRelease(b, Qt.MouseButton.LeftButton, pos=QPointF(100, b.y(16) + 2).toPoint())
    assert page.sel == 1 and set(j for j, _ in page.eds) == {1} and "10–18" in page.about.text()
    type_in(page.eds[1, "h_c"], "7")
    assert win.st.project.data["zones"][1]["h_c"] == 7
    page.drop(1)
    assert page.sel == 0 and len(win.st.project.data["zones"]) == 1


def test_paste_tu(env, win):  # noqa: F811
    from test_tu_text import LETTER

    from vkapp.tu import TuDialog
    two(env, win)
    d = TuDialog(win.st, win)
    assert not d.b.isEnabled()
    d.text.setPlainText(LETTER)
    d.look()
    d.boxes["tu.date"].setChecked(False)
    was = win.st.project.data["tu"]["date"]
    d.fill()
    p = win.st.project
    assert p.data["tu"]["number"] == "15/26-В" and p.data["tu"]["date"] == was and p.meta["tu.h_gar"]["source"] == "ТУ № 15/26-В от 01.12.2026"
    assert field(win, "tu", "tu.number").value == "15/26-В"
    win.st.undo()
    assert win.st.project.data["tu"]["number"] != "15/26-В"


def test_journal_important_first(env, win):  # noqa: F811
    p = env.load("one", True)
    p.path = None
    win.st.replace(p)
    win.go("journal")
    j = win.jour
    for _ in range(4000):
        if j.probe.ready:
            break
        win.app.processEvents()
    assert j.probe.ready
    win.app.processEvents()
    n = len(win.st.project.assumed())
    b = next(b for b in j.findChildren(QPushButton) if b.text().startswith("Подтвердить остальные"))
    k = int(b.text().split(": ")[1])
    b.click()
    left = win.st.project.assumed()
    assert len(left) == n - k and "tu.h_gar" in left and j.probe.ready          # проверять заново не нужно
    next(b for b in j.findChildren(QPushButton) if b.text() == "Отменить").click()
    assert len(win.st.project.assumed()) == n


def test_journal_card_folds(env, win):  # noqa: F811
    from PySide6.QtWidgets import QFrame, QLabel
    two(env, win)
    win.go("journal")

    def card():
        return next(f for f in win.jour.findChildren(QFrame) if f.property("code") == "fire:confirm")
    assert not any("7.1" in a.text() for a in card().findChildren(QLabel))
    next(b for b in card().findChildren(QPushButton) if b.text() == "Почему спрашивает").click()
    assert any("7.1" in a.text() for a in card().findChildren(QLabel))


def test_select_chips(env, win):  # noqa: F811
    two(env, win)
    win.go("select")
    s = win.sel
    n = int(s.chips["none"].text().split()[-1])
    assert n > 20 and s.b_fill.text() == f"Подобрать {n}"
    s.chips["none"].click()
    assert len(s.rows) == n
    s.b_fill.click()
    assert int(s.chips["pre"].text().split()[-1]) > 20 and s.done.isVisible() and "Марки поставлены" in s.l_done.text()
    win.st.undo()
    assert s.chips["none"].text().endswith(str(n)) and not s.done.isVisible()


def test_sets_menu(env, win):  # noqa: F811
    two(env, win)
    win.go("select")
    s = win.sel
    s.fill_empty()
    s.keep_set("Наш")
    two(env, win)
    s.sets()
    next(a for a in s.b_sets.menu().actions() if a.text() == "Поставить: Наш").trigger()
    assert "Набор «Наш»" in s.l_done.text() and win.st.result.scheme.el("in1.chk").model


def test_start_screen(env, win, tmp_path):  # noqa: F811
    """Первый запуск — примеры; потом «Продолжить» возвращает на ту же страницу."""
    from vkapp import thumbs
    win.go("objects")
    o = win.objs
    names = [b.text() for b in o.findChildren(QToolButton) if b.objectName() == "shot"]
    assert any("Без насосов" in t for t in names)
    two(env, win)
    f = tmp_path / "дом.vkproj"
    win.write(f)
    assert thumbs.fresh(f)
    win.go("fire")
    win.go("objects")
    assert o.b_go.text() == "Вернуться к проекту"
    o.b_go.click()
    assert win.key == "fire"
    win.st.replace(win.st.new_project())
    win.go("objects")
    assert o.b_go.text() == "Продолжить"
    o.b_go.click()
    assert win.key == "fire" and win.st.project.path == f
    o.based.emit(f)
    assert win.key == "obj" and win.st.project.path is None and not win.st.project.data["obj"]["code"] and win.st.project.data["bld"]["floors"] == 18
    win.st.set_dirty(False)


def test_thumbs_in_background(env, win, tmp_path):  # noqa: F811
    from vkapp import thumbs
    p = env.load("one", True)
    good, bad = tmp_path / "а.vkproj", tmp_path / "б.vkproj"
    p.save(good)
    bad.write_text("{}", "utf-8")
    t = win.objs.thumbs
    t.want([good, bad])
    t.step()
    t.step()
    assert thumbs.fresh(good) and not thumbs.fresh(bad) and bad in t.bad


def test_compute_is_untouched(env):
    """Быстрая проба не портит полный расчёт того же проекта."""
    p = env.load("one", True)
    r = compute(p, env.norms, env.db, env.rules)
    h = [g.h for g in r.groups]
    rough(p, env.norms, env.db, env.rules, r)
    assert [g.h for g in compute(p, env.norms, env.db, env.rules).groups] == h
