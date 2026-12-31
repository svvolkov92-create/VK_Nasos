"""Комплект одним файлом PDF: страницы, закладки, шапки таблиц, белая бумага. Файл разбираем сами: он пишется без сжатых таблиц объектов."""
import os
import re

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6.QtWidgets")

import main  # noqa: E402
from vkapp import pdf  # noqa: E402
from vkcore import docs, paths, sheet  # noqa: E402


@pytest.fixture
def base(tmp_path):
    main.qt()
    paths.seed(tmp_path / "base")
    return tmp_path / "base"


def pages(raw):
    return len(re.findall(rb"/Type /Page\b(?!s)", raw))


def marks(raw):
    """Закладки по порядку: (название, номер страницы с 1)."""
    kids = [int(a) for a in re.findall(rb"(\d+) 0 R", re.search(rb"/Kids\s*\[([^\]]*)\]", raw)[1])]
    return [(bytes.fromhex(a.decode()).decode("utf-16"), kids.index(int(b)) + 1) for a, b in re.findall(rb"/Title <([0-9a-f]+)> .*?/Dest \[(\d+) 0 R", raw)]


def test_whole_set(env, base, tmp_path):
    p = env.load("two", True)
    r = env.run(p)
    f = tmp_path / "k.pdf"
    n = pdf.write(p, r, env.norms, base, f, set(docs.KINDS))
    raw = f.read_bytes()
    assert raw.startswith(b"%PDF-") and raw.endswith(b"%%EOF\n") and pages(raw) == n
    ms = marks(raw)
    assert ms[0] == ("Содержание", 1) and [b for _, b in ms] == sorted({b for _, b in ms}) and ms[-1][1] <= n
    names = [a for a, _ in ms]
    sheets = sheet.compose(p, r)
    assert names[1].startswith(sheets[0].title) and "Спецификация" not in names          # она уже среди листов чертежа
    assert {"Расчётный отчёт", "Запрос технических условий", "Задание ЭОМ", "Опросный лист. Счётчик воды на вводе"} <= set(names) and len(names) == len(set(names))
    x = int(re.findall(rb"startxref\s+(\d+)", raw)[-1])
    assert raw[x:x + 4] == b"xref" and b"/PageMode /UseOutlines" in raw
    for k, at in re.findall(rb"(\d+) 1\n(\d{10}) 00000 n", raw[x:]):                      # новая версия каталога стоит там, где обещано
        assert raw[int(at):].startswith(k + b" 0 obj")
    boxes = {tuple(round(float(v) / 72 * 25.4) for v in a) for a in re.findall(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", raw)}
    assert {(210, 297), (297, 210), (420, 297)} <= boxes and any(w == round(sheets[0].w) for w, _ in boxes)


def test_only_marked(env, base, tmp_path):
    p = env.load("two")
    r = env.run(p)
    pdf.write(p, r, env.norms, base, tmp_path / "k.pdf", {"spec", "tasks"})
    names = [a for a, _ in marks((tmp_path / "k.pdf").read_bytes())]
    assert names[:2] == ["Содержание", "Спецификация"] and all(a.startswith("Задание ") for a in names[2:])


def test_rows_are_not_torn(base):
    """Страница кончается на границе строки, шапка таблицы повторяется, заголовок не остаётся внизу один."""
    k = docs.HtmlKit()
    k.title = "Проба"
    for i in range(6):
        k.h(f"Раздел {i}", 2)
        k.table(["№", "Текст"], [[str(j), "слово " * (3 + j % 40)] for j in range(23)], [20, 160])
    t = pdf.lay("Проба", k.html())
    bs = pdf.bands(t.doc)
    tops, room = {a for a, _, _ in bs}, (t.h - pdf.TOP - pdf.BOTTOM) * pdf.MM
    assert t.n > 3 and any(h for h, _ in t.cuts)
    for (_, (_, b)), (h2, (c, _)) in zip(t.cuts, t.cuts[1:], strict=False):
        assert b == c and c in tops and not next(x for x, y in zip(bs, bs[1:], strict=False) if y[0] == c)[1]
        assert h2 == next(h for y, _, h in bs if y == c)
    assert all((h[1] - h[0] if h else 0) + b - a <= room + 1 for h, (a, b) in t.cuts)
    assert pdf.lay("Пусто", "").n == 1


def test_white_paper(env, base, tmp_path, monkeypatch):
    """Тёмная тема на файл не влияет."""
    from vkapp import style
    p = env.load("two")
    r = env.run(p)
    out = []
    for theme in ("tandem", "cad"):
        style.apply(main.qt(), {"theme": theme})
        f = tmp_path / f"{theme}.pdf"
        pdf.write(p, r, env.norms, base, f, {"dxf", "note"})
        out.append(f.stat().st_size)
    style.apply(main.qt(), {})
    assert abs(out[0] - out[1]) < 400


def test_added_to_issue(env, base, tmp_path):
    p = env.load("two")
    r = env.run(p)
    kinds = {"spec", "note"}
    rec = docs.issue(p, r, env.norms, base, tmp_path, kinds)
    pdf.add(p, r, env.norms, base, rec, kinds)
    assert rec["files"][0].endswith("Комплект.pdf") and p.issues[-1]["files"][0] == rec["files"][0]
    assert all((tmp_path / rec["folder"] / f).exists() for f in rec["files"])
