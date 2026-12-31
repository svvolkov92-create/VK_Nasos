"""Документы изготовителей в окне: список под позицией, реестр, добавление, запрос, скачивание."""
from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QCheckBox, QDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLineEdit, QMessageBox, QPlainTextEdit, QProgressDialog, QPushButton, QVBoxLayout, QWidget

from vkcore import fetch, papers
from vkcore.papers import KINDS, Item, Paper

from .grid import Cell, Col, Grid, Line
from .state import State
from .style import dress
from .widgets import Combo, Page, button, label

log = logging.getLogger("vk")
LOOK = {"ok": "ok", "own": "own", "soon": "warn", "diff": "warn", "old": "bad", "ask": "bad"}
COLS = [Col("Вид", 100), Col("Документ", 170, 5), Col("Редакция, срок", 112, 1), Col("На что", 88, 1, 620), Col("Состояние", 122), Col("", 86), Col("", 78, right=True)]
SLIM = [Col("Документ", 150, 1), Col("Состояние", 112), Col("", 86), Col("", 76, right=True)]      # рядом со схемой места мало


def marks_of(ps: list[Paper]) -> Cell:
    """Значки документов: рамка — есть, жёлтый — сверить, красный пунктир — файла нет."""
    out = []
    for t, p in papers.marks(ps):
        look = "no" if not p.url else "warn" if p.state in papers.BAD else "yes"
        out.append((t, look, f"{p.kind}: {papers.STATE[p.state]}" + (". Щёлкните, чтобы открыть" if p.url else ""), f"open:{p.id}" if p.url else ""))
    return Cell(marks=out) if out else Cell("—", look="mut")


def tail(p: Paper) -> list[Cell]:
    """Состояние, ссылка и кнопка — одинаковые в списке позиции и в реестре."""
    bs = [("Сверил", f"check:{p.id}", "Документ открыт, марка сверена. Отметка сохранится в базе")] if p.url and p.state in ("link", "diff", "own") else []
    if p.own:
        bs.append(("Убрать", f"drop:{p.id}", "Убрать свой документ из базы"))
    return [Cell(papers.STATE[p.state], pill=LOOK.get(p.state, "wait"), tip=papers.HINT[p.state]), Cell("Открыть", act=f"open:{p.id}", tip=p.url) if p.url else Cell("нет файла", look="mut"), Cell(buttons=bs)]


def lines_of(ps: list[Paper], tight: bool = False) -> list[Line]:
    if tight:
        return [Line(p.id, [Cell(papers.text(p), ". ".join(t for t in (p.term, p.note) if t)), *tail(p)]) for p in ps]
    return [Line(p.id, [Cell(p.kind, look="mut"), Cell(p.name, p.note), Cell(p.term or "—"), Cell(p.on, look="mut"), *tail(p)]) for p in ps]


def open_paper(st: State, p: Paper, parent: QWidget) -> None:
    f = st.shelf.path(p)
    if f is not None and not f.exists():
        QMessageBox.warning(parent, "Документ", f"Файла {f.name} нет в папке базы.")
    elif f is not None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(f)))
    elif p.url.startswith(("http://", "https://")):
        QDesktopServices.openUrl(QUrl(papers.ascii_url(p.url)))


def handle(st: State, act: str, ps: list[Paper], parent: QWidget) -> None:
    """Действия строки документа: открыть, сверил, убрать."""
    what, _, rid = act.partition(":")
    p = next((a for a in ps if a.id == rid), None)
    if p is None:
        return
    if what == "open":
        open_paper(st, p, parent)
        return
    try:
        if what == "check":
            st.shelf.check(rid, st.who)
        elif what == "drop":
            if QMessageBox.question(parent, "Документы", f"Убрать «{p.name}»? Документ пропадёт у этой марки во всех объектах.") != QMessageBox.StandardButton.Yes:
                return
            st.shelf.drop(rid)
    except OSError as e:
        no_write(parent, st, e)
        return
    st.changed.emit()


def no_write(parent: QWidget, st: State, e: OSError) -> None:
    QMessageBox.critical(parent, "Не сохранено", f"В папку базы {st.base} нельзя записать: {e.strerror or e}")


