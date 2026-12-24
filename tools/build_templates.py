"""Собирает шаблоны DOCX в data/templates. Дальше их меняют в Word: нужны только поля {{…}} и {{content}}."""
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Mm, Pt, RGBColor

OUT = Path(__file__).resolve().parents[1] / "data/templates"


def base(kind: str, landscape: bool = False):
    d = Document()
    s = d.sections[0]
    s.page_width, s.page_height = (Mm(297), Mm(210)) if landscape else (Mm(210), Mm(297))
    s.left_margin, s.right_margin, s.top_margin, s.bottom_margin = Mm(20), Mm(10), Mm(20), Mm(15)
    if landscape:
        s.orientation = 1
    for n, size in (("Normal", 11), ("Heading 1", 14), ("Heading 2", 12), ("Title", 18), ("List Bullet", 11)):
        st = d.styles[n]
        st.font.name, st.font.size, st.font.color.rgb = "Arial", Pt(size), RGBColor(0x1B, 0x1A, 0x18)
        rf = st.element.get_or_add_rPr().get_or_add_rFonts()
        for a in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
            rf.set(qn(a), "Arial")
        for a in ("w:asciiTheme", "w:hAnsiTheme", "w:cstheme", "w:eastAsiaTheme"):
            if rf.get(qn(a)):
                del rf.attrib[qn(a)]
    d.styles["Normal"].paragraph_format.space_after = Pt(6)
    h = s.header.paragraphs[0]
    h.text = "{{org}}    {{code}}"
    h.runs[0].font.size = Pt(9)
    f = s.footer.paragraphs[0]
    f.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r = f.add_run()
    r.font.size = Pt(9)
    for t, x in (("begin", None), (None, "PAGE"), ("end", None)):
        e = OxmlElement("w:fldChar" if t else "w:instrText")
        if t:
            e.set(qn("w:fldCharType"), t)
        else:
            e.text = x
        r._r.append(e)
    t = d.add_paragraph("{{title}}", style="Title")
    pb = t._p.get_or_add_pPr().find(qn("w:pBdr"))
    if pb is not None:
        t._p.pPr.remove(pb)
    d.add_paragraph("Объект: {{object}}, {{address}}. Шифр {{code}}, стадия {{stage}}. Дата: {{date}}.")
    d.add_paragraph("{{content}}")
    if kind in ("report", "questionnaire"):
        d.add_paragraph("Исполнитель: {{author}} {{contact}}          ГИП: {{gip}}")
    if kind == "task":
        d.add_paragraph("Задание выдал: {{author}} ____________          Задание принял: ____________ / ____________")
        d.add_paragraph("ГИП: {{gip}} ____________")
    d.save(OUT / f"{kind}.docx")


for k in ("report", "questionnaire", "task", "note"):
    base(k)
