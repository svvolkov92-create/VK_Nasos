"""Документы изготовителей: паспорта, руководства, сертификаты. Справочник поставки, свои ссылки, реестр и расхождения.

Справочник поставки (data/papers.json) обновляется вместе с программой. Свои ссылки, файлы и отметки «сверил» лежат в папке базы:
они общие для всех объектов и для всех, кто работает с этой базой.
"""
from __future__ import annotations

import html
import json
import re
import shutil
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote, urlsplit, urlunsplit

from .paths import data_dir

if TYPE_CHECKING:
    from .project import Project
    from .result import Result

PASS, MANUAL, CERT, TYPE, CAT, MODEL = "Паспорт", "Руководство", "Сертификат", "Описание типа", "Каталог", "BIM-модель"
KINDS = {PASS: "Пс", MANUAL: "РЭ", CERT: "Ср", TYPE: "СИ", CAT: "Кт", MODEL: "BIM"}
LONG = {PASS: "паспорт", MANUAL: "руководство", CERT: "сертификат или декларация", TYPE: "утверждение типа средства измерений", CAT: "каталог", MODEL: "модель для Revit или чертёж"}
STATE = {"ok": "проверено", "link": "не сверяли", "own": "добавлено вами", "soon": "срок кончается", "diff": "сверить", "old": "срок истёк", "ask": "запросить"}
HINT = {"ok": "Документ открыт, марка сверена", "link": "Ссылка есть, но документ с этой маркой никто не сверял", "own": "Ссылку или файл добавил инженер", "soon": "Документ скоро перестанет действовать", "diff": "Документ на другое исполнение или старый",
        "old": "Документ больше не действует", "ask": "Файла в открытом доступе нет"}
RANK = {k: i for i, k in enumerate(STATE)}
BAD = ("diff", "soon", "old")
SOON = 90                                                  # дней до конца срока
FILE = "file:"
ASK = {PASS: "Паспорт изделия", MANUAL: "Руководство по эксплуатации", CERT: "Сертификат или декларация соответствия", TYPE: "Утверждение типа, госреестр"}


@dataclass
class Paper:
    id: str
    kind: str
    name: str
    state: str
    url: str = ""                                          # адрес или file:имя — файл в папке базы
    ed: str = ""
    till: str = ""                                         # ГГГГ-ММ-ДД
    on: str = ""
    note: str = ""
    act: str = ""
    also: list[str] = field(default_factory=list)          # какие ещё документы внутри: «паспорт и руководство»
    reg: str = ""
    dn: list[float] | None = None
    own: bool = False

    @property
    def term(self) -> str:
        """Редакция и срок одной строкой."""
        return ", ".join(t for t in (self.ed, "до " + ".".join(reversed(self.till.split("-"))) if self.till else "") if t)


@dataclass
class Item:
    """Марка в проекте: на каких позициях стоит и какие документы на неё есть."""
    maker: str
    model: str
    name: str
    kind: str
    pos: list[str]
    keys: list[str]                                        # первый элемент каждой позиции
    dn: float | None
    rec: dict[str, Any]
    papers: list[Paper]

    @property
    def title(self) -> str:
        return f"{self.maker} {self.model}".strip()

    @property
    def where(self) -> str:
        return ", ".join(self.pos)


def stem(model: str) -> str:
    """Начало марки, общее для серии: «MLV 10-3» → «MLV», «WAV16-100» → «WAV16»."""
    head = (model.split() or [""])[0]
    return re.sub(r"-\d+$", "", head) or head


def needs(kind: str, name: str) -> list[str]:
    """Какие документы собирают на изделие этого вида."""
    if not kind or kind == "pipe":
        return []
    if kind in ("pump", "drain"):
        return [PASS, MANUAL, CERT]
    if kind == "meter":
        return [PASS, MANUAL, TYPE]
    if kind == "kip":
        return [PASS, CERT] if name.lower().startswith("реле") else [PASS, TYPE]
    return [PASS, CERT]


def ascii_url(url: str) -> str:
    """Адрес, который понимает сеть: пробелы и русские буквы закодированы, готовые %D0 не трогаем."""
    u = urlsplit(url)
    return urlunsplit((u.scheme, u.netloc.encode("idna").decode() if not u.netloc.isascii() else u.netloc, quote(u.path, safe="/%:@!$&'()*+,;=~"), quote(u.query, safe="=&%/?:@!$'()*+,;~"), quote(u.fragment, safe="=&%/?:@!$'()*+,;~")))