class PaperPanel(QFrame):
    """Раскрытая позиция: документы и действия. Место под выбор марки отдаёт странице."""
    var = Signal()                                         # показать или спрятать другие марки

    def __init__(self, st: State, it: Item | None, shown: bool, has_var: bool, tight: bool = False):
        super().__init__()
        self.st, self.it = st, it
        self.setObjectName("panel")
        self.v = QVBoxLayout(self)
        self.v.setContentsMargins(12, 4, 12, 12)
        self.v.setSpacing(8)
        if it and it.papers:
            self.g = Grid(SLIM if tight else COLS)
            self.g.fill(lines_of(it.papers, tight))
            self.g.act.connect(lambda _, a: handle(st, a, it.papers, self.window()) if a else None)
            self.v.addWidget(self.g)
        elif it is None:
            self.v.addWidget(label("Марка не выбрана. Документы появятся сразу после выбора.", "sub"))
        bs = []
        if it:
            site = st.shelf.site(it.maker, it.rec)
            if site:
                b = button("Страница изготовителя", lambda: QDesktopServices.openUrl(QUrl(site)))
                b.setToolTip(site)
                bs.append(b)
            bs.append(button("Добавить свою ссылку…", lambda: AddPaper(st, it, self.window()).exec()))
            if any(p.url for p in it.papers):
                bs.append(button("Скачать в папку объекта", lambda: download(self.window(), st, [it], st.out_dir() / "Паспорта")))
        if has_var:
            self.b_var = button("Скрыть другие марки" if shown else "Другие марки" if it else "Выбрать марку", self.var.emit, "" if it or shown else "pri")
            bs.append(self.b_var)
        row = QGridLayout()
        row.setHorizontalSpacing(8)
        n = 2 if tight else 4
        for i, b in enumerate(bs):
            row.addWidget(b, i // n, i % n)
        row.setColumnStretch(n, 1)
        self.v.addLayout(row)


# ------------------------------------------------------------------------- добавить
class AddPaper(QDialog):
    """Своя ссылка или файл, который прислал поставщик."""

    def __init__(self, st: State, it: Item, parent: QWidget, kind: str = ""):
        super().__init__(parent)
        self.st, self.it, self.src = st, it, None
        self.setWindowTitle("Добавить документ")
        self.setObjectName("page")
        self.setMinimumWidth(560)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(10)
        v.addWidget(label(it.title, "h1", True))
        v.addWidget(label("Документ сохранится в базе и появится во всех объектах с этой маркой.", "sub", True))
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)
        g.setColumnStretch(1, 1)
        self.kind, self.scope = Combo(), Combo()
        for k in KINDS:
            self.kind.addItem(k, k)
        lack = kind or next((p.kind for p in it.papers if p.state == "ask"), papers.PASS)
        self.kind.setCurrentIndex(self.kind.findData(lack))
        self.url, self.name, self.ed, self.till = QLineEdit(), QLineEdit(), QLineEdit(), QLineEdit()
        self.url.setPlaceholderText("https://…")
        self.url.textEdited.connect(lambda _: setattr(self, "src", None))
        self.name.setPlaceholderText("как в самом документе")
        self.ed.setPlaceholderText("год или номер редакции")
        self.till.setPlaceholderText("дд.мм.гггг, если срок есть")
        self.scope.addItem(f"только {it.model}", False)
        self.scope.addItem(f"все марки «{papers.stem(it.model)}…» этого изготовителя", True)
        self.done_ = QCheckBox("Документ открыт, марка сверена")
        row = QHBoxLayout()
        row.addWidget(self.url, 1)
        row.addWidget(button("Файл…", self.pick))
        for i, (t, w) in enumerate((("Вид", self.kind), ("Ссылка или файл", row), ("Название", self.name), ("Редакция", self.ed), ("Действует до", self.till), ("Относится", self.scope))):
            g.addWidget(label(t), i, 0)
            g.addLayout(w, i, 1) if isinstance(w, QHBoxLayout) else g.addWidget(w, i, 1)
        v.addLayout(g)
        v.addWidget(self.done_)
        self.bad = label("", "", True)
        self.bad.setObjectName("bad")
        v.addWidget(self.bad)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button("Отмена", self.reject))
        self.b = button("Добавить", self.save, "pri")
        self.b.setDefault(True)
        row.addWidget(self.b)
        v.addLayout(row)
        dress(self)

    def pick(self) -> None:
        f, _ = QFileDialog.getOpenFileName(self, "Документ изготовителя", "", "Документы (*.pdf *.docx *.doc *.xlsx *.jpg *.png *.dwg *.zip *.rfa *.stp *.step);;Все файлы (*)")
        if f:
            self.use(Path(f))

    def use(self, f: Path) -> None:
        self.src = f
        self.url.setText(str(f))
        if not self.name.text():
            self.name.setText(f.stem)

    def save(self) -> None:
        t = self.till.text().strip()
        m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", t)
        try:
            if t and not m:
                raise ValueError("срок пишется так: 31.12.2027")
            till = date(int(m[3]), int(m[2]), int(m[1])).isoformat() if m else ""
        except ValueError as e:
            self.bad.setText(str(e) if "срок" in str(e) else "такой даты нет")
            self.till.setFocus()
            return
        try:
            self.st.shelf.add(self.it.maker, self.it.model, self.kind.currentData(), self.name.text(), self.url.text().strip(), self.ed.text().strip(), till, self.scope.currentData(), self.done_.isChecked(), self.src)
        except ValueError as e:
            self.bad.setText(str(e))
            self.url.setFocus()
            return
        except OSError as e:
            no_write(self, self.st, e)
            return
        self.accept()
        self.st.changed.emit()


