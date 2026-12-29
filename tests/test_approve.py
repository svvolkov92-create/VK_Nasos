"""«Утвердить план» и карта настроек."""
from docx import Document
from openpyxl import load_workbook

from vkcore import docs, room, sheet


def test_quantities_are_rough_until_approved(env, tmp_path):
    p = env.load("two", True)
    r = env.run(p)
    assert any(c.code == "room:draft" for c in r.journal)
    assert any(a[6].startswith("≈") for a in sheet.spec_rows(r.scheme.spec, sheet.extras(p, r)))
    docs.spec_xlsx(p, r, tmp_path / "a.xlsx")
    ws = load_workbook(tmp_path / "a.xlsx").active
    assert any("≈" in (c.number_format or "") for row in ws.iter_rows() for c in row)
    pl = r.x["room"]
    room.keep(p, pl)
    p.layout["approved"] = room.fingerprint(pl)
    r = env.run(p)
    assert room.approved(p, r.x["room"]) and not any(c.code == "room:draft" for c in r.journal)
    assert not any(a[6].startswith("≈") for a in sheet.spec_rows(r.scheme.spec, sheet.extras(p, r)))
    q = type(p).from_dict(p.to_dict())
    assert room.approved(q, env.run(q).x["room"])                # отметка живёт в файле проекта
    q.layout["units"]["panel"]["y"] += 0.3
    assert not room.approved(q, env.run(q).x["room"])            # сдвинули — снова предварительно


def test_setup_card(env, tmp_path):
    p = env.load("two")
    p.set("ps.reservoir", "yes")
    r = env.run(p)
    docs.card(p, r, env.norms, env.root / "data/templates", tmp_path / "k.docx")
    d = Document(tmp_path / "k.docx")
    text = "\n".join(c.text for t in d.tables for row in t.rows for c in row.cells) + "\n".join(a.text for a in d.paragraphs)
    for t in ("Включить", "МПа", "Диафрагм", "давление газа"):
        assert t.lower() in text.lower(), t
    assert "None" not in text and "nan" not in text