class Shelf:
    """Справочник поставки и своя полка рядом с базой."""

    def __init__(self, base: Path):
        raw = json.loads((data_dir() / "papers.json").read_text("utf-8"))
        self.sites: dict[str, str] = raw["sites"]
        self.shipped = raw["papers"]
        self.file = base / "papers.json"
        self.folder = base / "papers"
        self.seen: tuple[int, int] | None = None
        self._mine: dict[str, Any] = {"own": [], "checked": {}}

    # ---------------------------------------------------------------- своё
    @property
    def mine(self) -> dict[str, Any]:
        """Своя полка. Папка базы бывает общей: чужие правки видны сразу."""
        try:
            s = self.file.stat()
            if (s.st_mtime_ns, s.st_size) != self.seen:
                raw = json.loads(self.file.read_text("utf-8"))
                self._mine = {"own": list(raw.get("own", [])), "checked": dict(raw.get("checked", {}))}
                self.seen = (s.st_mtime_ns, s.st_size)
        except FileNotFoundError:
            self._mine, self.seen = {"own": [], "checked": {}}, None
        except (OSError, ValueError):                      # файл пишет сосед или он повреждён: остаёмся с тем, что прочитали
            pass
        return self._mine

    def save(self) -> None:
        tmp = self.file.with_name(self.file.name + ".tmp")
        tmp.write_text(json.dumps(self._mine, ensure_ascii=False, indent=1), "utf-8")
        tmp.replace(self.file)
        s = self.file.stat()
        self.seen = (s.st_mtime_ns, s.st_size)

    def add(self, maker: str, model: str, kind: str, name: str, url: str, ed: str = "", till: str = "", series: bool = False, checked: bool = False, src: Path | None = None) -> str:
        """Своя ссылка или файл. series — для всех марок с тем же началом. Возвращает id."""
        if kind not in KINDS:
            raise ValueError("не выбран вид документа")
        if till:
            date.fromisoformat(till)
        if src is not None:
            self.folder.mkdir(parents=True, exist_ok=True)
            n, dst = 1, self.folder / src.name
            while dst.exists() and dst.read_bytes() != src.read_bytes():
                n += 1
                dst = self.folder / f"{src.stem} ({n}){src.suffix}"
            if not dst.exists():
                shutil.copyfile(src, dst)
            url = FILE + dst.name
        elif urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).netloc:
            raise ValueError("ссылка должна начинаться с http:// или https://")
        own = self.mine["own"]
        rid = f"own-{max((int(a['id'][4:]) for a in own), default=0) + 1}"
        own.append({"id": rid, "maker": maker, **({"start": stem(model)} if series else {"model": model}), "kind": kind, "name": name.strip() or f"{kind} {model}", "url": url, "ed": ed, "till": till, "state": "ok" if checked else "own"})
        self.save()
        return rid

    def drop(self, rid: str) -> None:
        self.mine["own"] = [a for a in self.mine["own"] if a["id"] != rid]
        self.save()

    def check(self, rid: str, who: str) -> None:
        """Инженер открыл документ и сверил марку."""
        self.mine["checked"][rid] = {"who": who, "date": date.today().isoformat()}
        self.save()

    def uncheck(self, rid: str) -> None:
        self.mine["checked"].pop(rid, None)
        self.save()

    # ---------------------------------------------------------------- поиск
    def site(self, maker: str, rec: dict[str, Any]) -> str:
        """Страница изготовителя: у «Ридана» — сразу карточка артикула."""
        code = str(rec.get("article") or rec.get("code") or "")
        if maker == "Ридан" and re.fullmatch(r"[0-9A-Z]{5,12}", code):
            return f"https://ridan.ru/product/{code}"
        return self.sites.get(maker, "")

    def find(self, maker: str, model: str, kind: str, name: str = "", rec: dict[str, Any] | None = None, today: date | None = None, mine: dict[str, Any] | None = None) -> list[Paper]:
        """Документы на марку. Чего из обязательного нет — строка «запросить». mine — своя полка, если марок много: файл на сетевой папке читают один раз."""
        if not model:
            return []
        day, rec, clean = today or date.today(), rec or {}, re.sub(r"[«»\"]", "", model).strip()
        mine = mine or self.mine
        out: list[Paper] = []
        for a in mine["own"]:
            if a["maker"] == maker and (a.get("model") == model or a.get("start") and stem(model) == a["start"]):
                out.append(Paper(a["id"], a["kind"], a["name"], a["state"], a["url"], a.get("ed", ""), a.get("till", ""), "вся серия" if a.get("start") else "эта марка", own=True))
        for a in self.shipped:
            if (not a["maker"] or not maker or a["maker"].lower() == maker.lower()) and re.search(a["mask"], clean, re.I):
                out.append(Paper(**{k: v for k, v in a.items() if k not in ("maker", "mask", "on")}, on=a.get("on") or "вся серия"))
        src = str(rec.get("url") or "")
        if src.startswith("http") and not any(p.kind == CAT or p.url == src for p in out):
            out.append(Paper(f"src:{src}", CAT, str(rec.get("source") or "Источник данных базы"), "link", src, on="вся серия", note="Отсюда взяты данные базы"))
        best: dict[tuple[str, str], Paper] = {}
        for p in out:                                      # один файл по общей и по точной маске — оставляем сверенный
            k = (p.kind, p.url or p.name)
            if k not in best or RANK[p.state] < RANK[best[k].state]:
                best[k] = p
        out = list(best.values())
        for p in out:
            if p.id in mine["checked"] and p.state in ("link", "diff", "own"):
                p.state = "ok"
            if p.till:
                left = (date.fromisoformat(p.till) - day).days
                p.state = "old" if left < 0 else "soon" if left <= SOON and p.state != "ask" else p.state
        have = {k for p in out for k in (p.kind, *p.also)}
        out += [Paper(f"ask:{k}", k, ASK[k], "ask", on="эта марка") for k in needs(kind, name) if k not in have]
        return sorted(out, key=lambda p: (list(KINDS).index(p.kind), RANK[p.state]))

    def path(self, p: Paper) -> Path | None:
        """Файл в папке базы, если документ лежит там."""
        return self.folder / Path(p.url[len(FILE):]).name if p.url.startswith(FILE) else None