# ------------------------------------------------------------------------- запрос
class AskDialog(QDialog):
    def __init__(self, st: State, items: list[Item], parent: QWidget):
        super().__init__(parent)
        self.st, self.items = st, items
        self.setWindowTitle("Запрос поставщикам")
        self.setObjectName("page")
        self.resize(660, 520)
        v = QVBoxLayout(self)
        v.setContentsMargins(20, 16, 20, 16)
        v.setSpacing(10)
        row = QHBoxLayout()
        row.addWidget(label("Что запросить:"))
        self.who = Combo()
        self.who.addItem("по всему объекту", None)
        for m in sorted({i.maker for i in items if any(p.state in ("ask", "diff", "old", "soon") for p in i.papers)}):
            self.who.addItem(m or "изготовитель не указан", m)
        self.who.currentIndexChanged.connect(lambda _: self.fill())
        row.addWidget(self.who, 1)
        v.addLayout(row)
        self.t = QPlainTextEdit()
        v.addWidget(self.t, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button("Закрыть", self.reject))
        self.b = button("Скопировать", self.copy, "pri")
        row.addWidget(self.b)
        v.addLayout(row)
        self.fill()
        dress(self)

    def fill(self) -> None:
        o = self.st.project.data["obj"]
        t = papers.letter(self.items, o["code"] or "", o["name"] or "", self.who.currentData())
        self.t.setPlainText(t or "На это оборудование всё собрано, запрашивать нечего.")
        self.b.setEnabled(bool(t))
        self.b.setText("Скопировать")

    def copy(self) -> None:
        QGuiApplication.clipboard().setText(self.t.toPlainText())
        self.b.setText("Скопировано")


# ------------------------------------------------------------------------- скачать
class Loader(QObject):
    """Скачивание в фоне по четыре файла."""
    step = Signal(int, str)
    done = Signal(list, list)                              # скачано (пути), не вышло (название, причина)

    def __init__(self, jobs: list[tuple[Item, Paper, str]], folder: Path, shelf: Any):
        super().__init__()
        self.jobs, self.folder, self.shelf, self.stop = jobs, folder, shelf, False

    def start(self) -> None:
        threading.Thread(target=self.run, daemon=True).start()

    def one(self, p: Paper, name: str) -> Path:
        if self.stop:
            raise fetch.FetchError("остановлено")
        return fetch.take(p, name, self.folder, self.shelf)

    def run(self) -> None:
        ok: list[Path] = []
        bad: list[tuple[str, str]] = []
        with ThreadPoolExecutor(4) as pool:
            fs = {pool.submit(self.one, p, name): (it, p) for it, p, name in self.jobs}
            for n, f in enumerate(as_completed(fs), 1):
                it, p = fs[f]
                try:
                    ok.append(f.result())
                except fetch.FetchError as e:
                    bad.append((f"{it.title}, {p.kind.lower()}", str(e)))
                except Exception as e:                     # один сбойный файл не должен останавливать остальные
                    log.exception("документ %s", p.url)
                    bad.append((f"{it.title}, {p.kind.lower()}", str(e)))
                self.tell(self.step, n, it.title)
        self.tell(self.done, ok, bad)

    @staticmethod
    def tell(sig: Any, *a: Any) -> None:
        try:
            sig.emit(*a)
        except RuntimeError:                               # программу уже закрыли
            pass


