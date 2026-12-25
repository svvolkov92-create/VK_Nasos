"""Заполнение шаблонов DOCX: поля {{имя}} и место содержимого {{content}}. Шаблон меняют в Word без правки кода."""
from __future__ import annotations

from base64 import b64encode
from collections.abc import Callable
from html import escape
from io import BytesIO
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt

from .project import Project, today

MISSING = "заполнить"
YELLOW, ORANGE, HEAD = "FFF2B3", "FDDCC2", "F3F3F1"


def fields(p: Project) -> dict[str, str]:
    o = p.data["obj"]
    return {"code": o["code"] or "____", "object": o["name"] or "____", "address": o["address"] or "____", "stage": o["stage"] or "", "gip": o["gip"] or "", "author": o["author"] or "", "contact": o["contact"] or "",
            "org": o["org"] or "", "date": today()}


def _paras(doc: Any) -> list[Any]:
    out = list(doc.paragraphs)
    for t in doc.tables:
        out += [q for row in t.rows for c in row.cells for q in c.paragraphs]
    for s in doc.sections:
        for part in (s.header, s.footer):
            out += list(part.paragraphs) + [q for t in part.tables for row in t.rows for c in row.cells for q in c.paragraphs]
    return out


def render(template: Path, out: Path | HtmlKit, values: dict[str, str], build: Callable[[Kit], None]) -> None:
    """out — файл или HtmlKit: тот же документ для просмотра на экране, без записи на диск."""
    if isinstance(out, HtmlKit):
        out.title = values.get("title", "")
        build(out)      # type: ignore[arg-type]
        return
    doc = Document(str(template))
    marker = None
    for q in _paras(doc):
        if "{{" not in q.text:
            continue
        if "{{content}}" in q.text:
            marker = q
            continue
        text = q.text
        for k, v in values.items():
            text = text.replace("{{" + k + "}}", v)
        q.runs[0].text = text
        for r in q.runs[1:]:
            r.text = ""
    if marker is None:
        raise ValueError(f"в шаблоне {template.name} нет места {{{{content}}}}")
    body = doc.element.body
    before = set(body)
    build(Kit(doc))
    for el in [e for e in body if e not in before]:
        marker._p.addprevious(el)
    marker._p.getparent().remove(marker._p)
    doc.core_properties.title = f"{values.get('title', '')} {values.get('code', '')}".strip()
    doc.core_properties.author = values.get("author", "")
    doc.save(str(out))


def shade(cell: Any, color: str) -> None:
    pr = cell._tc.get_or_add_tcPr()
    s = OxmlElement("w:shd")
    s.set(qn("w:val"), "clear")
    s.set(qn("w:fill"), color)
    pr.append(s)


