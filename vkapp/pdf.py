"""Комплект одним файлом PDF: содержание, листы чертежа и текстовые документы с закладками и сквозной нумерацией."""
from __future__ import annotations

import re
from dataclasses import dataclass
from html import escape
from pathlib import Path
from typing import Any

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import QAbstractTextDocumentLayout, QFont, QPageLayout, QPageSize, QPainter, QPalette, QPdfWriter, QTextDocument, QTextTable

from vkcore import APP, VERSION, docs, sheet
from vkcore.norms import Norms
from vkcore.project import Project, today
from vkcore.result import Result

from .view import PRINT, SchemeView

DPI, MM = 96.0, 96.0 / 25.4                    # текст верстаем в точках экрана, на печати их растягивает рисовальщик
LEFT, RIGHT, TOP, BOTTOM = 20.0, 10.0, 18.0, 16.0          # поля листа, мм
WIDE = {"spec": 8.5, "papers": 8.5, "water": 7.5}          # много граф: лист поперёк и шрифт таблиц мельче, пт
Span = tuple[float, float]
KEY = {"quest": "quest", "task": "tasks"}      # начало ключа документа → вид выпуска


@dataclass
class Text:
    """Свёрстанный документ: лист А4 вдоль или поперёк. cuts — что на каждой странице: шапка таблицы и полоса документа."""
    title: str
    doc: QTextDocument
    w: float
    h: float
    cuts: list[tuple[Span | None, Span]]

    @property
    def n(self) -> int:
        return len(self.cuts)


def bands(doc: QTextDocument) -> list[tuple[float, bool, Span | None]]:
    """Где можно резать документ: верх абзаца или строки таблицы, держать ли со следующим, шапка таблицы. Сам Qt режет строки пополам."""
    out: list[tuple[float, bool, Span | None]] = []
    lay_ = doc.documentLayout()

    def top(t: QTextTable, i: int) -> float:
        cells = [t.cellAt(i, c) for c in range(t.columns())]
        return min(lay_.blockBoundingRect(a.firstCursorPosition().block()).top() for a in cells if a.row() == i) - t.format().cellPadding() - 1
    it = doc.rootFrame().begin()
    while not it.atEnd():
        t, b = it.currentFrame(), it.currentBlock()
        if isinstance(t, QTextTable):
            whole = [i for i in range(t.rows()) if all(t.cellAt(i, c).row() == i for c in range(t.columns()))]
            tops = {i: top(t, i) for i in range(t.rows()) if any(t.cellAt(i, c).row() == i for c in range(t.columns()))}
            end = lay_.frameBoundingRect(t).bottom()
            nums = next((i for i in whole if t.columns() > 3 and [t.cellAt(i, c).firstCursorPosition().block().text() for c in range(3)] == ["1", "2", "3"]), None)
            last = nums if nums is not None else t.format().headerRowCount() - 1           # строка с номерами граф или обычная шапка
            head = (tops[last if nums is not None else 0], tops.get(last + 1, end)) if last >= 0 else None
            for i in whole:
                out.append((tops[i], i <= last, head if i > last else None))
        elif b.isValid():
            out.append((lay_.blockBoundingRect(b).top(), b.blockFormat().headingLevel() > 0 or not b.text().strip(), None))
        it += 1
    return out


def paginate(doc: QTextDocument, room: float) -> list[tuple[Span | None, Span]]:
    bs, end = bands(doc), doc.size().height()
    out: list[tuple[Span | None, Span]] = []
    y, head = 0.0, None
    while end - y > 1:
        free = room - (head[1] - head[0] if head else 0)
        ok = [(a, hd) for i, (a, _, hd) in enumerate(bs) if y + 1 < a <= y + free and not (i and bs[i - 1][1])]
        if end <= y + free:
            cut, hd = end, None
        else:
            cut, hd = ok[-1] if ok else (y + free, head)                          # кусок выше листа: режем как есть
        out.append((head, (y, cut)))
        y, head = cut, hd
    return out or [(None, (0.0, 0.0))]


