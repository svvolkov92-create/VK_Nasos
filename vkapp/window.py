"""Главное окно: разделы слева, форма посередине, живая схема справа."""
from __future__ import annotations

import logging
from datetime import date
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QCursor, QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QLineEdit, QMainWindow, QMenu, QMessageBox, QSizePolicy, QSplitter, QStackedWidget, QVBoxLayout, QWidget

from vkcore import APP, VERSION, excelio, font, gaps, papers, paths
from vkcore.project import Project, ProjectError
from vkcore.result import ERROR
from vkcore.schema import visible

from .dialogs import History, Search, Settings
from .nav import ORDER, Nav
from .pages_home import HomePage
from .pages_in import ConsumersPage, G, ZonesPage
from .pages_objects import ObjectsPage
from .pages_out import CalcPage, DocsPage, JournalPage, SchemePage
from .pages_ref import DbPage, NormsPage, RulesPage
from .pages_room import RoomPage
from .pages_select import SelectPage
from .pages_start import QuickPage
from .panels import DISK, NIGHT, TANK, DiskPanel, NightPanel, TankPanel, rest
from .papers_ui import PapersPage
from .preview import Preview, SchemeWindow, fill_makers
from .state import State
from .style import C, apply, dress
from .update import Checker
from .variants import VariantsDialog
from .viewer import Viewer
from .why import WhyPopup
from .widgets import Edit, Form, IconButton, Page, button, label, tool

log = logging.getLogger("vk")
EXT = "Проект ВК-Конструктора (*.vkproj)"
SUBS = {"tu": "Напор из ТУ обязательно привяжите к отметке.", "inlet": "DN можно задать или поручить программе.", "fire": "Число струй программа сверяет с табл. 7.1 СП 10.13130, решение подтверждаете вы.", "gvs": "Теплообменник и тепловую схему считает раздел ТМ.",
        "ps": "Группа насосов ставится на каждую зону, которой не хватает напора сети.", "wt": "Технологию очистки программа не подбирает."}
REF = {"db", "norms", "rules", "objects"}                                  # справочники: схема им не нужна
MODES = {"select": "data", "papers": "data", "calc": "split", "cons": "data", "room": "data"}  # как открывать страницу в первый раз; остальные — «вместе»


class Stack(QStackedWidget):
    """Ширину задаёт разделитель, а не самая широкая из скрытых страниц."""

    def minimumSizeHint(self) -> QSize:
        return QSize(430 + 80 * (C.fs - 13), 200)            # крупному шрифту нужна страница шире