class Progress(QProgressDialog):
    """Ход скачивания. Сигналы приходят из другого потока, поэтому принимают их методы окна, а не лямбды."""

    def __init__(self, w: Loader, parent: QWidget):
        super().__init__("Скачиваю документы изготовителей…", "Остановить", 0, len(w.jobs), parent)
        self.w, self.out = w, None
        self.setWindowTitle("Документы")
        self.setWindowModality(Qt.WindowModality.WindowModal)
        self.setMinimumDuration(0)
        self.setMinimumWidth(420)
        self.setAutoClose(False)
        self.setAutoReset(False)
        w.step.connect(self.on_step)
        w.done.connect(self.on_done)
        self.canceled.connect(self.on_stop)
        self.setValue(0)

    def on_step(self, n: int, t: str) -> None:
        if not self.w.stop:
            self.setValue(n)
            self.setLabelText(f"Скачано {n} из {len(self.w.jobs)}\n{t}")

    def on_done(self, ok: list, bad: list) -> None:
        self.out = (ok, bad)
        self.accept()

    def on_stop(self) -> None:
        self.w.stop = True
        self.setLabelText("Останавливаю: дожидаюсь начатых файлов…")


def download(parent: QWidget, st: State, items: list[Item], folder: Path, quiet: bool = False) -> tuple[list[Path], list[tuple[str, str]]] | None:
    """Скачать документы в папку, показывая ход. quiet — итог покажет тот, кто вызвал. None — качать нечего или папка недоступна."""
    jobs = fetch.plan(items)
    if not jobs:
        if not quiet:
            QMessageBox.information(parent, "Документы", "Скачивать нечего: ссылок нет.")
        return None
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        QMessageBox.critical(parent, "Документы", f"Папка {folder} недоступна: {e.strerror or e}")
        return None
    w = Loader(jobs, folder, st.shelf)
    dlg = Progress(w, parent)
    w.start()
    while dlg.out is None:                                 # «Остановить» закрывает окошко, а начатые файлы надо дождаться
        dlg.exec()
    ok, bad = dlg.out
    if not quiet:
        m = QMessageBox(QMessageBox.Icon.Information, "Документы", summary(ok, bad) + f"\n\nПапка: {folder}", parent=parent)
        b = m.addButton("Открыть папку", QMessageBox.ButtonRole.AcceptRole)
        m.addButton("Закрыть", QMessageBox.ButtonRole.RejectRole)
        m.exec()
        if m.clickedButton() == b:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
    return ok, bad


def summary(ok: list[Path], bad: list[tuple[str, str]]) -> str:
    t = f"Скачано файлов: {len(ok)}."
    if bad:
        t += f"\nНе скачалось: {len(bad)}, в реестре остались ссылки:\n" + "\n".join(f"• {a}: {why}" for a, why in bad[:8]) + (f"\n…и ещё {len(bad) - 8}" if len(bad) > 8 else "")
    return t


# ------------------------------------------------------------------------- реестр
REG = [Col("№", 40, right=True), Col("Поз.", 74, 1), Col("Оборудование", 120, 3, 560), Col("Документ", 170, 5), Col("Редакция, срок", 108, 1, 700), Col("Состояние", 122), Col("", 86), Col("", 78, right=True)]
DIF = [Col("№", 40, right=True), Col("Что в проекте", 130, 3), Col("Что у изготовителя", 170, 5), Col("Где", 90, 1, 620), Col("Что сделать", 150, 4), Col("", 96, right=True)]