def lay(title: str, html: str, size: float = 0) -> Text:
    """size — шрифт таблиц листа поперёк. Ссылки просмотра не нужны, шапка таблицы повторяется на каждом листе."""
    w, h = (297.0, 210.0) if size else (210.0, 297.0)
    html = re.sub(r"</?a\b[^>]*>", "", html).replace(escape(docs.CLICK), "")
    html = re.sub(r"(<table[^>]*>)(<tr>(?:<th\b[^>]*>.*?</th>)+</tr>)", r"\1<thead>\2</thead>", html, flags=re.S)
    html = re.sub(r"<table border='1'([^>]*?)style='", r"<table class='g' border='1'\1style='border-collapse:collapse;", html)
    d = QTextDocument()
    d.setDefaultStyleSheet(".g td, .g th { border: 1px solid #b5b0a7; font-size: %gpt; }" % (size or 9))
    f = QFont("Arial")
    f.setPointSizeF(10.0)
    f.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    d.setDefaultFont(f)
    d.setUseDesignMetrics(True)
    d.setDocumentMargin(0)
    d.setHtml(html)
    d.setTextWidth((w - LEFT - RIGHT) * MM)
    return Text(title, d, w, h, paginate(d, (h - TOP - BOTTOM) * MM))


def write(p: Project, r: Result, norms: Norms, base: Path, out: Path, kinds: set[str]) -> int:
    """kinds — виды документов из docs.KINDS. Возвращает число страниц. Бумага белая при любой теме."""
    o = p.on(r.data).data["obj"]
    head = " ".join(t for t in (o["code"], o["name"]) if t)
    sheets = sheet.compose(p, r) if "dxf" in kinds else []
    texts = []
    for d in docs.preview(p, r, norms, base):
        kind = KEY.get(d.key.partition(":")[0], d.key)
        if kind in kinds and not (kind == "spec" and sheets):                      # спецификация уже есть среди листов чертежа
            texts.append(lay(d.title, d.html(), WIDE.get(kind, 0)))
    size, first = 1, []                        # с какой страницы начинается каждый документ
    while True:                                # содержание само занимает место, и от этого зависят номера
        n, first = size + 1, []
        for t in [*sheets, *texts]:
            first.append(n)
            n += t.n if isinstance(t, Text) else 1
        marks: list[tuple[str, int]] = []
        for a, b in zip([f"{s.title}, {s.fmt}" for s in sheets] + [t.title for t in texts], first, strict=True):
            if not marks or marks[-1][0] != a:             # спецификация на пяти листах — одна строка
                marks.append((a, b))
        rows = "".join(f"<tr><td>{escape(a)}</td><td align='right'>{b}</td></tr>" for a, b in marks)
        toc = lay("Содержание", f"<h2>Комплект документов</h2><p>{escape(head) or 'Объект без названия'}<br>{escape(o['address'] or '')}</p><table border='1' cellspacing='0' cellpadding='5' width='100%' style='border-color:#c4c0b8'><tr><th width='88%' align='left'>Документ</th><th width='12%' align='right'>Страница</th></tr>{rows}</table>"
                                f"<p>{escape(o['org'] or '')}<br>Собрано {today()}, {APP} {VERSION}. Файлы Word, Excel и DXF того же выпуска лежат рядом.</p>")
        if toc.n <= size:
            break
        size = toc.n
    total = n - 1
    w = QPdfWriter(str(out))
    w.setResolution(600)
    w.setTitle(head or "Комплект документов")
    w.setCreator(f"{APP} {VERSION}")
    view = SchemeView()
    view.pal = PRINT
    q = QPainter()
    no = 0

    def page(wmm: float, hmm: float) -> None:
        nonlocal no
        layout = QPageLayout(QPageSize(QSizeF(wmm, hmm), QPageSize.Unit.Millimeter, "", QPageSize.SizeMatchPolicy.ExactMatch), QPageLayout.Orientation.Portrait, QMarginsF(0, 0, 0, 0))
        w.setPageLayout(layout)
        if no:
            w.newPage()
        elif not q.begin(w):
            raise OSError(f"не удалось записать {out}")
        no += 1

    def text(t: Text) -> None:
        for hd, body in t.cuts:
            page(t.w, t.h)
            q.save()
            q.scale(w.resolution() / DPI, w.resolution() / DPI)
            f = QFont("Arial")
            f.setPixelSize(11)                 # точки уже растянуты рисовальщиком
            q.setFont(f)
            q.setPen(Qt.GlobalColor.darkGray)
            line = QRectF(LEFT * MM, 7 * MM, (t.w - LEFT - RIGHT) * MM, 5 * MM)
            q.drawText(line, Qt.AlignmentFlag.AlignLeft, q.fontMetrics().elidedText(head, Qt.TextElideMode.ElideRight, int(line.width() * 0.62)))
            q.drawText(line, Qt.AlignmentFlag.AlignRight, q.fontMetrics().elidedText(t.title, Qt.TextElideMode.ElideRight, int(line.width() * 0.36)))
            q.drawText(QRectF(line.left(), (t.h - 11) * MM, line.width(), 5 * MM), Qt.AlignmentFlag.AlignRight, f"{no} из {total}")
            y = TOP * MM
            for part in (hd, body):
                if part is None:
                    continue
                box = QRectF(-1, part[0] - 0.5, line.width() + 2, part[1] - part[0] + 1)
                q.save()
                q.translate(LEFT * MM, y - part[0])
                q.setClipRect(box)
                c = QAbstractTextDocumentLayout.PaintContext()
                c.clip = box
                c.palette.setColor(QPalette.ColorRole.Text, Qt.GlobalColor.black)  # иначе в тёмной теме буквы белые
                t.doc.documentLayout().draw(q, c)
                q.restore()
                y += part[1] - part[0]
            q.restore()
    text(toc)
    for s in sheets:
        page(s.w, s.h)
        q.save()
        q.scale(w.resolution() / 25.4, w.resolution() / 25.4)
        view.draw(q, s)
        q.restore()
    for t in texts:
        text(t)
    if not q.end():
        raise OSError(f"не удалось записать {out}")
    view.deleteLater()
    outline(out, [("Содержание", 1), *marks])
    return no