def marks(ps: list[Paper]) -> list[tuple[str, Paper]]:
    """Короткие значки: по одному на вид документа, лучший из имеющихся."""
    out = []
    for k, t in KINDS.items():
        best = min((p for p in ps if p.kind == k or k in p.also), key=lambda p: (not p.url, RANK[p.state]), default=None)
        if best:
            out.append((t, best))
    return out


def collect(r: Result, shelf: Shelf, today: date | None = None) -> list[Item]:
    """Все марки проекта с документами. Одна марка на нескольких позициях — одна запись."""
    out: dict[tuple[str, str], Item] = {}
    mine = shelf.mine
    for row in r.scheme.spec if r.scheme else []:
        e = r.scheme.el(row.keys[0])
        q = r.positions.get(str(e.params.get("position", "")))
        maker, model = e.maker or "", e.model or ""
        if q and q.chosen:
            maker, model = q.chosen.rec.get("maker") or "", q.chosen.rec["model"]
        kind = q.kind if q else e.kind
        if not model or not kind:
            continue
        k = (maker, model)
        if k in out:
            out[k].pos.append(row.pos)
            out[k].keys.append(row.keys[0])
            continue
        rec = q.chosen.rec if q and q.chosen else r.x.get("base", {}).get(k, {})
        out[k] = Item(maker, model, row.name, kind, [row.pos], [row.keys[0]], e.dn or rec.get("dn"), rec, shelf.find(maker, model, kind, row.name, rec, today, mine))
    return list(out.values())


@dataclass
class Line:
    """Документ в реестре. Одна бумага на несколько марок серии — одна строка."""
    paper: Paper
    items: list[Item]

    @property
    def where(self) -> str:
        return ", ".join(dict.fromkeys(p for i in self.items for p in i.pos))

    @property
    def title(self) -> str:
        return f"{self.items[0].maker} {'; '.join(i.model for i in self.items)}".strip()


def lines(items: list[Item]) -> list[Line]:
    out: dict[tuple, Line] = {}
    for it in items:
        for p in it.papers:
            k = (it.maker, p.kind, p.id, p.state, stem(it.model) if p.id.startswith("ask:") else "")
            if k in out:
                out[k].items.append(it)
            else:
                out[k] = Line(p, [it])
    return list(out.values())


