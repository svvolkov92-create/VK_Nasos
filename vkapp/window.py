"""Главное окно: разделы слева, форма посередине, живая схема справа."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from PySide6.QtCore import QSize, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QIcon, QKeySequence, QShortcut
from PySide6.QtWidgets import QFileDialog, QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QMainWindow, QMenu, QMessageBox, QSplitter, QStackedWidget, QVBoxLayout, QWidget

from vkcore import APP, VERSION, excelio, font, paths
from vkcore.project import Project, ProjectError
from vkcore.result import ERROR, WARN

from .pages_in import ConsumersPage, G, ZonesPage
from .pages_out import CalcPage, DocsPage, JournalPage, Preview, SchemePage, SelectPage
from .pages_ref import DbPage, NormsPage, RulesPage
from .state import State
from .style import ERR, MUT, OK, WRN
from .widgets import Form, Page, button, label, tool

log = logging.getLogger("vk")
EXT = "Проект ВК-Конструктора (*.vkproj)"
SUBS = {"tu": "Напор из ТУ обязательно привяжите к отметке.", "inlet": "DN можно задать или поручить программе.", "fire": "Число струй программа сверяет с табл. 7.1 СП 10.13130, решение подтверждаете вы.", "gvs": "Теплообменник и тепловую схему считает раздел ТМ.",
        "ps": "Группа насосов ставится на каждую зону, которой не хватает напора сети.", "wt": "Технологию очистки программа не подбирает."}
WIDE = {"select", "journal", "db", "norms", "rules"}            # этим страницам нужна ширина: схема скрывается


class Stack(QStackedWidget):
    """Ширину задаёт разделитель, а не самая широкая из скрытых страниц."""

    def minimumSizeHint(self) -> QSize:
        return QSize(430, 300)


class Window(QMainWindow):
    def __init__(self, st: State):
        super().__init__()
        self.st = st
        self.setWindowTitle(APP)
        self.setWindowIcon(QIcon(str(paths.data_dir() / "icon.ico")))
        self.resize(1480, 900)
        self.setMinimumSize(QSize(1080, 640))
        root = QWidget()
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        v.addWidget(self.top())
        row = QHBoxLayout()
        row.setSpacing(0)
        self.nav = QListWidget()
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(206)
        row.addWidget(self.nav)
        self.sp = QSplitter()
        self.stack = Stack()
        self.preview = Preview(st)
        self.sp.addWidget(self.stack)
        self.sp.addWidget(self.preview)
        self.sp.setSizes([570, 700])
        self.sp.setChildrenCollapsible(False)
        self.sp.setStretchFactor(0, 2)
        self.sp.setStretchFactor(1, 3)
        row.addWidget(self.sp, 1)
        v.addLayout(row, 1)
        self.setCentralWidget(root)
        self.pages: dict[str, tuple[int, QListWidgetItem]] = {}
        self.build_pages()
        self.stat = label("")
        self.statusBar().addWidget(self.stat, 1)
        self.statusBar().addPermanentWidget(label(f"{APP} {VERSION}", "sub"))
        self.nav.currentItemChanged.connect(self.turn)
        self.preview.view.picked.connect(self.picked)
        self.preview.view.opened.connect(lambda e: self.go("scheme"))
        st.changed.connect(self.status)
        st.dirty_changed.connect(self.title)
        for keys, fn in (("Ctrl+S", self.save), ("Ctrl+O", self.open), ("Ctrl+N", self.new), ("Ctrl+Z", lambda: st.undo()), ("Ctrl+Y", lambda: st.undo(False)), ("Ctrl+Shift+S", self.save_as)):
            QShortcut(QKeySequence(keys), self, activated=fn)
        self.go("obj")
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
        self.m_file = QMenu(self)
        self.m_file.aboutToShow.connect(self.fill_file)
        self.m_set = QMenu(self)
        self.m_set.aboutToShow.connect(self.fill_set)
        h.addWidget(tool("Файл", menu=self.m_file))
        h.addWidget(button("Сохранить", self.save))
        h.addWidget(tool("↶", lambda: self.st.undo(), tip="Отменить (Ctrl+Z)"))
        h.addWidget(tool("↷", lambda: self.st.undo(False), tip="Повторить (Ctrl+Y)"))
        self.name = label("", "h2")
        h.addSpacing(8)
        h.addWidget(self.name, 1)
        self.b_prev = button("Скрыть схему", self.toggle)
        h.addWidget(self.b_prev)
        h.addWidget(tool("Настройки", menu=self.m_set))
        h.addWidget(button("Выпустить документы", lambda: self.go("docs"), "pri"))
        return f

    def build_pages(self) -> None:
        st = self.st

        def form(*keys: str) -> Page:
            p = Page(G[keys[0]].title, SUBS.get(keys[0], ""))
            for k in keys:
                p.box.addWidget(Form(st, G[k], len(keys) > 1))
            p.box.addStretch(1)
            return p
        self.calc, self.sel, self.sch, self.jour, self.docs = CalcPage(st), SelectPage(st), SchemePage(st), JournalPage(st), DocsPage(st)
        self.db, self.norms, self.rules = DbPage(st), NormsPage(st), RulesPage(st)
        items: list[tuple[str, str, Any]] = [
            ("", "Исходные данные", None), ("obj", "Объект", form("obj")), ("bld", "Здание", form("bld")), ("tu", "Технические условия", form("tu")), ("inlet", "Вводы", form("inlet")), ("zones", "Зоны", ZonesPage(st)), ("cons", "Потребители", ConsumersPage(st)),
            ("gvs", "ГВС и циркуляция", form("gvs")), ("fire", "Пожаротушение", form("fire")), ("wt", "Водоподготовка", form("wt")), ("ps", "Насосная", form("ps")), ("room", "Помещение", form("room")), ("pref", "Предпочтения", form("pref")),
            ("", "Результат", None), ("calc", "Расчёт", self.calc), ("select", "Подбор оборудования", self.sel), ("scheme", "Состав схемы", self.sch), ("journal", "Журнал проверок", self.jour), ("docs", "Документы", self.docs),
            ("", "Справочники", None), ("db", "База оборудования", self.db), ("norms", "Нормы", self.norms), ("rules", "Правила схемы", self.rules)]
        for key, title, w in items:
            it = QListWidgetItem(title)
            if w is None:
                it.setFlags(Qt.ItemFlag.NoItemFlags)
            else:
                it.setData(Qt.ItemDataRole.UserRole, key)
                self.pages[key] = (self.stack.addWidget(w), it)
            self.nav.addItem(it)
        self.sch.ask_select.connect(lambda k: (self.go("select"), self.sel.go(k)))
        self.jour.go.connect(self.go)
        self.docs.go.connect(self.go)
        # списки изготовителей в «Предпочтениях» — из базы
        assert st.db is not None
        form_ = self.pages["pref"][0]
        for key, kind in (("pref.pump", "pump"), ("pref.meter", "meter")):
            cb = self.stack.widget(form_).findChild(Form).rows[key][1]
            cb.quiet = True
            for m in sorted({r["maker"] for r in st.db.items(kind) if r["maker"]}):
                cb.w.addItem(m, m)
            cb.quiet = False

    def go(self, key: str) -> None:
        if key in self.pages:
            self.nav.setCurrentItem(self.pages[key][1])

    def turn(self, it: QListWidgetItem | None) -> None:
        if it and it.data(Qt.ItemDataRole.UserRole):
            key = it.data(Qt.ItemDataRole.UserRole)
            self.st.flush()
            self.stack.setCurrentIndex(self.pages[key][0])
            self.preview.setVisible(key not in WIDE and not self.st.cfg.get("hide_scheme"))
            self.b_prev.setEnabled(key not in WIDE)

    def toggle(self) -> None:
        self.st.cfg["hide_scheme"] = not self.st.cfg.get("hide_scheme")
        self.st.save_cfg()
        self.b_prev.setText("Показать схему" if self.st.cfg["hide_scheme"] else "Скрыть схему")
        self.turn(self.nav.currentItem())

    def picked(self, e: Any) -> None:
        self.sch.pick(e)
        if e:
            self.go("scheme")

    def status(self) -> None:
        r = self.st.result
        e, w = r.count(ERROR), len(r.open_warnings(self.st.project.comments))
        color = ERR if e else WRN if w else OK
        self.stat.setText(f"<span style='color:{color}'>●</span> " + (f"Ошибок: {e}. " if e else "Ошибок нет. ") + (f"Предупреждений без комментария: {w}." if w else "Предупреждений без комментария нет.")
                          + (f" <span style='color:{MUT}'>Счётчик {r.x['meter']['model']}; насосных групп: {len(r.groups)}.</span>" if r.ok else "")
                          + ("" if self.preview.view.gost else f" <span style='color:{WRN}'>Нет шрифта GOST type B: Настройки → указать файл.</span>"))
        self.pages["journal"][1].setText("Журнал проверок" + (f"  {e} ош." if e else f"  {r.count(WARN)}" if r.count(WARN) else ""))
        self.title()

    def title(self) -> None:
        p = self.st.project
        t = " · ".join(a for a in (p.data["obj"]["code"], p.data["obj"]["name"]) if a) or "Новый проект"
        self.name.setText(t + ("  • не сохранено" if self.st.dirty else ""))
        self.setWindowTitle(f"{p.path.name if p.path else t} — {APP}")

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
        m.addAction("Руководство", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.data_dir() / "guide.html"))))
        m.addAction("Выход", self.close)

    def fill_set(self) -> None:
        m = self.m_set
        m.clear()
        a = m.addAction("Режим администратора (правка базы, норм, правил)")
        a.setCheckable(True)
        a.setChecked(self.st.admin)
        a.toggled.connect(self.set_admin)
        m.addAction("Папка общей базы…", self.base)
        m.addAction("Открыть папку базы и шаблонов", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.st.base))))
        m.addAction("Чертёжный шрифт GOST type B: " + ("найден" if self.preview.view.gost else "указать файл…"), self.set_font)
        m.addAction("Журнал программы", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths.user_dir() / "vk.log"))))

    def set_font(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Файл шрифта GOST type B", "", "Шрифт (*.ttf)")
        if not f:
            return
        try:
            font.install(Path(f))
        except Exception as e:
            log.exception("шрифт")
            QMessageBox.critical(self, "Шрифт не установлен", str(e))
            return
        self.preview.view.load_font()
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
            QMessageBox.critical(self, "Папка не подошла", str(e))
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
        m = QMessageBox(QMessageBox.Icon.Question, "Сохранить изменения?", "В проекте есть несохранённые изменения.", parent=self)
        s, d = m.addButton("Сохранить", QMessageBox.ButtonRole.AcceptRole), m.addButton("Не сохранять", QMessageBox.ButtonRole.DestructiveRole)
        m.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        m.exec()
        return self.save() if m.clickedButton() == s else m.clickedButton() == d

    def new(self) -> None:
        if self.leave():
            self.st.replace(Project())
            self.go("obj")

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
            QMessageBox.critical(self, "Проект не открыт", f"{f.name}: {e}")
            return
        if self.st.norm_changes:
            QMessageBox.information(self, "Нормы изменились", "После сохранения проекта в справочнике изменились:\n" + "\n".join("• " + t for t in self.st.norm_changes[:12]) + "\n\nРасчёт выполнен по текущему справочнику.")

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
            QMessageBox.critical(self, "Проект не сохранён", f"{f}: {e.strerror or e}")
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
            QMessageBox.critical(self, "Файл не прочитан", str(e))
            return
        self.st.replace(p, True)
        QMessageBox.information(self, "Загрузка из Excel", f"Принято значений: {n}. Ошибок: {len(err)}." + ("\n\nЭти строки пропущены:\n" + "\n".join(err[:15]) if err else ""))

    def closeEvent(self, e: Any) -> None:
        if self.leave():
            self.st.end_session()
            e.accept()
        else:
            e.ignore()