def add(p: Project, r: Result, norms: Norms, base: Path, rec: dict[str, Any], kinds: set[str]) -> int:
    """Файл PDF рядом с остальными файлами выпуска rec."""
    f = Path(rec["folder"]) / f"{docs.safe(p.on(r.data).data['obj']['code'])} Комплект.pdf"
    n = write(p, r, norms, base, f, kinds)
    rec["files"].insert(0, f.name)
    return n


def outline(f: Path, marks: list[tuple[str, int]]) -> None:
    """Закладки: Qt их не пишет, поэтому дописываем в конец файла новую версию каталога (ISO 32000-1, 7.5.6). marks — [(название, страница с 1)]."""
    raw = f.read_bytes()
    root, start, size, info = (int(re.findall(rb, raw)[-1]) for rb in (rb"/Root (\d+) 0 R", rb"startxref\s+(\d+)", rb"/Size (\d+)", rb"/Info (\d+) 0 R"))
    kids_ = re.search(rb"/Type /Pages\s+/Kids\s*\[([^\]]*)\]", raw)
    cat = re.search(rb"(?:^|\n)%d 0 obj\s*<<(.*?)>>\s*endobj" % root, raw, re.S)
    if not kids_ or not cat:
        raise ValueError("неизвестное строение PDF")
    kids = [int(a) for a in re.findall(rb"(\d+) 0 R", kids_[1])]
    top, n = size, len(marks)
    new: dict[int, bytes] = {root: b"<<" + cat[1] + b"/Outlines %d 0 R\n/PageMode /UseOutlines\n>>" % top, top: b"<< /Type /Outlines /First %d 0 R /Last %d 0 R /Count %d >>" % (top + 1, top + n, n)}
    for i, (t, at) in enumerate(marks):
        link = (b" /Prev %d 0 R" % (top + i) if i else b"") + (b" /Next %d 0 R" % (top + i + 2) if i < n - 1 else b"")
        new[top + 1 + i] = b"<< /Title <%s> /Parent %d 0 R /Dest [%d 0 R /Fit]%s >>" % (("\ufeff" + t).encode("utf-16-be").hex().encode(), top, kids[at - 1], link)
    add, at_ = bytearray(b"" if raw.endswith(b"\n") else b"\n"), {}
    for k, body in new.items():
        at_[k] = len(raw) + len(add)
        add += b"%d 0 obj\n%s\nendobj\n" % (k, body)
    xref = len(raw) + len(add)
    add += b"xref\n%d 1\n%010d 00000 n \n%d %d\n" % (root, at_[root], top, n + 1)
    for k in range(top, top + n + 1):
        add += b"%010d 00000 n \n" % at_[k]
    add += b"trailer\n<<\n/Size %d\n/Info %d 0 R\n/Root %d 0 R\n/Prev %d\n>>\nstartxref\n%d\n%%%%EOF\n" % (top + n + 1, info, root, start, xref)
    f.write_bytes(raw + bytes(add))


__all__: list[Any] = ["add", "lay", "outline", "write"]