# ------------------------------------------------------------------------- расхождения
@dataclass
class Diff:
    id: str
    what: str
    theirs: str
    where: str
    do: str


def diffs(items: list[Item]) -> list[Diff]:
    """Что в проекте не совпало с документами изготовителя: исполнение, срок, диаметр, номер госреестра."""
    out = []
    for ln in lines(items):
        p, at = ln.paper, f"Поз. {ln.where}"
        if p.state == "diff":
            out.append(Diff(f"{p.id}|diff", ln.title, f"{p.name}" + (f", {p.ed}" if p.ed else "") + (f". {p.note}" if p.note else ""), at, p.act or "Уточнить у изготовителя, подходит ли документ"))
        if p.state in ("old", "soon"):
            end = ".".join(reversed(p.till.split("-")))
            out.append(Diff(f"{p.id}|{p.till}", ln.title, f"{p.name}: " + (f"срок истёк {end}" if p.state == "old" else f"действует до {end}"), at, p.act or "Запросить действующий документ"))
        for it in ln.items:
            if p.dn and it.dn and not p.dn[0] <= it.dn <= p.dn[1]:
                out.append(Diff(f"{p.id}|dn|{it.model}", f"{it.title}, DN{it.dn:g}", f"{p.name}: DN{p.dn[0]:g}–{p.dn[1]:g}", f"Поз. {it.where}", "Такого диаметра в документе нет: проверить марку"))
            src = str(it.rec.get("source") or "")
            old = re.findall(r"(?<!\d)\d{5}-\d{2}(?!\d)", src) if p.reg and p.reg not in src else []
            if old:
                out.append(Diff(f"{p.id}|reg", f"{it.title}: в базе программы номер госреестра {old[0]}", p.name, f"Поз. {it.where}", f"В документах указывать {p.reg}. Срок утверждения типа уточнить в госреестре"))
    return out


# ------------------------------------------------------------------------- запрос поставщикам
def letter(items: list[Item], code: str, name: str, maker: str | None = None) -> str:
    """Письмо по всему, чего не хватает. Пустая строка — запрашивать нечего."""
    groups: dict[tuple, list[str]] = {}                    # серия с одинаковой просьбой — одной строкой
    for it in items:
        want = tuple(dict.fromkeys(LONG[p.kind] for p in it.papers if p.state in ("ask", "diff", "old", "soon")))
        if want and (maker is None or it.maker == maker):
            groups.setdefault((it.maker, stem(it.model), want), []).append(it.model)
    out = [f"{i}. {f'{m} ' if m else ''}{'; '.join(models)}: {', '.join(want)}." for i, ((m, _, want), models) in enumerate(groups.items(), 1)]
    if not out:
        return ""
    obj = " ".join(t for t in (code, f"«{name}»" if name else "") if t)
    return ("Добрый день!\n\nДля комплекта документации" + (f" по объекту {obj}" if obj else "") + " просим направить действующие документы на оборудование:\n\n" + "\n".join(out)
            + "\n\nЕсли документ прикладывают только к поставке, пришлите, пожалуйста, образец и срок действия сертификата.")


# ------------------------------------------------------------------------- реестр
HEAD = ["№", "Позиция", "Оборудование", "Документ", "Редакция, срок", "Ссылка", "Состояние"]
HEAD2 = ["№", "Что в проекте", "Что у изготовителя", "Где в проекте", "Что сделать"]


def text(p: Paper) -> str:
    return p.name if p.kind.lower()[:7] in p.name.lower() else f"{p.kind}. {p.name}"


def rows(items: list[Item], model: bool = False) -> list[list[str]]:
    """Строки реестра: документы или, отдельно, BIM-модели."""
    out = []
    for i, ln in enumerate([a for a in lines(items) if (a.paper.kind == MODEL) == model], 1):
        p = ln.paper
        out.append([str(i), ln.where, ln.title, text(p), p.term or "—", p.url, STATE[p.state].capitalize() + (f". {p.note}" if p.note else "")])
    return out


def diff_rows(ds: list[Diff], done: set[str]) -> list[list[str]]:
    return [[str(i), d.what, d.theirs, d.where, ("Решено. " if d.id in done else "") + d.do] for i, d in enumerate(ds, 1)]