class Kit:
    def __init__(self, doc: Any):
        self.doc = doc

    def h(self, text: str, level: int = 1) -> None:
        self.doc.add_heading(text, level)

    def p(self, text: str, bold: bool = False, color: str = "", small: bool = False) -> None:
        q = self.doc.add_paragraph()
        r = q.add_run(text)
        r.bold = bold
        if bold:
            q.paragraph_format.keep_with_next = True
            q.paragraph_format.space_after = Pt(1)
        if small:
            r.font.size = Pt(9)
        if color:
            pr = r._r.get_or_add_rPr()
            s = OxmlElement("w:shd")
            s.set(qn("w:val"), "clear")
            s.set(qn("w:fill"), color)
            pr.append(s)

    def li(self, text: str) -> None:
        self.doc.add_paragraph(text, style="List Bullet")

    def table(self, head: list[str], rows: list[list[Any]], widths: list[float], colors: dict[tuple[int, int], str] | None = None, size: float = 9) -> None:
        """widths — мм. colors: {(строка, столбец): цвет}, столбец −1 — вся строка."""
        colors = colors or {}
        t = self.doc.add_table(rows=1, cols=len(head))
        t.style = "Table Grid"
        t.alignment = WD_TABLE_ALIGNMENT.CENTER
        t.autofit = False
        for c, s in zip(t.rows[0].cells, head, strict=True):
            self._cell(c, s, size, True)
            shade(c, HEAD)
        tr = t.rows[0]._tr.get_or_add_trPr()
        th = OxmlElement("w:tblHeader")
        th.set(qn("w:val"), "true")
        tr.append(th)
        for i, row in enumerate(rows):
            r = t.add_row()
            ct = OxmlElement("w:cantSplit")
            r._tr.get_or_add_trPr().append(ct)
            for j, (c, s) in enumerate(zip(r.cells, row, strict=True)):
                self._cell(c, "" if s is None else str(s), size)
                col = colors.get((i, j)) or colors.get((i, -1)) or (YELLOW if s == MISSING else "")
                if col:
                    shade(c, col)
        for g, w in zip(t.columns, widths, strict=True):
            g.width = Mm(w)
        for row in t.rows:
            for c, w in zip(row.cells, widths, strict=True):
                c.width = Mm(w)
        self.doc.add_paragraph().paragraph_format.space_after = Pt(4)

    @staticmethod
    def _cell(c: Any, s: str, size: float, bold: bool = False) -> None:
        q = c.paragraphs[0]
        q.paragraph_format.space_after = Pt(1)
        q.paragraph_format.space_before = Pt(1)
        r = q.add_run(s)
        r.font.size, r.bold = Pt(size), bold

    def picture(self, png: bytes, width: float) -> None:
        self.doc.add_picture(BytesIO(png), width=Mm(width))


class Blank(str):
    """Пустое или заполненное вручную место документа. href — что открыть по щелчку: поле проекта или ввод значения."""
    href: str

    def __new__(cls, text: str, href: str) -> Blank:
        a = super().__new__(cls, text)
        a.href = href
        return a


class HtmlKit:
    """Те же команды, что у Kit, но на выходе HTML: просмотр до выпуска и отпечаток содержания."""

    def __init__(self, pictures: bool = True):
        self.out: list[str] = []
        self.title, self.pictures = "", pictures

    def html(self) -> str:
        return f"<h2>{escape(self.title)}</h2>" + "".join(self.out)

    def h(self, text: str, level: int = 1) -> None:
        self.out.append(f"<h{level + 2} style='margin:14px 0 4px'>{escape(text)}</h{level + 2}>")

    def p(self, text: str, bold: bool = False, color: str = "", small: bool = False) -> None:
        t = escape(text).replace("\n", "<br>")
        style = "margin:4px 0;" + ("color:#68655f;" if small else "") + (f"background:#{color};" if color else "")
        self.out.append(f"<p style='{style}'>{'<b>' + t + '</b>' if bold else t}</p>")

    def li(self, text: str) -> None:
        self.out.append(f"<p style='margin:2px 0 2px 14px'>• {escape(text)}</p>")

    def table(self, head: list[str], rows: list[list[Any]], widths: list[float], colors: dict[tuple[int, int], str] | None = None, size: float = 9) -> None:
        colors = colors or {}
        all_ = sum(widths)
        a = ["<table border='1' cellspacing='0' cellpadding='4' width='100%' style='border-color:#c4c0b8;margin:6px 0 10px'><tr>"]
        a += [f"<th width='{w / all_ * 100:.0f}%' bgcolor='#{HEAD}' align='left'>{escape(s)}</th>" for s, w in zip(head, widths, strict=True)]
        a.append("</tr>")
        for i, row in enumerate(rows):
            a.append("<tr>")
            for j, s in enumerate(row):
                col = colors.get((i, j)) or colors.get((i, -1)) or (YELLOW if s == MISSING else "")
                t = escape("" if s is None else str(s))
                a.append(f"<td{f' bgcolor=#{col}' if col else ''}>" + (f"<a href='{escape(s.href)}'>{t}</a>" if isinstance(s, Blank) else t) + "</td>")
            a.append("</tr>")
        self.out.append("".join(a) + "</table>")

    def picture(self, png: bytes, width: float) -> None:
        if self.pictures:
            self.out.append(f"<p><img width='560' src='data:image/png;base64,{b64encode(png).decode()}'></p>")