class PapersPage(Page):
    """Все документы объекта: фильтры, расхождения, запрос поставщикам, скачивание."""

    def __init__(self, st: State):
        super().__init__("Паспорта и сертификаты", "Документы изготовителей на всё подобранное оборудование. Нехватка документов выпуску не мешает: в реестре останется строка «запросить».")
        self.st = st
        self.items: list[Item] = []
        self.tab, self.flt = "docs", "all"
        self.shape: Any = None
        row = QHBoxLayout()
        row.setSpacing(0)
        self.b_tab: dict[str, QPushButton] = {}
        for k in ("docs", "diff"):
            b = button("", lambda k=k: self.turn(k), "seg")
            b.setCheckable(True)
            row.addWidget(b)
            self.b_tab[k] = b
        row.addSpacing(10)
        self.pick = Combo()
        self.pick.setMinimumContentsLength(17)
        self.pick.activated.connect(lambda i: self.sift(self.pick.itemData(i)))
        row.addWidget(self.pick)
        row.addSpacing(8)
        self.find = QLineEdit()
        self.find.setPlaceholderText("Найти")
        self.find.setMaximumWidth(220)
        self.find.setClearButtonEnabled(True)
        self.find.textChanged.connect(lambda _: self.fill())
        row.addWidget(self.find, 1)
        row.addStretch(1)
        self.box.addLayout(row)
        row = QHBoxLayout()
        self.b_ask = button("Запрос поставщикам…", lambda: AskDialog(st, self.items, self.window()).exec())
        self.b_get = button("Скачать всё в папку объекта", lambda: download(self.window(), st, self.items, st.out_dir() / "Паспорта"))
        self.b_xls = button("Реестр, Excel…", self.save)
        for b in (self.b_ask, self.b_get, self.b_xls):
            row.addWidget(b)
        row.addStretch(1)
        self.box.addLayout(row)
        self.empty = label("", "sub", True)
        self.box.addWidget(self.empty)
        self.reg, self.dif = Grid(REG), Grid(DIF)
        self.reg.act.connect(lambda _, a: handle(st, a, [p for i in self.items for p in i.papers], self.window()) if a else None)
        self.dif.act.connect(self.solve)
        self.box.addWidget(self.reg)
        self.box.addWidget(self.dif)
        self.box.addStretch(1)
        self.live(st, self.refresh)

    def refresh(self) -> None:
        self.items = papers.collect(self.st.result, self.st.shelf)
        self.fill()

    def turn(self, k: str) -> None:
        self.tab = k
        self.fill()

    def sift(self, k: str) -> None:
        self.flt = k
        self.fill()

    def fill(self) -> None:
        ls, ds, done = papers.lines(self.items), papers.diffs(self.items), set(self.st.project.papers.get("done", []))
        n = {s: sum(1 for a in ls if a.paper.state == s) for s in papers.STATE}
        opts = [("all", f"Все: {len(ls)}"), *((s, f"{t.capitalize()}: {n[s]}") for s, t in papers.STATE.items() if n[s])]
        if self.flt not in dict(opts):
            self.flt = "all"
        if [self.pick.itemText(i) for i in range(self.pick.count())] != [t for _, t in opts]:
            self.pick.clear()
            for k, t in opts:
                self.pick.addItem(t, k)
        self.pick.setCurrentIndex(self.pick.findData(self.flt))
        left = sum(1 for d in ds if d.id not in done)
        self.b_tab["docs"].setText(f"Документы: {len(ls)}")
        self.b_tab["diff"].setText(f"Расхождения: {left}" if left else "Расхождений нет")
        for k, b in self.b_tab.items():
            b.setChecked(k == self.tab)
        docs = self.tab == "docs"
        for w in (self.pick, self.find):
            w.setVisible(docs)
        for b in (self.b_ask, self.b_get, self.b_xls):
            b.setEnabled(bool(ls))
        q = self.find.text().strip().lower()
        show = [a for a in ls if (self.flt == "all" or a.paper.state == self.flt) and q in f"{a.title} {a.paper.name} {a.paper.kind} {a.paper.note} {a.where}".lower()]
        self.reg.fill([Line(a.paper.id, [Cell(str(i), look="mut"), Cell(a.where), Cell(a.title), Cell(papers.text(a.paper), a.paper.note), Cell(a.paper.term or "—"), *tail(a.paper)]) for i, a in enumerate(show, 1)])
        rows = []
        for i, d in enumerate(ds, 1):
            ok = d.id in done
            look = "mut" if ok else ""
            rows.append(Line(d.id, [Cell(str(i), look="mut"), *(Cell(t, look=look) for t in (d.what, d.theirs, d.where, "Решено" if ok else d.do)), Cell(buttons=[("Вернуть" if ok else "Решено", "solve", "")])]))
        self.dif.fill(rows)
        self.reg.setVisible(docs and bool(show))
        self.dif.setVisible(not docs and bool(ds))
        self.empty.setText("" if (show if docs else ds) else "Ничего не найдено." if docs and ls else "Появится, когда будет подобрано оборудование." if docs else "Программа сверяет исполнение, срок документа, диаметр и номер госреестра. Сейчас всё сходится.")
        self.empty.setVisible(bool(self.empty.text()))

    def solve(self, key: str, act: str) -> None:
        if act:
            done = set(self.st.project.papers.get("done", [])) ^ {key}
            self.st.project.papers["done"] = sorted(done)
            self.st.touch()
            self.st.flush()

    def save(self) -> None:
        from vkcore.docs import safe
        p = self.st.project
        s, _ = QFileDialog.getSaveFileName(self, "Реестр паспортов и сертификатов", str(self.st.out_dir() / f"{safe(p.data['obj']['code'])} Реестр паспортов.xlsx"), "Excel (*.xlsx)")
        if s:
            try:
                papers.xlsx(p, self.items, Path(s))
            except OSError as e:
                QMessageBox.critical(self, "Файл не записан", f"{s}: {e.strerror or e}\n\nЕсли файл открыт в Excel, закройте его и повторите.")
                return
            QDesktopServices.openUrl(QUrl.fromLocalFile(s))


__all__ = ["PaperPanel", "PapersPage", "AddPaper", "AskDialog", "Loader", "download", "summary", "marks_of"]