def xlsx(p: Project, items: list[Item], out: Path) -> None:
    """Реестр по форме мастерской: листы «Паспорта» и «Расхождения»."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    from .project import today
    wb = Workbook()
    s = Side(style="thin", color="BFBFBF")
    title = " ".join(t for t in (p.data["obj"]["code"], p.data["obj"]["name"]) if t)

    def sheet(ws: Any, head: str, sub: str, cols: list[str], data: list[list[str]], widths: list[int]) -> None:
        ws.append([head])
        ws.append([sub])
        ws.append([])
        ws.append(cols)
        for row in data:
            ws.append([None] * len(row))
            for j, v in enumerate(row, 1):
                c = ws.cell(ws.max_row, j)
                c.value = int(v) if j == 1 else v
                if j > 1:
                    c.data_type = "s"                      # текст, даже если начинается со знака «=»
        ws["A1"].font, ws["A2"].font = Font(name="Arial", bold=True, size=13), Font(name="Arial", size=9, italic=True)
        for r in ws.iter_rows(min_row=4, max_col=len(cols)):
            for c in r:
                c.font = Font(name="Arial", size=10, bold=c.row == 4)
                c.border = Border(s, s, s, s)
                c.alignment = Alignment(wrap_text=True, vertical="center" if c.row == 4 else "top", horizontal="center" if c.row == 4 or c.column == 1 else "left")
                if c.row == 4:
                    c.fill = PatternFill("solid", fgColor="FDF0E6")
        for i, w in enumerate(widths, 1):
            ws.column_dimensions[get_column_letter(i)].width = w
        ws.freeze_panes = "A5"
        ws.page_setup.orientation, ws.page_setup.paperSize, ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = "landscape", 9, 1, 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.print_title_rows = "4:4"

    def link(ws: Any) -> None:
        for r in ws.iter_rows(min_row=5, max_col=7):
            c = r[5]
            if c.value:
                local = str(c.value).startswith(FILE)
                c.hyperlink = "Паспорта/" + quote(str(c.value)[len(FILE):]) if local else ascii_url(str(c.value))
                c.value, c.font = "Файл" if local else "Открыть", Font(name="Arial", size=10, color="0563C1", underline="single")
            else:
                c.value = "—"
    a = wb.active
    a.title = "Паспорта"
    sheet(a, "Паспорта и руководства на оборудование" + (f". {title}" if title else ""), f"Составлен {today()}. «Проверено» — документ открыт и марка сверена.", HEAD, rows(items), [5, 14, 34, 46, 22, 11, 56])
    link(a)
    models = rows(items, True)
    if models:
        m = wb.create_sheet("BIM-модели")
        sheet(m, "BIM-модели и чертежи изготовителей", f"Составлен {today()}. Модели проверяет тот, кто ведёт информационную модель.", HEAD, models, [5, 14, 34, 46, 22, 11, 56])
        link(m)
    b = wb.create_sheet("Расхождения")
    sheet(b, "Расхождения между спецификацией и документами изготовителей", f"Составлен {today()}. Программа сверяет исполнение, срок, диаметр и номер госреестра.", HEAD2, diff_rows(diffs(items), set(p.papers.get("done", []))), [5, 36, 60, 22, 52])
    wb.save(out)


def links(items: list[Item]) -> dict[str, str]:
    """Позиция → лучшая ссылка: паспорт, руководство, потом остальное. Для спецификации."""
    out = {}
    for it in items:
        best = next((m for _, m in marks([a for a in it.papers if a.kind != MODEL]) if m.url.startswith("http") and m.state != "old"), None)
        if best:
            out.update(dict.fromkeys(it.pos, ascii_url(best.url)))
    return out


def rich(ps: list[Paper], ink: str, mute: str, bad: str) -> str:
    """Короткий список для карточки на схеме: вид, состояние, ссылка."""
    e = html.escape
    out = []
    for p in ps:
        name = f"<a href='{e(p.id)}' style='color:{ink}'>{e(p.name)}</a>" if p.url else e(p.name)
        out.append(f"<p style='margin:0 0 5px'>{p.kind}: {name}<br><span style='color:{bad if p.state in BAD or p.state == 'ask' else mute}'>{STATE[p.state]}</span><span style='color:{mute}'>{', ' + e(p.term) if p.term else ''}</span></p>")
    return "".join(out)