class Window(QMainWindow):
    def __init__(self, st: State):
        super().__init__()
        self.st = st
        self.setWindowTitle(APP)
        self.setWindowIcon(QIcon(str(paths.data_dir() / "icon.ico")))
        self.resize(1480, 900)
        self.setMinimumSize(QSize(1080, 640))
        self.key = "home"
        self.other: SchemeWindow | None = None
        root = QWidget()
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        self.bar = self.top()
        v.addWidget(self.bar)
        row = QHBoxLayout()
        row.setSpacing(0)
        self.nav = Nav()
        row.addWidget(self.nav)
        self.sp = QSplitter()
        self.data = QWidget()
        d = QVBoxLayout(self.data)
        d.setContentsMargins(0, 0, 0, 0)
        d.setSpacing(0)
        self.stack = Stack()
        d.addWidget(self.stack, 1)
        d.addWidget(self.foot())
        self.preview = Preview(st)
        self.sp.addWidget(self.data)
        self.sp.addWidget(self.preview)
        self.sp.setChildrenCollapsible(False)
        self.sp.setStretchFactor(0, 2)
        self.sp.setStretchFactor(1, 3)
        self.place()
        row.addWidget(self.sp, 1)
        v.addLayout(row, 1)
        self.setCentralWidget(root)
        self.pages: dict[str, int] = {}
        self.titles: dict[str, str] = {}
        self.build_pages()
        self.stat = label("")
        self.statusBar().addWidget(self.stat, 1)
        self.statusBar().addPermanentWidget(label(f"{APP} {VERSION}", "sub"))
        self.nav.chosen.connect(self.turn)
        self.preview.view.opened.connect(lambda e: self.to_select(e.key) if e.name else None)
        self.preview.ask_select.connect(self.to_select)
        self.preview.ask_window.connect(self.scheme_window)
        self.preview.go.connect(self.go)
        self.preview.explain.connect(self.explain)
        self.home.explain.connect(self.explain)
        self.home.confirm.connect(lambda: self.confirm(self.st.project.assumed()))
        self.calc.go.connect(self.go)
        self.sel.shown_el.connect(lambda k: self.preview.view.select(k, True))
        st.changed.connect(self.status)
        st.dirty_changed.connect(self.title)
        for keys, fn in (("Ctrl+S", self.save), ("Ctrl+O", self.open), ("Ctrl+N", self.new), ("Ctrl+Z", lambda: st.undo()), ("Ctrl+Y", lambda: st.undo(False)), ("Ctrl+Shift+S", self.save_as), ("Ctrl+K", self.search),
                         ("Ctrl+H", self.history), ("Ctrl+,", self.settings), ("Ctrl+Shift+W", self.scheme_window), ("Esc", self.preview.escape)):
            QShortcut(QKeySequence(keys), self, activated=fn)
        QApplication.styleHints().colorSchemeChanged.connect(lambda _: self.apply_style() if st.cfg.get("theme") == "system" else None)
        QApplication.instance().focusChanged.connect(self.focused)
        self.go("home")
        self.redress()
        st.recompute()
        self.title()

    # ---------------------------------------------------------------- каркас
    def top(self) -> QFrame:
        f = QFrame()
        f.setObjectName("top")
        h = QHBoxLayout(f)
        h.setContentsMargins(12, 8, 12, 8)
        logo = label("ВК", "logo")
        logo.setFixedSize(30, 30)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h.addWidget(logo)
        self.m_file = QMenu(f)
        self.m_file.aboutToShow.connect(self.fill_file)
        h.addWidget(tool("Файл ▾", menu=self.m_file))
        h.addWidget(button("Сохранить", self.save))
        h.addWidget(IconButton("undo", "Отменить (Ctrl+Z). Журнал правок — Ctrl+H", lambda: self.st.undo()))
        h.addWidget(IconButton("redo", "Повторить (Ctrl+Y)", lambda: self.st.undo(False)))
        self.name = label("", "h2")
        h.addSpacing(8)
        h.addWidget(self.name, 1)
        self.b_upd = button("", lambda: None, "chip")
        self.b_upd.hide()
        h.addWidget(self.b_upd)
        h.addWidget(IconButton("find", "Найти поле, позицию или действие (Ctrl+K)", self.search))
        h.addWidget(IconButton("gear", "Настройки (Ctrl+,)", self.settings))
        self.modes = QButtonGroup(self)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        self.b_mode: dict[str, IconButton] = {}
        for k, t in (("data", "Только данные"), ("split", "Данные и схема вместе"), ("scheme", "Только схема")):
            b = IconButton(k, t, lambda k=k: self.set_mode(k), check=True)
            self.modes.addButton(b)
            seg.addWidget(b)
            self.b_mode[k] = b
        h.addLayout(seg)
        h.addWidget(button("Выпустить документы", lambda: self.go("docs"), "pri"))
        return f

    def foot(self) -> QWidget:
        """Полоса под страницей: чего не хватает и переход к соседним шагам."""
        w = QWidget()
        w.setObjectName("foot")
        h = QHBoxLayout(w)
        h.setContentsMargins(14, 6, 14, 6)
        self.b_back = button("← Назад", lambda: self.step(-1))
        self.b_next = button("Дальше →", lambda: self.step(1))
        self.miss = label("", "sub")
        self.miss.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)      # в узкой панели уступает место кнопкам
        self.b_gap = button("", lambda: self.next_field(None), "link")
        self.b_gap.setToolTip("Следующее пустое поле, от которого зависит подбор. То же делает Enter")
        self.b_ok = button("", self.confirm_page)
        self.b_ok.setToolTip("Снять отметку «допущение» со всех полей страницы. Отменить — Ctrl+Z")
        h.addWidget(self.b_back)
        h.addWidget(self.miss, 1)
        h.addWidget(self.b_gap)
        h.addWidget(self.b_ok)
        h.addWidget(self.b_next)
        self.footer = w
        return w

    def build_pages(self) -> None:
        st = self.st

        def form(*keys: str) -> Page:
            p = Page(G[keys[0]].title, SUBS.get(keys[0], ""))
            inside = {"ps": (NIGHT + TANK, (NightPanel, TankPanel)), "fire": (DISK, (DiskPanel,))}          # эти поля стоят рядом со своими рисунками
            names, panels = inside.get(keys[0], ((), ()))
            for k in keys:
                p.box.addWidget(Form(st, rest(k, names), len(keys) > 1))
            made = [a(st) for a in panels]
            for w in made:
                p.box.addWidget(w)
            if made:
                def fresh() -> None:
                    for w in made:
                        w.fresh()
                p.live(st, fresh)
                fresh()
            if keys[0] == "ps":
                b = button("Сравнить варианты…", self.variants)
                b.setToolTip("Разное число насосов, изготовитель, регулирование — числа рядом")
                p.box.addWidget(b, alignment=Qt.AlignmentFlag.AlignLeft)
            if keys[0] == "tu":
                b = button("Запрос технических условий…", lambda: self.view_docs("request"))
                b.setToolTip("Готовый запрос в водоканал из данных программы: нагрузки, объект, перечень приложений. Условия ещё не нужны")
                p.box.addWidget(b, alignment=Qt.AlignmentFlag.AlignLeft)
            p.box.addStretch(1)
            return p
        self.objs = ObjectsPage(st)
        self.objs.open.connect(self.open)
        self.objs.new.connect(self.new)
        self.home, self.quick = HomePage(st), QuickPage(st)
        self.quick.go.connect(self.go)
        self.papers = PapersPage(st)
        self.calc, self.sel, self.sch, self.jour, self.docs = CalcPage(st), SelectPage(st), SchemePage(st), JournalPage(st), DocsPage(st)
        self.db, self.norms, self.rules = DbPage(st), NormsPage(st), RulesPage(st)
        items: list[tuple[str, str, Any]] = [
            ("objects", "Мои объекты", self.objs), ("home", "Обзор", self.home), ("quick", "Быстрый старт", self.quick), ("obj", "Объект", form("obj")), ("bld", "Здание", form("bld")), ("tu", "Технические условия", form("tu")), ("inlet", "Вводы", form("inlet")), ("zones", "Зоны", ZonesPage(st)), ("cons", "Потребители", ConsumersPage(st)),
            ("gvs", "ГВС и циркуляция", form("gvs")), ("fire", "Пожаротушение", form("fire")), ("wt", "Водоподготовка", form("wt")), ("ps", "Насосная", form("ps")), ("room", "Помещение", RoomPage(st)), ("pref", "Предпочтения", form("pref")),
            ("calc", "Расчёт", self.calc), ("select", "Подбор оборудования", self.sel), ("papers", "Паспорта", self.papers), ("scheme", "Правки и замечания", self.sch), ("journal", "Журнал проверок", self.jour), ("docs", "Документы", self.docs),
            ("db", "База оборудования", self.db), ("norms", "Нормы", self.norms), ("rules", "Правила схемы", self.rules)]
        for key, title, w in items:
            self.pages[key] = self.stack.addWidget(w)
            self.titles[key] = title
        self.nav.build(self.titles)
        self.home.go.connect(self.go)
        self.home.act.connect(lambda kind, f: self.example(f) if kind == "example" else self.open(f))
        self.jour.go.connect(self.go)
        self.docs.go.connect(self.go)
        self.docs.view.connect(lambda: self.view_docs())
        self.sch.pin.connect(lambda n: self.preview.view.show_pin(n))
        fill_makers(st, self.stack.widget(self.pages["pref"]).findChild(Form))

    # ---------------------------------------------------------------- страницы и режимы
    def go(self, key: str) -> None:
        """key — страница или «страница#поле»."""
        page, _, name = key.partition("#")
        if page not in self.pages:
            return
        self.nav.go(page)
        if name.startswith("remark"):
            self.sch.show_remark(int(name[6:]))
            return
        if name:
            w = self.stack.widget(self.pages[page])
            form = next((f for f in w.findChildren(Form) if name in f.rows), None)
            if form:
                form.reveal(name)
            e = form.rows[name][1] if form else w.edit_of(name) if hasattr(w, "edit_of") else None
            if e is not None:
                self.focus(e)

    def turn(self, key: str) -> None:
        self.st.flush()
        self.key = key
        self.stack.setCurrentIndex(self.pages[key])
        page = self.stack.currentWidget()
        if getattr(page, "dressed", -1) != self.st.style:
            self.clothe(page)
        if isinstance(page, Page):
            page.wake()
        self.show_mode()
        self.preview.follow(key)
        i = ORDER.index(key) if key in ORDER else -1
        self.footer.setVisible(key not in REF)
        self.b_back.setEnabled(i > 0)
        self.b_next.setVisible(i < len(ORDER) - 1)
        self.b_next.setText(f"Дальше: {self.titles[ORDER[i + 1]]} →" if i < len(ORDER) - 1 else "")
        self.hint()

    def step(self, d: int) -> None:
        i = ORDER.index(self.key) if self.key in ORDER else -1
        if 0 <= i + d < len(ORDER):
            self.go(ORDER[i + d])

    def hint(self) -> None:
        s, n = self.nav.states.get(self.key, ("", 0))
        self.miss.setText(f"Нужно исправить: {n}" if s == "err" else f"Требует внимания: {n}" if s == "warn" and n else "")
        gap = self.missing(None)
        self.b_gap.setVisible(gap is not None)
        self.b_gap.setText(f"К пустому: {gap.title[0].lower() + gap.title[1:]}" if gap else "")
        k = len(self.st.project.assumed(self.groups()))
        self.b_ok.setVisible(k > 0)
        self.b_ok.setText(f"Подтвердить допущения: {k}")
        if k and s != "err":
            self.miss.setText("")                              # места на всё не хватает, а число вопросов видно в меню

    def groups(self) -> set[str]:
        """Группы полей открытой страницы."""
        return {f.group.key for f in self.stack.currentWidget().findChildren(Form)} if self.key not in REF else set()

    def confirm_page(self) -> None:
        self.confirm(self.st.project.assumed(self.groups()))

    def confirm(self, keys: list[str]) -> None:
        self.st.project.confirm(keys)
        self.st.touch()
        self.st.flush()

    # ---------------------------------------------------------------- Enter и подсветка
    def missing(self, after: str | None) -> Any:
        """Следующее пустое поле, без которого подбор условный: по порядку страниц, после поля after."""
        gs = [g for g in self.st.result.missing if gaps.resolve(self.st.project.data, g.key)]
        gs.sort(key=lambda g: ORDER.index(gaps.page_of(g.key)) if gaps.page_of(g.key) in ORDER else 99)
        keys = [g.key for g in gs]
        if after in keys:
            i = keys.index(after) + 1
            gs = gs[i:] + gs[:i - 1]
        return gs[0] if gs else None

    def next_field(self, e: Edit | None) -> None:
        """Enter в поле: следующее пустое на этой странице, потом — нужное на других, потом кнопка «Дальше»."""
        self.st.flush()
        if e is not None:
            es = [a for a in self.stack.currentWidget().findChildren(Edit) if a.key and isinstance(a.w, QLineEdit) and a.isVisible() and a.w.isEnabled()]
            es.sort(key=lambda a: (a.mapTo(self, a.rect().topLeft()).y(), a.mapTo(self, a.rect().topLeft()).x()))
            i = es.index(e) if e in es else -1
            a = next((a for a in es[i + 1:] if a.value in (None, "")), None)
            if a:
                self.focus(a)
                return
        g = self.missing(e.key if e else None)
        if g:
            self.go(f"{gaps.page_of(g.key)}#{g.key}")
        elif self.b_next.isVisible():
            self.b_next.setFocus()

    def focused(self, _: Any, now: Any) -> None:
        """Курсор в поле — на схеме видно, что оно меняет."""
        w = now
        while w is not None and not isinstance(w, Edit):
            w = w.parentWidget()
        key = (w.key or getattr(w, "mark", "")) if w is not None and w.window() is self else ""
        if key or now is not None and now.window() is self and not self.preview.isAncestorOf(now):
            self.preview.point(key)

    @property
    def mode(self) -> str:
        return "data" if self.key in REF else self.st.cfg.get("modes", {}).get(self.key, MODES.get(self.key, "split"))

    def set_mode(self, m: str) -> None:
        self.st.cfg.setdefault("modes", {})[self.key] = m
        self.st.save_cfg()
        self.show_mode()

    def show_mode(self) -> None:
        m = self.mode
        self.data.setVisible(m != "scheme")
        self.preview.setVisible(m != "data")
        for k, b in self.b_mode.items():
            b.setChecked(k == m)
            b.setEnabled(self.key not in REF or k == "data")

    def place(self) -> None:
        """Схема справа от данных или под ними."""
        below = self.st.cfg.get("place") == "below"
        self.sp.setOrientation(Qt.Orientation.Vertical if below else Qt.Orientation.Horizontal)
        self.sp.setSizes([400, 420] if below else [560, 690])

    def scheme_window(self) -> None:
        if self.other is None:
            self.other = SchemeWindow(self.st, self)
            self.clothe(self.other)
            self.other.preview.ask_select.connect(self.to_select)
            self.other.preview.go.connect(self.go)
            self.other.preview.explain.connect(self.explain)
            self.other.preview.view.opened.connect(lambda e: self.to_select(e.key) if e.name else None)
        self.other.show()
        self.other.raise_()
        self.other.activateWindow()

    def explain(self, key: str) -> None:
        """Откуда взялось число: окошко у курсора."""
        def step(k: str) -> None:
            self.go("calc")
            if self.mode == "scheme":
                self.set_mode("split")
            self.calc.explain(k)
        self.popup = WhyPopup(self.st, key, self.bar, self.go, step)
        self.popup.open_at(QCursor.pos())

    def to_select(self, key: str) -> None:
        self.go("select")
        if self.mode == "scheme":
            self.set_mode("data")
        self.sel.go(key)

    def apply_style(self) -> None:
        apply(QApplication.instance(), self.st.cfg)
        self.stack.updateGeometry()
        self.st.style += 1
        self.preview.view.redraw()
        if self.other:
            self.other.view.redraw()
        self.redress()
        self.st.changed.emit()

    def clothe(self, w: QWidget) -> None:
        dress(w, self.st.style)
        for b in w.findChildren(IconButton):
            b.paint_icon()

    def redress(self) -> None:
        """Оформить то, что видно. Остальные страницы — когда их откроют."""
        for w in (self.bar, self.nav, self.footer, self.statusBar(), self.preview, self.sp.handle(1), self.stack.currentWidget(), self.other):
            if w is not None:
                self.clothe(w)

    def status(self) -> None:
        r = self.st.result
        m = len(r.missing)
        e, w = r.count(ERROR) - m, len(r.open_warnings(self.st.project.comments))
        color = C.ERR if e or m else C.WRN if w else C.OK
        self.stat.setText(f"<span style='color:{color}'>●</span> " + (f"Не хватает данных: {m}. " if m else "") + (f"Ошибок: {e}. " if e else "" if m else "Ошибок нет. ") + (f"Вопросов без ответа: {w}, выпуску не мешают." if w else "Вопросов без ответа нет.")
                          + (f" <span style='color:{C.MUT}'>Счётчик {r.x['meter']['model']}; насосных групп: {len(r.groups)}.</span>" if r.ok else "")
                          + ("" if self.preview.view.gost else f" <span style='color:{C.WRN}'>Нет шрифта GOST type B: Настройки → База и шрифт.</span>"))
        done = set(self.st.project.papers.get("done", []))
        r.x["papers_open"] = sum(1 for d in papers.diffs(papers.collect(r, self.st.shelf)) if d.id not in done) if r.ok else 0
        self.nav.refresh(self.st.project, r)
        self.hint()
        self.title()

    def title(self) -> None:
        p = self.st.project
        t = " · ".join(a for a in (p.data["obj"]["code"], p.data["obj"]["name"]) if a) or "Новый проект"
        self.name.setText(t + ("  • не сохранено" if self.st.dirty else ""))
        self.name.setToolTip(str(p.path or "Файл ещё не сохранён"))
        self.setWindowTitle(f"{p.path.name if p.path else t} — {APP}")

    # ---------------------------------------------------------------- окна
    def settings(self) -> None:
        Settings(self.st, self).exec()

    def view_docs(self, key: str = "") -> None:
        self.st.flush()
        if self.st.result.ok:
            Viewer(self.st, self, self.go, key).exec()

    def variants(self) -> None:
        VariantsDialog(self.st, self).exec()

    def history(self) -> None:
        self.st.flush()
        History(self.st, self).exec()

    def search(self) -> None:
        Search(self, self.commands()).exec()

    def commands(self) -> list[tuple[str, str, Any]]:
        """Всё, что можно найти по Ctrl+K."""
        out: list[tuple[str, str, Any]] = [("страница", t, lambda k=k: self.go(k)) for k, t in self.titles.items()]
        d = self.st.project.data
        for k in self.pages:
            for f in self.stack.widget(self.pages[k]).findChildren(Form):
                out += [("поле, " + self.titles[k], a.title, lambda k=k, f=f, a=a: self.focus_field(k, f, a.key)) for a in f.group.fields if visible(a, d)]
        s = self.st.result.scheme
        if s:
            out += [(f"поз. {r.pos}, {r.node}", r.name + (f" — {r.maker} {r.model}" if r.model else ""), lambda r=r: self.to_select(r.keys[0])) for r in s.spec]
        return out + [("действие", t, fn) for t, fn in (("Выпустить документы", lambda: self.go("docs")), ("Сохранить", self.save), ("Сохранить как", self.save_as), ("Открыть проект", self.open), ("Новый проект", self.new), ("Настройки", self.settings),
                                                        ("Журнал правок", self.history), ("Сравнить варианты", self.variants), ("Просмотреть документы", self.view_docs), ("Схема в отдельном окне", self.scheme_window), ("Весь лист", self.preview.whole), ("Выгрузить данные в Excel", self.xl_out), ("Загрузить данные из Excel", self.xl_in))]

    def focus_field(self, page: str, form: Form, key: str) -> None:
        self.go(page)
        self.focus(form.rows[key][1])

    def focus(self, e: Any) -> None:
        """Поставить курсор в поле и прокрутить к нему страницу."""
        if self.mode == "scheme":
            self.set_mode("split")
        w = e.w
        w.setFocus()
        if hasattr(w, "selectAll"):
            w.selectAll()
        area = self.stack.currentWidget().findChild(type(self.preview.card.area))
        if area:
            area.ensureWidgetVisible(w, 40, 80)

    def auto_update(self) -> None:
        """Не чаще раза в день и только если не выключено в настройках."""
        today = date.today().isoformat()
        if self.st.cfg.get("updates", True) and self.st.cfg.get("checked") != today:
            self.checker = Checker(self)
            self.checker.done.connect(lambda res, err: None if err else (self.st.cfg.__setitem__("checked", today), self.st.save_cfg(), self.offer(res)))
            self.checker.start()

    def offer(self, res: Any) -> None:
        if res:
            self.b_upd.setText(f"Есть версия {res['version']}")
            self.b_upd.setToolTip("Скачать установщик с GitHub")
            self.b_upd.clicked.disconnect()
            self.b_upd.clicked.connect(lambda: QDesktopServices.openUrl(QUrl(res["url"])))
            self.b_upd.show()

    # ---------------------------------------------------------------- файл
    def fill_file(self) -> None:
        m = self.m_file
        m.clear()
        m.addAction("Новый\tCtrl+N", self.new)
        m.addAction("Новый на основе текущего", self.based)
        m.addAction("Открыть…\tCtrl+O", lambda: self.open())
        rec = m.addMenu("Последние")
        for f in self.st.cfg.get("recent", []):
            rec.addAction(Path(f).name, lambda f=f: self.open(Path(f))).setToolTip(f)
        rec.setEnabled(bool(self.st.cfg.get("recent")))
        ex = m.addMenu("Примеры")
        for f in sorted(paths.examples_dir().glob("*.vkproj")):
            ex.addAction(f.stem, lambda f=f: self.example(f))
        m.addSeparator()
        m.addAction("Сохранить\tCtrl+S", self.save)
        m.addAction("Сохранить как…\tCtrl+Shift+S", self.save_as)
        m.addSeparator()
        m.addAction("Выгрузить данные в Excel…", self.xl_out)
        m.addAction("Загрузить данные из Excel…", self.xl_in)
        m.addSeparator()
        m.addAction("Журнал правок\tCtrl+H", self.history)
        m.addAction("Схема в отдельном окне\tCtrl+Shift+W", self.scheme_window)
        m.addAction("Настройки…\tCtrl+,", self.settings)
        m.addSeparator()
        m.addAction("Руководство", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.data_dir() / "guide.html"))))
        m.addAction("Выход", self.close)

    def set_font(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Файл шрифта GOST type B", "", "Шрифт (*.ttf)")
        if not f:
            return
        try:
            font.install(Path(f))
        except Exception as e:
            log.exception("шрифт")
            QMessageBox.critical(self.bar, "Шрифт не установлен", str(e))
            return
        for a in (self.preview, self.other.preview if self.other else None):
            if a:
                a.view.load_font()
        self.st.recompute()

    def set_admin(self, on: bool) -> None:
        self.st.cfg["admin"] = on
        self.st.save_cfg()
        for p in (self.db, self.norms, self.rules):
            p.refresh()

    def base(self) -> None:
        d = QFileDialog.getExistingDirectory(self, "Папка базы: своя или сетевая. Недостающие файлы будут созданы", str(self.st.base))
        if not d:
            return
        try:
            self.st.open_base(Path(d))
        except Exception as e:
            log.exception("база")
            QMessageBox.critical(self.bar, "Папка не подошла", str(e))
            return
        self.st.cfg["base"] = d
        self.st.save_cfg()
        for p in (self.db, self.norms, self.rules):
            p.refresh()
        self.st.recompute()

    def leave(self) -> bool:
        """True — текущий проект можно закрыть."""
        if not self.st.dirty:
            return True
        m = QMessageBox(QMessageBox.Icon.Question, "Сохранить изменения?", "В проекте есть несохранённые изменения.", parent=self.bar)
        s, d = m.addButton("Сохранить", QMessageBox.ButtonRole.AcceptRole), m.addButton("Не сохранять", QMessageBox.ButtonRole.DestructiveRole)
        m.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        m.exec()
        return self.save() if m.clickedButton() == s else m.clickedButton() == d

    def new(self) -> None:
        if self.leave():
            self.st.replace(self.st.new_project())
            self.go("quick")

    def based(self) -> None:
        if self.leave():
            self.st.replace(self.st.project.as_new_base(), True)
            self.go("obj")

    def example(self, f: Path) -> None:
        if self.leave():
            p = Project.load(f)
            p.path = None
            self.st.replace(p)

    def open(self, f: Path | None = None) -> None:
        if not self.leave():
            return
        if f is None:
            s, _ = QFileDialog.getOpenFileName(self, "Открыть проект", str(self.st.project.path.parent if self.st.project.path else Path.home()), EXT)
            if not s:
                return
            f = Path(s)
        try:
            self.st.open(f)
        except (ProjectError, OSError) as e:
            QMessageBox.critical(self.bar, "Проект не открыт", f"{f.name}: {e}")
            return
        self.go("home")
        if self.st.norm_changes:
            QMessageBox.information(self.bar, "Нормы изменились", "После сохранения проекта в справочнике изменились:\n" + "\n".join("• " + t for t in self.st.norm_changes[:12]) + "\n\nРасчёт выполнен по текущему справочнику.")

    def save(self) -> bool:
        return self.write(self.st.project.path) if self.st.project.path else self.save_as()

    def save_as(self) -> bool:
        from vkcore.docs import safe
        p = self.st.project
        start = p.path or Path.home() / "Documents" / (safe(p.data["obj"]["code"] or "Проект") + ".vkproj")
        s, _ = QFileDialog.getSaveFileName(self, "Сохранить проект", str(start), EXT)
        return self.write(Path(s if s.endswith(".vkproj") else s + ".vkproj")) if s else False

    def write(self, f: Path) -> bool:
        try:
            self.st.save(f)
        except OSError as e:
            QMessageBox.critical(self.bar, "Проект не сохранён", f"{f}: {e.strerror or e}")
            return False
        self.title()
        return True

    def xl_out(self) -> None:
        s, _ = QFileDialog.getSaveFileName(self, "Выгрузить исходные данные (это и шаблон)", "Исходные данные ВК.xlsx", "Excel (*.xlsx)")
        if s:
            excelio.export(Path(s), self.st.project)

    def xl_in(self) -> None:
        s, _ = QFileDialog.getOpenFileName(self, "Загрузить исходные данные", "", "Excel (*.xlsx)")
        if not s:
            return
        p = Project.from_dict(self.st.project.to_dict())
        p.path = self.st.project.path
        try:
            n, err = excelio.load(Path(s), p, self.st.norms)
        except Exception as e:
            QMessageBox.critical(self.bar, "Файл не прочитан", str(e))
            return
        self.st.replace(p, True)
        QMessageBox.information(self.bar, "Загрузка из Excel", f"Принято значений: {n}. Ошибок: {len(err)}." + ("\n\nЭти строки пропущены:\n" + "\n".join(err[:15]) if err else ""))

    def closeEvent(self, e: Any) -> None:
        if self.leave():
            if self.other:
                self.other.close()
            self.st.end_session()
            e.accept()
        else:
            e.ignore()
